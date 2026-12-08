package com.jun.labs.seatreservation.service.impl.seatmap

import com.fasterxml.jackson.databind.ObjectMapper
import com.fasterxml.jackson.module.kotlin.readValue
import com.jun.labs.seatreservation.domain.SeatReservationException
import com.jun.labs.seatreservation.domain.SeatStatus
import com.jun.labs.seatreservation.service.SeatMapBytesEncoding
import com.jun.labs.seatreservation.service.SeatMapCacheForm
import com.jun.labs.seatreservation.service.SeatMapMode
import com.jun.labs.seatreservation.service.SeatMapProperties
import com.jun.labs.seatreservation.service.RebuildBuild
import com.jun.labs.seatreservation.service.RebuildTiming
import com.jun.labs.seatreservation.service.impl.expiry.SeatMapEntry
import com.jun.labs.seatreservation.service.impl.expiry.SeatMapQuery
import io.micrometer.core.instrument.MeterRegistry
import jakarta.annotation.PreDestroy
import org.slf4j.LoggerFactory
import org.springframework.stereotype.Component
import java.io.ByteArrayOutputStream
import java.time.Clock
import java.time.Duration
import java.time.Instant
import java.util.Base64
import java.util.concurrent.CompletableFuture
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.ExecutionException
import java.util.concurrent.Executors
import java.util.concurrent.RejectedExecutionException
import java.util.concurrent.ScheduledExecutorService
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicLong
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.zip.CRC32
import java.util.zip.DataFormatException
import java.util.zip.GZIPInputStream
import java.util.zip.GZIPOutputStream
import java.util.zip.Inflater

/** 좌석 맵 응답 한 칸(ADR-019 설계-1) — 화면이 묻는 것은 '지금 고를 수 있나' 하나다. 누구의 홀드인지 · HELD와 RESERVED의 구별은 내지 않는다 */
data class SeatMapSeat(val seatId: Long, val section: String, val rowNo: Int, val seatNo: Int, val available: Boolean)

/**
 * bytes 형태(`seat.seat-map.cache-form=bytes`)의 응답 본문 — 맵을 DB에서 읽은 그 순간 앱 ObjectMapper로 직렬화한 JSON을 `seat.seat-map.bytes-encoding` 형태 하나로 담는다
 * ([gzipped]면 그 gzip · 아니면 JSON 그대로).
 * ponytail: gzip을 담았는데 gzip을 받지 않는 요청은 응답마다 푼다([json] — 직렬화보다 싸다). 그런 요청이 많은 셀은 identity로 띄운다(재합의 2 Q/A 14 · 15).
 */
class SeatMapBody(val bytes: ByteArray, val gzipped: Boolean) {
    fun json(): ByteArray = if (gzipped) GZIPInputStream(bytes.inputStream()).use { it.readBytes() } else bytes
}

/** 푸시의 변경 한 칸 — 보낼 때 다시 읽은 지금 보이는 상태 */
data class SeatMapChange(val seatId: Long, val available: Boolean)

/**
 * ADR-019 좌석 맵 응답 층(설계-1 · 2 · 3 · 4) — [SeatMapQuery](만료 방식별 보이는 상태 · 3값) 위에서 두 상태로 바꾸고 `seat.seat-map.mode`대로 캐시한다.
 * - none: 요청마다 SQL 한 문장(지금 그대로)
 * - ttl · event: 앱 메모리(회차별). ttl은 맵을 DB에서 읽기 시작한 시각 + TTL 전까지(앱 Clock · 정각 = 지남) · event는 무효화 전까지
 * - redis: 키 `seatmap:{회차}`에 읽기 시작 시각과 맵을 둔다 — 판정은 앱 Clock(Redis 자체 만료는 청소용). 읽기 · 쓰기 실패(읽을 수 없는 값 포함)는 DB 응답 + 지표(설계-4).
 *   Redis 접근은 좌석 맵 전용 클라이언트([SeatMapRedis] — 짧은 제한 시간)로만 한다
 * 세대 번호(설계-3 첫째 순서): 무효화가 회차 세대를 올린다. 적재는 DB를 읽기 전에 본 세대가 그대로일 때만 하고, 꺼낼 때도 세대가 같은 항목만 쓴다 —
 * DB를 읽은 뒤 · 적재 전에 무효화가 끼어든 옛 맵은 나가지 않는다. 전체 비움(loadtest 초기화)은 모든 회차의 세대를 함께 올린다(epoch).
 * 캐시 형태(`seat.seat-map.cache-form`): objects는 좌석 목록을 담는다([seats]) · bytes는 DB를 읽은 직후([SeatMapTestHooks.afterDbRead] 뒤 · 적재 전)
 * 응답 바이트([SeatMapBody])를 한 번 만들어 담는다([body]). 세대 번호 · TTL 판정 · Redis 실패 격리 · 지표는 두 형태가 같은 경로를 지난다.
 * 형태 하나만 담는다: [servesBytes]면 [body]만 · 아니면 [seats]만 쓴다(다른 쪽은 IllegalStateException — 다른 형태의 캐시를 채우지 않는다). 앱 메모리 캐시는 형태마다 따로 둔다([localSeats] · [localBodies]).
 * ADR-020 재생성 방식(`seat.seat-map.rebuild.*` — event에서만): 회차 세대는 회차 상태([RebuildState])에 있고 무효화와 재생성 시작이 그 상태 하나의 잠금 아래 바뀐다(설계-4).
 * - per-request(기본): 위 그대로 — 미스를 만난 요청이 각자 DB를 읽는다.
 * - single-flight: 회차마다 재생성 하나만 돈다([coalesced] — 설계-2). 조회는 시작 때 본 (epoch, 세대)와 같거나 그 뒤 상태에서 시작한 재생성에만 합류하고,
 *   옛 상태의 재생성이 돌면 그것이 끝난 뒤 시작하는 다음 재생성을 기다린다. 재생성이 실패하면 합류한 요청도 같은 예외를 받는다(다음 요청은 다시 시도).
 *   적재 규칙은 같다(재생성이 DB를 읽기 전에 기록한 상태가 그대로일 때만).
 * - background(설계-3 · R4 — [Background]): 무효화는 맵을 지우지 않고 세대만 올린다(담긴 맵의 세대가 회차 세대보다 앞이면 낡음). 그 회차의 맵이 이 epoch에 담겨 있으면
 *   조회는 기다리지 않고 그 맵을 받는다(낡았으면 `seat.seatmap.stale` +1). 재생성은 무효화 때 회차마다 하나만 max(지금, 마지막 재생성 시작 + W)에 예약하고(예약 전
 *   무효화는 합쳐진다) 앱 안 스케줄러 스레드 하나가 돌린다. 맵이 없는 회차(처음 · 전체 비움 뒤)는 single-flight로 기다린다. 재생성 중 무효화가 오면 결과를 담은 뒤
 *   다시 예약한다. 담기는 epoch가 같고 담긴 맵보다 오래된 상태가 아닐 때만이다. 재생성 실패(스케줄러 거부 포함)는 옛 맵을 두고 지표 · 로그를 남기며, 다음 무효화나
 *   다음 낡은 조회가 다시 예약한다(W를 지킨다).
 * - build patch(설계-4 · R5 — single-flight · background에서만): 재생성 = 마지막 담긴 맵 + 그 맵 뒤 신호된 좌석들의 지금 보이는 상태([SeatMapQuery.seatsIn]) —
 *   `seatId` 오름차순 그대로 · 같은 [toBody]로 직렬화한다. 신호(세대 올림 + 고칠 좌석 추가)와 재생성 시작((epoch, 세대) 기록 + 고칠 목록 · 기준 맵 가져가기)은
 *   회차 상태의 같은 잠금 아래 한 번이고, 결과를 담지 못했거나 실패하면 가져간 목록을 되돌린다([RebuildState.finish]) — '마지막 담긴 맵 + 남은 목록'이 늘
 *   지금까지의 신호를 모두 덮는다. 전체 읽기로 돌아가는 경우: 기준 맵이 없음 · 기준 맵이 다른 epoch(전체 비움 뒤) · 그 맵 뒤 신호 전달 실패([signalFailed]) ·
 *   좌석을 모르는 무효화 · 맵에 없는 좌석의 신호. 맵에서 사라진 좌석(그 회차에서 다시 읽히지 않음)은 뺀다 — 전체 읽기와 같게.
 *   patch면 bytes 형태에서도 기준 맵의 좌석 목록을 회차 상태에 함께 둔다('형태 하나만 담는다'의 예외 — 명세 §10).
 * 재생성 지표(event에서만 — [RebuildMeters]): 재생성 수 · 시간 · 합류 · 실패. `seat.seatmap.requests` source=db는 자기가 재생성한(DB를 읽은) 요청만 센다 —
 * 합류한 요청의 응답은 source=cache다(ADR-019 계약 '캐시에서 답하면 cache, DB를 읽었으면 db'). 합류 수는 `seat.seatmap.rebuild.joined`가 따로 센다.
 */
@Component
class SeatMapView(
    private val query: SeatMapQuery,
    properties: SeatMapProperties,
    private val clock: Clock,
    private val meters: MeterRegistry,
    private val redis: SeatMapRedis,
    private val mapper: ObjectMapper,
) {
    private val mode = properties.mode
    private val ttl = properties.ttl

    /** 컨트롤러가 [body]로 답하나 — none은 담을 캐시가 없어 bytes여도 objects와 같다([seats]) */
    val servesBytes: Boolean = properties.cacheForm == SeatMapCacheForm.BYTES && mode != SeatMapMode.NONE
    private val fromDb = meters.counter(REQUESTS_METRIC, "mode", mode.tag, "source", "db")
    private val fromCache = meters.counter(REQUESTS_METRIC, "mode", mode.tag, "source", "cache")
    private val age = meters.timer(AGE_METRIC, "mode", mode.tag)

    private val gzipBodies = properties.bytesEncoding == SeatMapBytesEncoding.GZIP
    private val localSeats = ConcurrentHashMap<Long, Cached<List<SeatMapSeat>>>()
    private val localBodies = ConcurrentHashMap<Long, Cached<SeatMapBody>>()
    /** 회차 상태(세대 · 진행 중인 재생성 · patch 기준 맵과 고칠 목록) — 무효화가 만들고, single-flight 재생성이 만들었다가 세대 0이고 기준 맵이 없으면 끝날 때 뺀다([RebuildState.finish]) */
    private val states = ConcurrentHashMap<Long, RebuildState>()
    private val epoch = AtomicLong()

    /** ADR-020 — event에서만 쓴다(기동 검사 R6가 다른 모드의 rebuild 키를 거부한다) */
    private val coalesces = mode == SeatMapMode.EVENT && properties.rebuild.timing != RebuildTiming.PER_REQUEST
    /** patch(설계-4) — 회차당 재생성이 하나뿐인 timing에서만(기동 검사가 per-request와의 조합을 막는다) */
    private val patches = coalesces && properties.rebuild.build == RebuildBuild.PATCH
    private val rebuildMeters = if (mode == SeatMapMode.EVENT) RebuildMeters(meters, patches) else null
    /** background면 예약 · 실행을 맡는다(설계-3) — 그 밖에는 null */
    private val background = if (coalesces && properties.rebuild.timing == RebuildTiming.BACKGROUND) Background(properties.rebuild.minInterval) else null
    /** 신호 전달 실패 수([signalFailed]) — patch 기준 맵은 만들 때 본 이 값과 지금 값이 같을 때만 쓴다 */
    private val signalFailures = AtomicLong()

    private data class Stamp(val epoch: Long, val generation: Long) {
        /** [other]와 같거나 그 뒤의 상태인가 — epoch · 세대는 모두 줄지 않는다(세대는 전체 비움에도 그대로) */
        fun atOrAfter(other: Stamp) = epoch > other.epoch || (epoch == other.epoch && generation >= other.generation)
    }
    private class Cached<T>(val value: T, val readAt: Instant, val stamp: Stamp)

    /** Redis 값 — 읽기 시작 시각(ISO-8601) · DB를 읽기 전에 본 초기화 세대([REDIS_EPOCH_KEY]) · 맵 */
    private data class RedisEntry(val readAt: String, val epoch: Long, val seats: List<SeatMapSeat>)

    /** 초기화 세대 올림이 실패한 인스턴스가 Redis를 건너뛰는 끝 시각(앱 Clock) — 그때까지 DB로 답한다(R2-B) */
    @Volatile private var redisBypassUntil: Instant = Instant.MIN

    /** 좌석 목록(objects · none — [servesBytes]가 거짓일 때만) */
    fun seats(scheduleId: Long): List<SeatMapSeat> {
        check(!servesBytes) { "seat.seat-map.cache-form=bytes(mode가 none이 아님)에서는 body만 쓴다 — 좌석 목록 캐시를 채우지 않는다" }
        return seatsOf(scheduleId)
    }

    private fun seatsOf(scheduleId: Long): List<SeatMapSeat> = when (mode) {
        SeatMapMode.NONE -> {
            val readAt = clock.instant()
            val seats = readDb(scheduleId)
            SeatMapTestHooks.afterDbRead?.invoke(scheduleId)
            respond(seats, readAt, fromDb)
        }
        SeatMapMode.TTL, SeatMapMode.EVENT -> local(scheduleId, localSeats) { it }
        SeatMapMode.REDIS -> redis(scheduleId, objectsInRedis)
    }

    /** bytes 형태의 응답 본문(ttl · redis · event — [servesBytes]일 때만) */
    fun body(scheduleId: Long): SeatMapBody {
        check(servesBytes) { "seat.seat-map.cache-form=bytes · mode가 none이 아닐 때만 쓴다" }
        return if (mode == SeatMapMode.REDIS) redis(scheduleId, bytesInRedis) else local(scheduleId, localBodies, ::toBody)
    }

    /** 캐시를 거치지 않고 DB를 읽는다(SSE 첫 맵 — 설계-3 셋째 문단) */
    fun readDb(scheduleId: Long): List<SeatMapSeat> = query.seats(scheduleId).map { it.toSeat() }

    /** 그 회차 [seatIds]의 지금 보이는 상태(SSE 변경 전송) */
    fun readChanges(scheduleId: Long, seatIds: Collection<Long>): List<SeatMapChange> =
        query.seatsIn(scheduleId, seatIds).map { SeatMapChange(it.seatId, it.status == SeatStatus.AVAILABLE) }

    /**
     * event 무효화(커밋 뒤 — SeatMapChanges) — 세대를 먼저 올리고(회차 상태의 잠금 아래) 항목을 지운다. per-request(기본)는 기준 코드 그대로 무조건 지운다(R1).
     * single-flight는 지금 상태보다 오래된 항목만 지운다(신호와 지우기 사이에 지금 상태로 담긴 맵은 둔다).
     * background는 항목을 지우지 않는다 — 세대가 오른 것으로 낡음이 표시되고, 같은 잠금 아래 재생성을 예약한다([RebuildState.signal]).
     * [seatIds] = 이 쓰기가 바꾼 좌석 — patch면 같은 잠금 아래 고칠 목록에 더한다. null(좌석을 모름)이면 patch의 다음 재생성은 전체 읽기다.
     */
    fun invalidate(scheduleId: Long, seatIds: Collection<Long>? = null) {
        while (!newState(scheduleId).signal(seatIds)) {
            // 방금 뺀 상태를 잡았다 — 표에서 새 상태를 다시 얻는다
        }
        if (background != null) return
        SeatMapTestHooks.afterSignal?.invoke(scheduleId)
        if (!coalesces) {
            localSeats.remove(scheduleId)
            localBodies.remove(scheduleId)
            return
        }
        // single-flight — 지금 상태보다 오래된 항목만 지운다. 신호와 지우기 사이에 지금 상태로 담긴 맵(그 사이 재생성)을 지우면 같은 상태로 DB를 다시 읽는다(명세 §8 재생성 수)
        val now = stamp(scheduleId)
        localSeats.computeIfPresent(scheduleId) { _, c -> c.takeIf { it.stamp == now } }
        localBodies.computeIfPresent(scheduleId) { _, c -> c.takeIf { it.stamp == now } }
    }

    /**
     * 커밋 뒤 신호 전달이 실패했다(SeatMapChanges — `seat.seatmap.signal.failures`). 어느 회차의 어느 신호를 놓쳤는지 모르므로 patch면 모든 회차의 다음 재생성이
     * 전체 읽기다(기준 맵은 만들기 시작할 때 본 실패 수가 지금과 같을 때만 쓴다). 던지지 않는다.
     */
    fun signalFailed() {
        signalFailures.incrementAndGet()
    }

    private fun newState(scheduleId: Long) = states.computeIfAbsent(scheduleId) { RebuildState(it, background, patches) }

    /**
     * 전체 비움(loadtest 초기화 커밋 뒤 — 지워진 회차의 맵이 남지 않게). 앱 메모리 + redis 모드면 Redis의 초기화 세대([REDIS_EPOCH_KEY])를 올린다 —
     * 세대가 다른 Redis 맵은 어느 인스턴스도 꺼내 쓰지 않는다(초기화 전에 DB를 읽고 뒤에 적재한 맵 포함 — 앱 여러 대 공통). 옛 키는 Redis 만료가 치운다.
     * 세대 올림이 실패하면 지표(op=clear)로 세고 초기화를 막지 않으며, 이 인스턴스는 TTL 동안 Redis를 건너뛰고 DB로 답한다(그 사이 옛 맵은 TTL이 지난다).
     * ponytail: 세대 올림 실패를 다른 인스턴스는 모른다 — 그 인스턴스들은 TTL 동안 초기화 전 맵을 낼 수 있다(초기화는 측정 도구 · 실패는 지표로 드러난다).
     * 다른 모드는 Redis에 닿지 않는다.
     */
    fun clearAll() {
        epoch.incrementAndGet()
        localSeats.clear()
        localBodies.clear()
        forgetVerified()
        if (mode != SeatMapMode.REDIS) return
        try {
            redis.increment(REDIS_EPOCH_KEY)
        } catch (e: RuntimeException) {
            redisBypassUntil = clock.instant().plus(ttl)
            meters.counter(REDIS_FAILURES_METRIC, "op", "clear").increment()
            log.warn("좌석 맵 Redis 초기화 세대 올림 실패 — 이 인스턴스는 {}까지 Redis를 건너뛰고 DB로 답한다: {}", redisBypassUntil, e.toString())
        }
    }

    private fun stamp(scheduleId: Long) = Stamp(epoch.get(), states[scheduleId]?.generation ?: 0L)

    /** [make] = DB에서 읽은 맵 → 캐시에 담을 형태(objects는 그대로 · bytes는 [toBody]) */
    private fun <T : Any> local(scheduleId: Long, cache: ConcurrentHashMap<Long, Cached<T>>, make: (List<SeatMapSeat>) -> T): T {
        val before = stamp(scheduleId)
        val now = clock.instant()
        val cached = cache[scheduleId]
        cached?.takeIf { it.stamp == before && fresh(it.readAt, now) }?.let { return respond(it.value, it.readAt, fromCache) }
        if (background != null && cached != null && cached.stamp.epoch == before.epoch) {
            // background — 이 epoch의 맵이 있으면 기다리지 않는다. 낡았으면 세고, 예약이 없으면(재생성 실패 · 스케줄러 거부 뒤) 다시 예약한다
            if (!cached.stamp.atOrAfter(before)) {
                rebuildMeters?.stale?.increment()
                states[scheduleId]?.ensureScheduled()
            }
            return respond(cached.value, cached.readAt, fromCache)
        }
        SeatMapTestHooks.afterMiss?.invoke(scheduleId)
        if (coalesces) return coalesced(scheduleId, before, cache, make)
        val readAt = clock.instant()
        val value = rebuild(scheduleId, make).value
        if (stamp(scheduleId) == before) cache[scheduleId] = Cached(value, readAt, before)
        return respond(value, readAt, fromDb)
    }

    /**
     * 재생성 한 번(DB 읽기 → [SeatMapTestHooks.afterDbRead] → [make]) — 부른 스레드에서 돈다. event면 재생성 지표를 낸다(수는 DB 읽기를 시작할 때 ·
     * 시간은 성공 · 실패 모두 · 태그 build = 이 재생성이 실제로 한 읽기 · 실패는 없는 회차(404 — [SeatReservationException]) 밖의 예외만). 예외는 그대로 던진다.
     * [taken]의 기준 맵이 있고 고칠 좌석이 모두 그 맵에 있으면 patch([patched]) · 아니면 전체 읽기다(맵에 없는 좌석의 신호 → 전체 읽기).
     */
    private fun <T : Any> rebuild(scheduleId: Long, make: (List<SeatMapSeat>) -> T, taken: Taken? = null): Rebuilt<T> {
        val m = rebuildMeters
        if (m == null) {
            val seats = readDb(scheduleId)
            SeatMapTestHooks.afterDbRead?.invoke(scheduleId)
            return Rebuilt(make(seats), seats)
        }
        val changed = taken?.seats.orEmpty()
        val base = taken?.base?.takeIf { b -> changed.all { id -> b.binarySearchBy(id) { it.seatId } >= 0 } }
        (if (base != null) m.patch!! else m.full).increment()
        val sample = io.micrometer.core.instrument.Timer.start(meters)
        try {
            val seats = if (base != null) patched(scheduleId, base, changed) else readDb(scheduleId)
            SeatMapTestHooks.afterDbRead?.invoke(scheduleId)
            return Rebuilt(make(seats), seats)
        } catch (e: Throwable) {
            if (e !is SeatReservationException) m.failures.increment()
            throw e
        } finally {
            sample.stop(if (base != null) m.patchDuration!! else m.fullDuration)
        }
    }

    /**
     * patch 읽기(설계-4) — 기준 맵 [base](`seatId` 오름차순)에서 [changed] 좌석만 지금 보이는 상태로 바꾼다. 그 회차에서 다시 읽히지 않은 좌석(지워졌거나
     * 다른 회차로 옮겨짐)은 뺀다 — 전체 읽기에도 없으므로. 순서는 기준 맵 그대로라 전체 읽기(ORDER BY id)와 같다.
     */
    private fun patched(scheduleId: Long, base: List<SeatMapSeat>, changed: Set<Long>): List<SeatMapSeat> {
        val now = query.seatsIn(scheduleId, changed).associate { it.seatId to it.toSeat() }
        val out = ArrayList<SeatMapSeat>(base.size)
        for (seat in base) {
            if (seat.seatId !in changed) out.add(seat) else now[seat.seatId]?.let(out::add)
        }
        return out
    }

    /** 재생성 결과 — 담을 형태([value]) · patch의 다음 기준 맵이 될 좌석 목록([seats]) */
    private class Rebuilt<T>(val value: T, val seats: List<SeatMapSeat>)

    /**
     * single-flight 미스(ADR-020 설계-2 · R2 · R3) — [before] = 이 조회가 시작 때 본 (epoch, 세대).
     * 진행 중인 재생성이 없으면 지금 상태를 기록하고 이 요청이 재생성한다. 있으면 그 재생성이 기록한 상태가 [before]와 같거나 뒤일 때만 합류하고(결과 · 실패를 함께 받는다),
     * 앞이면(이 조회 전에 커밋 · 무효화된 쓰기를 못 봤을 수 있다) 그 재생성이 끝나기를 기다린 뒤(그 성공 · 실패는 이 요청 몫이 아니다) 처음부터 다시 본다 —
     * 다시 볼 때 도는 재생성은 옛 재생성이 끝난 뒤 시작했으므로 늘 [before] 뒤 상태라, 기다림은 많아야 두 번이다.
     * 재생성은 끝나면(성공 · 실패 · Error 모두) 먼저 회차 상태에서 내리고 그다음 기다리는 요청을 깨운다 — 재생성이 끝나면 남는 대기는 없다(재생성이 멈추는 경우는 아래 `단순화:` — 이 기다림에 제한 시간이 없다).
     */
    private fun <T : Any> coalesced(scheduleId: Long, before: Stamp, cache: ConcurrentHashMap<Long, Cached<T>>, make: (List<SeatMapSeat>) -> T): T {
        while (true) {
            val state = newState(scheduleId)
            val (flight, mine) = state.startOrJoin(epoch, signalFailures) ?: continue
            if (!mine) {
                if (!flight.stamp.atOrAfter(before)) {
                    try {
                        flight.done.get()
                    } catch (e: ExecutionException) {
                        // 옛 재생성의 실패 — 이 요청은 다음 재생성을 받는다
                    }
                    continue
                }
                // 단순화: 합류 기다림에 제한 시간이 없다 — 재생성이 멈추면(DB 응답 없음 · statement timeout 없음) 합류 요청은 제한 없이 기다린다.
                // 고칠 때: 다음 ADR — 기다림 제한 시간 · 진행 중 재생성 경과 시간 지표 · 쿼리 제한 시간
                val built = try {
                    flight.done.get()
                } catch (e: ExecutionException) {
                    throw e.cause ?: e
                }
                rebuildMeters?.joined?.increment()
                // 합류한 요청은 DB를 읽지 않았다 — source=cache(source=db는 DB를 읽은 요청 수)
                @Suppress("UNCHECKED_CAST")
                return respond(built.value as T, built.readAt, fromCache)
            }
            // 앞 재생성이 이 상태(기록한 (epoch, 세대))의 맵을 이미 담고 끝났으면 그것을 낸다 — 앞 재생성은 담은 뒤에 내려오므로(담기 → [RebuildState.finish])
            // 여기서 보이면 이미 담겼다. 그래서 같은 상태로 두 번 읽지 않는다(재생성 수 ≤ 상태가 바뀐 수 + 1). [before] 미스와 시작 사이 · 옛 재생성을 기다린 뒤에 생긴다.
            // 이 재생성은 아무것도 담지 않으므로 patch면 가져간 목록을 되돌린다(kept = null)
            cache[scheduleId]?.takeIf { it.stamp == flight.stamp }?.let { hit ->
                state.finish(flight, states, failed = false, kept = null)
                flight.done.complete(Built(hit.value, hit.readAt))
                return respond(hit.value, hit.readAt, fromCache)
            }
            val built = fly(scheduleId, state, flight, cache, make)
            @Suppress("UNCHECKED_CAST")
            return respond(built.value as T, built.readAt, fromDb)
        }
    }

    /**
     * 시작한 재생성 [flight]를 부른 스레드에서 돌린다(single-flight 미스의 요청 스레드 · background 스케줄러 스레드) — DB 읽기 → 담기([store]) →
     * 회차 상태에서 내림([RebuildState.finish] — 담은 뒤) → 기다리는 요청을 깨움. 실패(Error 포함)도 내리고 깨운 뒤 그대로 던진다.
     * patch면 담았을 때만 결과 좌석 목록을 다음 기준 맵으로 넘기고(가져간 목록은 소비됨), 담지 못했거나 실패하면 null을 넘겨 가져간 목록을 되돌린다.
     */
    private fun <T : Any> fly(scheduleId: Long, state: RebuildState, flight: Flight, cache: ConcurrentHashMap<Long, Cached<T>>, make: (List<SeatMapSeat>) -> T): Built {
        var built: Built? = null
        var kept: List<SeatMapSeat>? = null
        var failure: Throwable? = null
        try {
            state.readStarted()
            val readAt = clock.instant()
            val rebuilt = rebuild(scheduleId, make, flight.taken)
            if (store(scheduleId, cache, Cached(rebuilt.value, readAt, flight.stamp)) && flight.taken != null) kept = rebuilt.seats
            built = Built(rebuilt.value, readAt)
        } catch (e: Throwable) {
            failure = e
        } finally {
            state.finish(flight, states, failed = built == null, kept = kept)
            if (built != null) flight.done.complete(built) else flight.done.completeExceptionally(failure ?: IllegalStateException("좌석 맵 재생성이 결과 없이 끝났다"))
        }
        failure?.let { throw it }
        return built!!
    }

    /**
     * 재생성 결과를 담는다. single-flight: 재생성이 기록한 상태가 지금 상태와 같을 때만(설계-2).
     * background: epoch가 같고 담긴 맵보다 오래된 상태가 아닐 때 — 재생성 중 무효화가 왔어도 담는다(낡은 맵이 덜 낡게. 그 무효화는 [RebuildState.finish]가 다시 예약한다).
     * 회차당 재생성은 하나라 담기끼리 겹치지 않는다. 담았으면 true.
     */
    private fun <T : Any> store(scheduleId: Long, cache: ConcurrentHashMap<Long, Cached<T>>, entry: Cached<T>): Boolean {
        if (background == null) {
            if (stamp(scheduleId) != entry.stamp) return false
            cache[scheduleId] = entry
            return true
        }
        if (entry.stamp.epoch != epoch.get()) return false
        val current = cache[scheduleId]
        if (current != null && current.stamp.epoch == entry.stamp.epoch && !entry.stamp.atOrAfter(current.stamp)) return false
        cache[scheduleId] = entry
        return true
    }

    /** background 예약 하나의 실행(스케줄러 스레드) — 그 회차의 낡은 맵이 아직 있고 진행 중인 재생성이 없을 때만 재생성한다. 실패는 지표(rebuild 안) · 로그로 남기고 삼킨다 */
    private fun <T : Any> backgroundRebuild(scheduleId: Long, cache: ConcurrentHashMap<Long, Cached<T>>, make: (List<SeatMapSeat>) -> T) {
        val state = states[scheduleId] ?: return
        val flight = state.startBackground(epoch, signalFailures) ?: return
        try {
            fly(scheduleId, state, flight, cache, make)
        } catch (e: Throwable) {
            log.warn("좌석 맵 뒤 재생성 실패 — 옛 맵을 그대로 낸다(회차 {} · 다음 무효화나 다음 조회 때 다시 예약): {}", scheduleId, e.toString())
        }
    }

    /** 재생성 결과 — 캐시 형태(objects · bytes)는 한 인스턴스에 하나라 값을 Any로 둔다 */
    private class Built(val value: Any, val readAt: Instant)

    /** 진행 중인 재생성 하나 — [stamp] = DB를 읽기 전에 기록한 (epoch, 세대) · [taken] = patch면 시작 때 함께 가져간 것(아니면 null) */
    private class Flight(val stamp: Stamp, val taken: Taken?) {
        val done = CompletableFuture<Built>()
    }

    /**
     * patch 재생성이 시작 때 회차 상태에서 가져간 것(같은 잠금 아래 한 번) — [base] = 기준 맵의 좌석 목록(null = 전체 읽기) · [seats] = 고칠 좌석(기준 맵 뒤의 신호 전부) ·
     * [clearedFullNeeded] = 좌석을 모르는 무효화로 서 있던 '다음은 전체 읽기' 표시를 이 재생성이 내렸다 · [failureMark] = 시작 때 본 신호 전달 실패 수.
     * 담지 못하면 [seats]와 표시를 되돌린다([RebuildState.finish]).
     */
    private class Taken(val base: List<SeatMapSeat>?, val seats: Set<Long>, val clearedFullNeeded: Boolean, val failureMark: Long)

    /** patch의 기준 맵 — 마지막에 담긴 맵의 좌석 목록(`seatId` 오름차순) · 그 재생성이 기록한 epoch · 시작 때 본 신호 전달 실패 수 */
    private class PatchBase(val seats: List<SeatMapSeat>, val epoch: Long, val failureMark: Long)

    /**
     * 회차 하나의 재생성 상태(ADR-020 설계-2 · 4) — 세대와 진행 중인 재생성을 이 객체의 잠금 하나 아래 둔다. 신호([signal] — 세대 올림)와
     * 재생성 시작([startOrJoin] · background 예약의 [startBackground] — (epoch, 세대) 기록) · 끝([finish] — 성공 · 실패 · 미적재 모두)이 이 상태에 대한 원자적 전이다.
     * 그래서 회차당 동시 재생성은 하나이고(R3), 재생성이 기록한 세대 뒤의 신호는 모두 다음 재생성 몫이다.
     * patch([patches] — 설계-4)면 같은 전이에 기준 맵([base]) · 고칠 목록([pending])이 붙는다: 신호 = 세대 올림 + 좌석 추가 · 시작 = 기록 + 목록과 기준 맵을 함께 가져감
     * (짝이 어긋나지 않는다 — 기준 맵을 바꾸는 것은 담은 재생성의 끝뿐이고 재생성은 하나다) · 끝 = 담았으면 결과가 새 기준 맵 · 아니면 목록 되돌림.
     * 세대 0이고 기준 맵이 없는 상태는 담은 것이 없어(없음 = 세대 0) 재생성이 끝날 때 표에서 뺀다 — 없는 회차 id 요청이 표를 키우지 않게. 뺀 상태는 [retired]라
     * 그것을 잡은 쪽은 표에서 다시 얻는다(세대는 줄지 않는다 — 0일 때만 빼므로).
     * background([bg])면 예약([scheduled]) · 마지막 재생성 시작 시각도 이 잠금 아래 둔다 — 신호(세대 올림 + 예약) · 재생성 시작(기록 + 예약 풀기) · 끝(내림 + 다시 예약)이
     * 각각 한 번의 전이라, 예약 · 재생성 사이에 끼어든 무효화가 사라지지 않는다(재생성 중 신호는 끝이 다시 예약한다). 맵이 담긴 세대 0 상태는 빼지 않는다
     * (마지막 재생성 시작 시각을 지켜 첫 무효화도 W를 지키게 — 담긴 회차 수만큼만 남는다).
     */
    private class RebuildState(private val scheduleId: Long, private val bg: Background?, private val patches: Boolean) {
        @Volatile var generation = 0L
            private set
        @Volatile private var running: Flight? = null
        private var retired = false
        /** background 예약이 스케줄러에 들어가 아직 시작하지 않았다 */
        @Volatile private var scheduled = false
        /** 마지막 재생성 시작(DB를 읽으러 간 시각 — [readStarted] · System.nanoTime — 시계 조정과 무관) · 없으면 null */
        private var lastStart: Long? = null
        /** patch — 마지막 담긴 맵(기준 맵) · 없으면 null */
        private var base: PatchBase? = null
        /** patch — 기준 맵 뒤 신호된 좌석 중 아직 아무 재생성도 가져가지 않은 것 */
        private var pending = HashSet<Long>()
        /** patch — 좌석을 모르는 무효화가 왔다: 다음 재생성은 전체 읽기 */
        private var fullNeeded = false

        /**
         * 무효화 — 세대를 올리고(patch면 같은 잠금 아래 [seatIds]를 고칠 목록에 더한다 · null이면 다음은 전체 읽기), background면 낡은 맵의 재생성을 예약한다
         * (이미 예약 · 진행 중이면 합쳐진다). 뺀 상태면 false(표에서 다시 얻는다)
         */
        @Synchronized fun signal(seatIds: Collection<Long>?): Boolean {
            if (retired) return false
            generation++
            if (patches) {
                if (seatIds == null) fullNeeded = true else pending.addAll(seatIds)
            }
            scheduleIfStale()
            return true
        }

        /** 진행 중인 재생성과 그것을 이 요청이 시작했는지 — 없으면 지금 (epoch, 세대)를 기록해 시작한다. 뺀 상태면 null */
        @Synchronized fun startOrJoin(epoch: AtomicLong, failures: AtomicLong): Pair<Flight, Boolean>? {
            if (retired) return null
            running?.let { return it to false }
            return start(epoch, failures) to true
        }

        /** background 예약의 시작 — 예약을 풀고, 진행 중인 재생성이 없고 맵이 아직 낡았으면 지금 (epoch, 세대)를 기록해 시작한다. 아니면 null(할 일 없음) */
        @Synchronized fun startBackground(epoch: AtomicLong, failures: AtomicLong): Flight? {
            scheduled = false
            if (retired || running != null || !bg!!.hasStaleMap(scheduleId, generation)) return null
            return start(epoch, failures)
        }

        /**
         * 시작한 재생성이 DB를 읽으러 간다([fly]) — 마지막 재생성 시작(W 기준 — R4)은 여기서만 바꾼다. 시작했지만 이미 담긴 맵을 내고 끝난 시도([coalesced])는
         * DB를 읽지 않았으므로 W 기준이 아니다. 진행 중인 재생성이 있는 동안에는 예약하지 않으므로([scheduleIfStale]) 시작과 이 기록 사이에 이 값을 읽는 곳이 없다
         */
        @Synchronized fun readStarted() {
            val now = System.nanoTime()
            lastStart = now
            SeatMapTestHooks.readStarted?.invoke(scheduleId, now)
        }

        /** 낡은 맵을 낸 조회 — 예약도 진행 중인 재생성도 없으면(재생성 실패 · 스케줄러 거부 뒤) 다시 예약한다. 평소에는 잠그지 않고 돌아간다 */
        fun ensureScheduled() {
            if (scheduled || running != null) return
            synchronized(this) { if (!retired) scheduleIfStale() }
        }

        /**
         * 잠금 아래 — (epoch, 세대)를 기록하고, patch면 고칠 목록 · 기준 맵을 함께 가져간다. 기준 맵은 같은 epoch이고 만들기 시작한 뒤 신호 전달 실패가 없었고
         * 좌석을 모르는 무효화가 없을 때만 쓴다(아니면 전체 읽기 — 그래도 목록은 가져간다: 전체 읽기가 덮는다).
         */
        private fun start(epoch: AtomicLong, failures: AtomicLong): Flight {
            val stamp = Stamp(epoch.get(), generation)
            if (!patches) return Flight(stamp, null).also { running = it }
            val mark = failures.get()
            val usable = base?.takeIf { !fullNeeded && it.epoch == stamp.epoch && it.failureMark == mark }
            val taken = Taken(usable?.seats, pending, fullNeeded, mark)
            pending = HashSet()
            fullNeeded = false
            return Flight(stamp, taken).also { running = it }
        }

        /** 잠금 아래 — background · 예약 없음 · 진행 중 없음 · 이 epoch의 맵이 지금 세대보다 낡음일 때 max(지금, 마지막 시작 + W)에 예약한다 */
        private fun scheduleIfStale() {
            val b = bg ?: return
            if (scheduled || running != null || !b.hasStaleMap(scheduleId, generation)) return
            val delay = lastStart?.let { it + b.minIntervalNanos - System.nanoTime() } ?: 0L
            scheduled = b.submit(scheduleId, maxOf(delay, 0L))
        }

        /**
         * 끝난 재생성을 내린다 · 세대가 0이고 기준 맵이 없으면 표에서 뺀다(background는 맵이 없을 때만). background면 그 사이 무효화로 맵이 다시 낡았을 때 다시 예약한다 —
         * [failed]면 하지 않는다(DB가 계속 실패할 때 W마다 스스로 돌지 않게 — 다음 무효화나 다음 낡은 조회가 예약한다).
         * patch: [kept](담은 결과의 좌석 목록)가 있으면 새 기준 맵(가져간 목록은 소비됨) · null(담지 못함 · 실패 · 담긴 맵을 낸 경우)이면 가져간 목록과 표시를 되돌린다.
         */
        @Synchronized fun finish(flight: Flight, states: ConcurrentHashMap<Long, RebuildState>, failed: Boolean, kept: List<SeatMapSeat>?) {
            if (running === flight) running = null
            flight.taken?.let { t ->
                if (kept != null) {
                    base = PatchBase(kept, flight.stamp.epoch, t.failureMark)
                } else {
                    pending.addAll(t.seats)
                    if (t.clearedFullNeeded) fullNeeded = true
                }
            }
            if (generation == 0L && base == null && (bg == null || !bg.hasMap(scheduleId))) {
                retired = true
                states.remove(scheduleId, this)
                return
            }
            if (!failed) scheduleIfStale()
        }
    }

    /**
     * background 예약 · 실행(ADR-020 설계-3 · R4). 회차 상태([RebuildState])가 자기 잠금 아래 [hasStaleMap] · [submit]을 부른다.
     * 단순화: 재생성 스레드 하나가 모든 회차를 차례로 돌린다 — 한 회차의 재생성이 다른 회차의 반영을 그만큼 늦춘다(R4 상한의 '스케줄러 대기'). 동시에 낡는 회차가
     * 많아 대기가 지표(rebuild.duration × 회차 수)로 보이면 측정 뒤 스레드를 늘린다(명세 §10).
     * 단순화: 재생성이 멈추면(DB 응답 없음 · statement timeout 없음) 이 스레드 하나가 잡혀 모든 회차가 낡은 맵을 내고, 끝나지 않은 재생성은 실패 지표에
     * 드러나지 않는다(맵 없는 회차의 합류 기다림은 [coalesced]의 같은 한계). 고칠 때: 다음 ADR — 기다림 제한 시간 · 진행 중 재생성 경과 시간 지표 · 쿼리 제한 시간.
     */
    private inner class Background(minInterval: Duration) {
        val minIntervalNanos: Long = minInterval.toNanos()
        private val executor: ScheduledExecutorService = Executors.newSingleThreadScheduledExecutor { r -> Thread(r, "seatmap-rebuild").apply { isDaemon = true } }

        private fun entry(scheduleId: Long): Cached<*>? = if (servesBytes) localBodies[scheduleId] else localSeats[scheduleId]

        /** 이 epoch의 맵이 담겨 있다 */
        fun hasMap(scheduleId: Long): Boolean = entry(scheduleId)?.stamp?.epoch == epoch.get()

        /** 이 epoch의 맵이 담겨 있고 그 세대가 [generation]보다 앞이다(낡음) */
        fun hasStaleMap(scheduleId: Long, generation: Long): Boolean =
            entry(scheduleId)?.stamp?.let { it.epoch == epoch.get() && it.generation < generation } ?: false

        /** [delayNanos] 뒤 재생성을 예약한다 — 스케줄러가 거부하면(종료 중 등) 재생성 실패와 같이 세고 남긴 뒤 false */
        fun submit(scheduleId: Long, delayNanos: Long): Boolean = try {
            executor.schedule({ run(scheduleId) }, delayNanos, TimeUnit.NANOSECONDS)
            true
        } catch (e: RejectedExecutionException) {
            rebuildMeters?.failures?.increment()
            log.warn("좌석 맵 뒤 재생성 예약 거부 — 옛 맵을 그대로 낸다(회차 {} · 다음 무효화나 다음 조회 때 다시 예약): {}", scheduleId, e.toString())
            false
        }

        private fun run(scheduleId: Long) {
            if (servesBytes) backgroundRebuild(scheduleId, localBodies, ::toBody) else backgroundRebuild(scheduleId, localSeats) { it }
        }

        fun shutdown() {
            executor.shutdownNow()
        }
    }

    /** 앱 종료 — background 재생성 스레드를 멈춘다(진행 중인 재생성은 인터럽트 · 남은 예약은 버린다) */
    @PreDestroy
    fun shutdown() {
        background?.shutdown()
    }

    /** ADR-020 재생성 지표(설계-5 · 명세 R8) — event에서만 만든다 */
    private class RebuildMeters(meters: MeterRegistry, patches: Boolean) {
        val full = meters.counter(REBUILDS_METRIC, "build", RebuildBuild.FULL.key)
        val fullDuration = meters.timer(REBUILD_DURATION_METRIC, "build", RebuildBuild.FULL.key)
        /** patch일 때만 만든다(full 구성의 지표는 지금 그대로) */
        val patch = if (patches) meters.counter(REBUILDS_METRIC, "build", RebuildBuild.PATCH.key) else null
        val patchDuration = if (patches) meters.timer(REBUILD_DURATION_METRIC, "build", RebuildBuild.PATCH.key) else null
        val joined = meters.counter(REBUILD_JOINED_METRIC)
        val failures = meters.counter(REBUILD_FAILURES_METRIC)
        /** 낡은 맵으로 답한 수 — background만 센다(다른 timing에서는 0으로 보인다) */
        val stale = meters.counter(STALE_METRIC)
    }

    /** event는 무효화 전까지 · ttl은 읽기 시작 + TTL 전까지(정각 = 지남) */
    private fun fresh(readAt: Instant, now: Instant) = mode == SeatMapMode.EVENT || now.isBefore(readAt.plus(ttl))

    /**
     * 값과 초기화 세대를 한 번에(MGET) 읽는다. 꺼내 쓰는 조건 = 세대가 지금 세대와 같고 · 읽기 시작 + TTL 전. 적재는 DB를 읽기 전에 본 세대를 싣는다 —
     * 그 사이 초기화가 세대를 올렸으면 그 적재는 아무도 꺼내 쓰지 않는다. 세대를 모르면(읽기 실패) 적재하지 않는다.
     */
    private fun <T : Any> redis(scheduleId: Long, form: RedisForm<T>): T {
        val readAt = clock.instant()
        if (readAt.isBefore(redisBypassUntil)) return respond(form.make(readDb(scheduleId).also { SeatMapTestHooks.afterDbRead?.invoke(scheduleId) }), readAt, fromDb)
        val key = "${form.keyPrefix}$scheduleId"
        var current: Long? = null
        try {
            val (raw, epochRaw) = redis.getWithEpoch(key, REDIS_EPOCH_KEY)
            current = epochRaw?.toLong() ?: 0L
            // 읽을 수 없는 값(JSON · 시각 · base64 형식 · 길이 · 본문 크기 상한 초과 · CRC32 · 값의 회차가 키와 다름 · gzip이 끝까지 풀리지 않음 · 풀어 낸 크기 상한 초과 · 본문이 응답 JSON이 아님) — 없는 것으로 보고 DB로(조용히 넘기지 않는다: get 실패로 센다).
            // decode가 null = 모든 칸이 온전하지만 이 인스턴스가 쓰지 않는 값(담은 형태가 설정과 다름) — 실패가 아닌 미스
            val entry = raw?.let { form.decode(scheduleId, it) }
            if (entry != null && entry.epoch == current && readAt.isBefore(entry.readAt.plus(ttl))) return respond(entry.value, entry.readAt, fromCache)
        } catch (e: Exception) {
            redisFailure("get", scheduleId, e)
        }
        val seats = readDb(scheduleId)
        SeatMapTestHooks.afterDbRead?.invoke(scheduleId)
        val value = form.make(seats)
        if (current != null) {
            try {
                redis.set(key, form.encode(scheduleId, RedisValue(readAt, current, value)), ttl.plus(REDIS_EXPIRY_SLACK))
            } catch (e: RuntimeException) {
                redisFailure("put", scheduleId, e)
            }
        }
        return respond(value, readAt, fromDb)
    }

    /** Redis에서 꺼낸 값 — 읽기 시작 시각 · 그때 본 초기화 세대 · 담은 형태 */
    private class RedisValue<T>(val readAt: Instant, val epoch: Long, val value: T)

    /** 캐시 형태별 Redis 키 · 값 형식 — encode · decode의 첫 인자는 회차 */
    private class RedisForm<T : Any>(
        val keyPrefix: String,
        val make: (List<SeatMapSeat>) -> T,
        val encode: (Long, RedisValue<T>) -> String,
        /** null = 손상은 아니지만 이 인스턴스가 쓰지 않는 값(미스) · 읽을 수 없는 값은 던진다(get 실패) */
        val decode: (Long, String) -> RedisValue<T>?,
    )

    /** objects: `seatmap:{회차}` = JSON `{readAt, epoch, seats}`(1단계 그대로) */
    private val objectsInRedis = RedisForm<List<SeatMapSeat>>(
        REDIS_KEY_PREFIX,
        { it },
        { _, v -> mapper.writeValueAsString(RedisEntry(v.readAt.toString(), v.epoch, v.value)) },
        { _, raw -> mapper.readValue<RedisEntry>(raw).let { RedisValue(Instant.parse(it.readAt), it.epoch, it.seats) } },
    )

    /**
     * bytes: `seatmap-bytes:{회차}` = `{회차} {초기화 세대} {읽기 시작 시각 ISO-8601} {gzip|identity} {본문 바이트 수} {무결성 CRC32 16진} {본문}` — 공백으로 일곱 칸.
     * 무결성 = CRC32(머리 다섯 칸을 값에 적힌 글자 그대로 공백으로 이은 `{회차} {세대} {시각} {형태} {길이} `(끝 공백 포함 · UTF-8) 다음에 담은 본문 바이트)
     * ([valueCrc]) — 머리 칸 한 글자가 바뀐 값도 손상이다. 본문만 덮던 옛 값은 무결성이 맞지 않아 get 실패 → DB가 지금 형식으로 다시 담는다.
     * 값은 자기 회차를 담는다 — 값의 회차가 키의 회차와 다르면(다른 회차 키에 쓴 값) 읽을 수 없는 값이다. 회차 칸이 없는 옛 형식(여섯 칸)도 읽을 수 없는 값이다
     * (둘째 칸이 시각이라 세대로 읽히지 않는다 — get 실패 → DB가 지금 형식으로 다시 담는다).
     * 본문 = 담은 형태 하나(gzip이면 base64 · identity면 JSON 문자열 그대로 — UTF-8 왕복이 바이트를 보존한다). 키를 objects와 나눈다(형태를 바꿔 다시 띄워도
     * 남은 objects 값을 읽을 수 없는 값으로 세지 않게). 담은 형태가 이 인스턴스 설정(bytes-encoding)과 다른 값(셀을 바꿔 다시 띄울 때 TTL 안에 남은 값)은
     * 적중으로 쓰지 않고 미스로 본다 — DB에서 지금 형태로 다시 담는다(그 셀의 전송 형태 하나만 쓴다). 손상이 아니므로 get 실패로 세지 않는다.
     * 검사 순서(하나라도 실패 = 읽을 수 없는 값 → get 실패 → DB): ① 칸 — 회차(키와 같음) · 세대 · 시각 · 형태 표지 · 길이 칸이 본문 크기 상한([GUNZIP_LIMIT]) 이하 ·
     * 본문 글자 수가 길이 칸과 맞을 수 있음(base64 디코딩 · 바이트 변환 전에 — 큰 값을 바이트로 바꾸지 않는다) · base64 · 본문 길이와 무결성(값에 실린 것과 비교 ·
     * 압축을 풀지 않는다). 매번 본다. ② 본문 내용 — 이 인스턴스가 처음 보는 값만([verified]에 없을 때): 본문(gzip이면 끝까지 푼 것 — [gunzipWhole] · 풀어 낸 크기 상한 [GUNZIP_LIMIT])이
     * objects 응답과 같은 JSON인가([requireSeatMapJson] — 좌석 목록으로 읽힘 · `seatId` 오름차순 · 중복 없음 · 같은 ObjectMapper로 다시 쓴 바이트가 본문과 같음).
     * 통과한 값은 기억하고 같은 값의 다음 적중부터는 ②를 하지 않는다 — 이 인스턴스가 적재한 값은 적재할 때 기억한다(자기가 만든 값). 그래서 적중 경로에 더해지는
     * 비용은 기억 조회 하나다(이 캐시의 목적이 요청당 CPU) — 다른 인스턴스가 적재한 값은 처음 한 번 읽어 본다.
     * ③ ①②를 통과한 값만 형태를 설정과 비교한다 — 형태 칸이 설정과 달라도 깨진 값은 미스가 아니라 get 실패다.
     * ponytail: '같은 값'의 식별은 (회차 · 세대 · 시각 · 형태 · 길이 · CRC32)다 — 검사를 통과해 기억된 값과 이 여섯이 모두 같은 다른 바이트는 다시 보지 않고
     * 적중으로 나간다(CRC32 충돌 — 우연한 손상 기준 약 1/2^32). 내용 검사도 '응답 JSON의 모양'까지만 본다 — 같은 회차의 옛 맵처럼 모양이 온전한 다른 맵은
     * 막지 않는다(회차 칸은 다른 회차 키에 쓴 값을 막는다). 고의 변조는 막지 않는다(명세 M9 — Redis 접근 권한이 신뢰 경계). 업그레이드 경로 = 적재 시 서명(HMAC 등)을 값에 싣고 꺼낼 때 확인.
     * 앱 메모리 캐시는 이 인스턴스가 만든 값이라 이 검사를 하지 않는다.
     */
    private val bytesInRedis = RedisForm(
        REDIS_BYTES_KEY_PREFIX,
        ::toBody,
        { scheduleId, v ->
            val b = v.value
            val head = "$scheduleId ${v.epoch} ${v.readAt} ${if (b.gzipped) GZIP else IDENTITY} ${b.bytes.size}"
            val crc = valueCrc(head, b.bytes)
            remember(VerifiedValue(scheduleId, v.epoch, v.readAt, b.gzipped, b.bytes.size, crc))
            val text = if (b.gzipped) Base64.getEncoder().encodeToString(b.bytes) else String(b.bytes, Charsets.UTF_8)
            "$head ${crc.toString(16)} $text"
        },
        { scheduleId, raw ->
            val parts = raw.split(' ', limit = 7)
            require(parts.size == 7) { "좌석 맵 bytes 값 형식이 아니다" }
            require(parts[0].toLong() == scheduleId) { "좌석 맵 bytes 값의 회차(${parts[0]})가 키의 회차($scheduleId)와 다르다" }
            val epoch = parts[1].toLong()
            val readAt = Instant.parse(parts[2])
            val gzipped = when (parts[3]) {
                GZIP -> true
                IDENTITY -> false
                else -> throw IllegalArgumentException("좌석 맵 bytes 값의 형태를 모른다: ${parts[3]}")
            }
            val size = parts[4].toInt()
            require(size in 0..GUNZIP_LIMIT) { "좌석 맵 bytes 값의 본문 길이($size)가 본문 크기 상한($GUNZIP_LIMIT)을 벗어난다" }
            // 바이트로 바꾸기 전에 글자 수로 거른다 — base64는 길이가 정해져 있고(4 × ⌈n/3⌉) · UTF-8은 글자 하나가 1바이트 이상이다
            val text = parts[6]
            require(if (gzipped) text.length.toLong() == 4L * ((size + 2) / 3) else text.length <= size) { "좌석 맵 bytes 값의 본문 글자 수가 길이 칸($size)과 맞지 않는다" }
            val bytes = if (gzipped) Base64.getDecoder().decode(text) else text.toByteArray(Charsets.UTF_8)
            val crc = valueCrc(parts.subList(0, 5).joinToString(" "), bytes)
            require(bytes.size == size && crc == parts[5].toLong(16)) { "좌석 맵 bytes 값이 손상됐다(길이 · 무결성 불일치)" }
            val seen = VerifiedValue(scheduleId, epoch, readAt, gzipped, bytes.size, crc)
            if (seen !in verified) {
                SeatMapTestHooks.beforeContentCheck?.invoke(scheduleId)
                requireSeatMapJson(if (gzipped) gunzipWhole(bytes) else bytes)
                remember(seen)
            }
            // 여기까지 통과 = 온전한 값. 담은 형태가 설정과 다르면 미스(손상 아님)
            if (gzipped != gzipBodies) return@RedisForm null
            RedisValue(readAt, epoch, SeatMapBody(bytes, gzipped))
        },
    )

    /** 내용 검사를 통과한 Redis bytes 값의 식별(형태 공통 — [verified]) · [crc]는 머리 칸과 본문을 덮는 무결성([valueCrc]) */
    private data class VerifiedValue(val scheduleId: Long, val epoch: Long, val readAt: Instant, val gzipped: Boolean, val size: Int, val crc: Long)

    /**
     * 내용 검사를 통과한 값의 기억 — 조회는 잠금 없이([verified]) · 넣기와 버리기는 [verifiedOrder]를 잡고 한다(값을 처음 볼 때와 적재할 때만 — 적중 경로가 아니다).
     * ponytail: 최근 [VERIFIED_VALUES_LIMIT]개까지 — 넘으면 가장 먼저 넣은 것부터 버린다(넣은 순서 · 적중이 순서를 바꾸지 않는다). 회차마다 값이 바뀌어도
     * (redis 모드에서 TTL마다 · 다른 인스턴스의 적재마다) 이 크기를 넘지 않는다. 1024 = 한 인스턴스가 TTL 안에 함께 보는 회차 수(측정은 회차 몇 개)보다 넉넉하고
     * 칸 하나 약 200B라 약 200KB다. 버려진 값은 다음에 볼 때 다시 검사할 뿐이라 정확성에 영향이 없다(비용 = 1만 석 맵 기준 한 번에 약 30ms — 로컬 측정).
     * 회차가 상한보다 많은 셀에서는 처음 보는 값처럼 다시 검사가 잦아진다 — 업그레이드 경로 = 상한을 설정 옵션으로 · 회차마다 마지막 하나만 두는 표와 함께.
     * 전체 비움(loadtest 초기화)이 지운다.
     */
    private val verified: MutableSet<VerifiedValue> = ConcurrentHashMap.newKeySet()
    private val verifiedOrder = java.util.ArrayDeque<VerifiedValue>()

    private fun remember(v: VerifiedValue) = synchronized(verifiedOrder) {
        if (!verified.add(v)) return@synchronized
        verifiedOrder.addLast(v)
        if (verifiedOrder.size > VERIFIED_VALUES_LIMIT) verified.remove(verifiedOrder.removeFirst())
    }

    private fun forgetVerified() = synchronized(verifiedOrder) {
        verified.clear()
        verifiedOrder.clear()
    }

    /**
     * 본문이 objects 응답과 같은 JSON인가 — 좌석 목록으로 읽힌다(JSON이 아님 · 필드가 빠짐 · 이름이 다름 = 실패) · `seatId`가 오름차순이고 중복이 없다 ·
     * 읽은 목록을 [toBody]와 같은 ObjectMapper 빈으로 다시 쓴 바이트가 본문과 바이트 단위로 같다(공백 · 더 붙은 필드 · 뒤에 남는 바이트 · 값 표기 차이 = 실패).
     */
    private fun requireSeatMapJson(json: ByteArray) {
        val seats = mapper.readValue<List<SeatMapSeat>>(json)
        var previous = Long.MIN_VALUE
        for ((i, seat) in seats.withIndex()) {
            requireNotNull(seat as SeatMapSeat?) { "좌석 맵 bytes 값의 본문에 빈 칸이 있다" }
            require(i == 0 || seat.seatId > previous) { "좌석 맵 bytes 값의 본문이 seatId 오름차순 · 중복 없음이 아니다" }
            previous = seat.seatId
        }
        require(mapper.writeValueAsBytes(seats).contentEquals(json)) { "좌석 맵 bytes 값의 본문이 응답 직렬화와 다르다" }
    }

    /** 응답 바이트를 만든다 — 컨트롤러가 objects로 답할 때와 같은 ObjectMapper 빈 · gzip은 기본 수준(Deflater 기본) · 설정한 형태 하나만 남긴다 */
    private fun toBody(seats: List<SeatMapSeat>): SeatMapBody {
        val json = mapper.writeValueAsBytes(seats)
        if (!gzipBodies) return SeatMapBody(json, false)
        val gzip = ByteArrayOutputStream(json.size / 8 + 64).also { out -> GZIPOutputStream(out).use { it.write(json) } }.toByteArray()
        return SeatMapBody(gzip, true)
    }

    private fun redisFailure(op: String, scheduleId: Long, e: Exception) {
        meters.counter(REDIS_FAILURES_METRIC, "op", op).increment()
        log.warn("좌석 맵 Redis {} 실패 — DB로 응답한다(회차 {}): {}", op, scheduleId, e.toString())
    }

    private fun <T> respond(value: T, readAt: Instant, source: io.micrometer.core.instrument.Counter): T {
        source.increment()
        val shown = Duration.between(readAt, clock.instant())
        age.record(if (shown.isNegative) Duration.ZERO else shown)
        return value
    }

    private fun SeatMapEntry.toSeat() = SeatMapSeat(seatId, section, rowNo, seatNo, status == SeatStatus.AVAILABLE)

    companion object {
        private val log = LoggerFactory.getLogger(SeatMapView::class.java)
        const val REQUESTS_METRIC = "seat.seatmap.requests"
        const val AGE_METRIC = "seat.seatmap.age"
        const val REDIS_FAILURES_METRIC = "seat.seatmap.redis.failures"
        /** ADR-020 재생성 지표(명세 §10) — 재생성 수(DB 읽기를 시작한 재생성마다 1 · 태그 build) · 시간(태그 build) · 합류 · 낡은 맵 응답 · 실패 */
        const val REBUILDS_METRIC = "seat.seatmap.rebuilds"
        const val REBUILD_DURATION_METRIC = "seat.seatmap.rebuild.duration"
        const val REBUILD_JOINED_METRIC = "seat.seatmap.rebuild.joined"
        const val STALE_METRIC = "seat.seatmap.stale"
        const val REBUILD_FAILURES_METRIC = "seat.seatmap.rebuild.failures"
        const val REDIS_KEY_PREFIX = "seatmap:"
        /** bytes 형태의 맵 키 접두사(값 형식은 bytesInRedis) */
        const val REDIS_BYTES_KEY_PREFIX = "seatmap-bytes:"
        private const val GZIP = "gzip"
        private const val IDENTITY = "identity"
        /** gzip 머리(덧붙인 칸 없음) · 꼬리(CRC32 + ISIZE) 바이트 수 — RFC 1952 */
        private const val GZIP_HEADER = 10
        private const val GZIP_TRAILER = 8
        /** 초기화 세대(정수 · 없으면 0) — 초기화가 INCR한다. 맵 키 접두사와 겹치지 않는 이름 */
        const val REDIS_EPOCH_KEY = "seatmap-epoch"
        /** Redis bytes 값의 내용 검사 기억 상한(최근 넣은 순서 — [verified]) */
        internal const val VERIFIED_VALUES_LIMIT = 1024
        /**
         * Redis bytes 값의 본문 크기 상한 — 형태와 무관하다: 값의 길이 칸(identity면 담긴 JSON 바이트 수 · gzip이면 담긴 gzip 바이트 수 — 바이트로 바꾸기 전에 본다)과
         * gzip을 풀어 낸 크기([gunzipWhole]) 모두 이 이하여야 한다.
         * ponytail: 16 MiB = 1만 석 맵 JSON(약 700KB)의 약 23배 — 이 앱이 적재하는 맵은 이보다 훨씬 작고, 넘는 값은 쓰는 쪽 결함이나 손상으로 본다(명세 M9 '비정상으로 큰 값').
         * 값을 처음 볼 때 한 번 풀고(내용 검사) 푼 바이트를 들고 있으므로 이 크기가 검사 한 번의 힙 상한이다. 회차가 이보다 큰 맵을 내야 하면 설정 옵션으로 올린다.
         */
        internal const val GUNZIP_LIMIT = 16 * 1024 * 1024

        private fun crc32(b: ByteArray): Long = CRC32().apply { update(b) }.value

        /** Redis bytes 값의 무결성 — CRC32(머리 다섯 칸 [head] + 공백 하나(UTF-8) 다음에 담은 본문 [body]) */
        private fun valueCrc(head: String, body: ByteArray): Long =
            CRC32().apply { update("$head ".toByteArray(Charsets.UTF_8)); update(body) }.value

        /**
         * gzip 본문을 끝까지 푼다(RFC 1952 한 덩이) — 머리 10바이트(GZIPOutputStream이 쓰는 그대로: ID1 `1f` · ID2 `8b` · CM `08` deflate · FLG `00` 덧붙인 칸 없음) ·
         * 그 뒤 deflate가 꼬리 8바이트 바로 앞에서 끝까지 풀림 · 꼬리 CRC32 · ISIZE(푼 길이 mod 2^32)가 푼 결과와 같음 · 꼬리 뒤에 남는 바이트 없음(덩이 이어 붙이기 · 쓰레기 없음).
         * 하나라도 아니면 던진다. 이 앱이 적재하는 값은 모두 GZIPOutputStream이 쓴 한 덩이라 FLG가 0이 아닌 gzip은 이 앱의 값이 아니다(손상으로 본다).
         * 풀어 낸 크기는 [limit]까지다 — 꼬리 ISIZE가 [limit]보다 크면 풀지 않고 던지고, ISIZE가 작게 적혀 있어도 실제로 푼 바이트가 [limit]를 넘는 순간 더 풀지 않고 던진다
         * (ISIZE는 값 안의 칸이라 믿지 않는다 — 힙이 바닥나기 전에 끊는다).
         */
        internal fun gunzipWhole(b: ByteArray, limit: Int = GUNZIP_LIMIT): ByteArray {
            require(b.size >= GZIP_HEADER + GZIP_TRAILER && b[0] == 0x1f.toByte() && b[1] == 0x8b.toByte() && b[2] == 0x08.toByte() && b[3] == 0.toByte()) {
                "좌석 맵 bytes 값의 gzip 머리가 아니다"
            }
            val trailer = ByteBuffer.wrap(b, b.size - GZIP_TRAILER, GZIP_TRAILER).order(ByteOrder.LITTLE_ENDIAN)
            val crc = trailer.int.toUInt().toLong()
            val isize = trailer.int.toUInt().toLong()
            require(isize <= limit) { "좌석 맵 bytes 값의 gzip ISIZE($isize)가 풀어 낸 크기 상한($limit)을 넘는다" }
            val inflater = Inflater(true)
            try {
                inflater.setInput(b, GZIP_HEADER, b.size - GZIP_HEADER - GZIP_TRAILER)
                val out = ByteArrayOutputStream(minOf(b.size.toLong() * 8, limit.toLong()).toInt())
                val buf = ByteArray(64 * 1024)
                while (!inflater.finished()) {
                    val n = inflater.inflate(buf)
                    require(n != 0 || !(inflater.needsInput() || inflater.needsDictionary())) { "좌석 맵 bytes 값의 gzip이 꼬리 앞에서 끝나지 않는다(잘림 등)" }
                    require(out.size().toLong() + n <= limit) { "좌석 맵 bytes 값의 gzip을 풀어 낸 크기가 상한($limit)을 넘는다" }
                    out.write(buf, 0, n)
                }
                require(inflater.remaining == 0) { "좌석 맵 bytes 값의 gzip이 꼬리보다 앞에서 끝났다(남는 바이트)" }
                val json = out.toByteArray()
                require(crc == crc32(json) && isize == (json.size.toLong() and 0xffffffffL)) {
                    "좌석 맵 bytes 값의 gzip 꼬리(CRC32 · ISIZE)가 푼 결과와 다르다"
                }
                return json
            } catch (e: DataFormatException) {
                throw IllegalArgumentException("좌석 맵 bytes 값의 deflate가 깨졌다", e)
            } finally {
                inflater.end()
            }
        }
        /** Redis 자체 만료 = TTL + 여유(청소용) — 낡음 판정은 앱 Clock이 한다(앱 시계와 Redis 시계가 어긋나도 TTL 지난 맵을 내지 않게) */
        private val REDIS_EXPIRY_SLACK: Duration = Duration.ofSeconds(60)
    }
}
