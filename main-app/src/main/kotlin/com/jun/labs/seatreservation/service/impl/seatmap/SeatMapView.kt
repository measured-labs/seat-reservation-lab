package com.jun.labs.seatreservation.service.impl.seatmap

import com.fasterxml.jackson.databind.ObjectMapper
import com.fasterxml.jackson.module.kotlin.readValue
import com.jun.labs.seatreservation.domain.SeatStatus
import com.jun.labs.seatreservation.service.SeatMapCacheForm
import com.jun.labs.seatreservation.service.SeatMapMode
import com.jun.labs.seatreservation.service.SeatMapProperties
import com.jun.labs.seatreservation.service.impl.expiry.SeatMapEntry
import com.jun.labs.seatreservation.service.impl.expiry.SeatMapQuery
import io.micrometer.core.instrument.MeterRegistry
import org.slf4j.LoggerFactory
import org.springframework.stereotype.Component
import java.io.ByteArrayOutputStream
import java.time.Clock
import java.time.Duration
import java.time.Instant
import java.util.concurrent.ConcurrentHashMap
import java.util.Base64
import java.util.concurrent.atomic.AtomicLong
import java.util.zip.GZIPInputStream
import java.util.zip.GZIPOutputStream

/** 좌석 맵 응답 한 칸(ADR-019 설계-1) — 화면이 묻는 것은 '지금 고를 수 있나' 하나다. 누구의 홀드인지 · HELD와 RESERVED의 구별은 내지 않는다 */
data class SeatMapSeat(val seatId: Long, val section: String, val rowNo: Int, val seatNo: Int, val available: Boolean)

/**
 * bytes 형태(`seat.seat-map.cache-form=bytes`)의 응답 본문 — 맵을 DB에서 읽은 그 순간 앱 ObjectMapper로 직렬화한 JSON과 그 gzip.
 * Redis에서 꺼낸 것은 gzip만 있어(값 크기 — [SeatMapView] Redis 형식) JSON이 필요하면 그때 푼다.
 * ponytail: redis 적중에 gzip을 받지 않는 요청은 응답마다 gzip을 푼다(직렬화보다 싸다) — 그런 요청이 많은 측정을 하게 되면 Redis에 JSON도 담는다.
 */
class SeatMapBody(val gzip: ByteArray, private val plain: ByteArray?) {
    fun json(): ByteArray = plain ?: GZIPInputStream(gzip.inputStream()).use { it.readBytes() }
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

    private val local = ConcurrentHashMap<Long, Cached>()
    private val generations = ConcurrentHashMap<Long, Long>()
    private val epoch = AtomicLong()

    private data class Stamp(val epoch: Long, val generation: Long)
    /** [value] = objects면 좌석 목록 · bytes면 [SeatMapBody](한 프로세스는 한 형태만 담는다) */
    private class Cached(val value: Any, val readAt: Instant, val stamp: Stamp)

    /** Redis 값 — 읽기 시작 시각(ISO-8601) · DB를 읽기 전에 본 초기화 세대([REDIS_EPOCH_KEY]) · 맵 */
    private data class RedisEntry(val readAt: String, val epoch: Long, val seats: List<SeatMapSeat>)

    /** 초기화 세대 올림이 실패한 인스턴스가 Redis를 건너뛰는 끝 시각(앱 Clock) — 그때까지 DB로 답한다(R2-B) */
    @Volatile private var redisBypassUntil: Instant = Instant.MIN

    fun seats(scheduleId: Long): List<SeatMapSeat> = when (mode) {
        SeatMapMode.NONE -> {
            val readAt = clock.instant()
            val seats = readDb(scheduleId)
            SeatMapTestHooks.afterDbRead?.invoke(scheduleId)
            respond(seats, readAt, fromDb)
        }
        SeatMapMode.TTL, SeatMapMode.EVENT -> local(scheduleId) { it }
        SeatMapMode.REDIS -> redis(scheduleId, objectsInRedis)
    }

    /** bytes 형태의 응답 본문(ttl · redis · event — [servesBytes]일 때만) */
    fun body(scheduleId: Long): SeatMapBody {
        check(servesBytes) { "seat.seat-map.cache-form=bytes · mode가 none이 아닐 때만 쓴다" }
        return if (mode == SeatMapMode.REDIS) redis(scheduleId, bytesInRedis) else local(scheduleId, ::toBody)
    }

    /** 캐시를 거치지 않고 DB를 읽는다(SSE 첫 맵 — 설계-3 셋째 문단) */
    fun readDb(scheduleId: Long): List<SeatMapSeat> = query.seats(scheduleId).map { it.toSeat() }

    /** 그 회차 [seatIds]의 지금 보이는 상태(SSE 변경 전송) */
    fun readChanges(scheduleId: Long, seatIds: Collection<Long>): List<SeatMapChange> =
        query.seatsIn(scheduleId, seatIds).map { SeatMapChange(it.seatId, it.status == SeatStatus.AVAILABLE) }

    /** event 무효화(커밋 뒤 — SeatMapChanges) — 세대를 먼저 올리고 항목을 지운다 */
    fun invalidate(scheduleId: Long) {
        generations.merge(scheduleId, 1L, Long::plus)
        local.remove(scheduleId)
    }

    /**
     * 전체 비움(loadtest 초기화 커밋 뒤 — 지워진 회차의 맵이 남지 않게). 앱 메모리 + redis 모드면 Redis의 초기화 세대([REDIS_EPOCH_KEY])를 올린다 —
     * 세대가 다른 Redis 맵은 어느 인스턴스도 꺼내 쓰지 않는다(초기화 전에 DB를 읽고 뒤에 적재한 맵 포함 — 앱 여러 대 공통). 옛 키는 Redis 만료가 치운다.
     * 세대 올림이 실패하면 지표(op=clear)로 세고 초기화를 막지 않으며, 이 인스턴스는 TTL 동안 Redis를 건너뛰고 DB로 답한다(그 사이 옛 맵은 TTL이 지난다).
     * ponytail: 세대 올림 실패를 다른 인스턴스는 모른다 — 그 인스턴스들은 TTL 동안 초기화 전 맵을 낼 수 있다(초기화는 측정 도구 · 실패는 지표로 드러난다).
     * 다른 모드는 Redis에 닿지 않는다.
     */
    fun clearAll() {
        epoch.incrementAndGet()
        local.clear()
        if (mode != SeatMapMode.REDIS) return
        try {
            redis.increment(REDIS_EPOCH_KEY)
        } catch (e: RuntimeException) {
            redisBypassUntil = clock.instant().plus(ttl)
            meters.counter(REDIS_FAILURES_METRIC, "op", "clear").increment()
            log.warn("좌석 맵 Redis 초기화 세대 올림 실패 — 이 인스턴스는 {}까지 Redis를 건너뛰고 DB로 답한다: {}", redisBypassUntil, e.toString())
        }
    }

    private fun stamp(scheduleId: Long) = Stamp(epoch.get(), generations[scheduleId] ?: 0L)

    /** [make] = DB에서 읽은 맵 → 캐시에 담을 형태(objects는 그대로 · bytes는 [toBody]) */
    @Suppress("UNCHECKED_CAST")
    private fun <T : Any> local(scheduleId: Long, make: (List<SeatMapSeat>) -> T): T {
        val before = stamp(scheduleId)
        val now = clock.instant()
        local[scheduleId]?.takeIf { it.stamp == before && fresh(it.readAt, now) }?.let { return respond(it.value as T, it.readAt, fromCache) }
        val readAt = clock.instant()
        val seats = readDb(scheduleId)
        SeatMapTestHooks.afterDbRead?.invoke(scheduleId)
        val value = make(seats)
        if (stamp(scheduleId) == before) local[scheduleId] = Cached(value, readAt, before)
        return respond(value, readAt, fromDb)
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
            // 읽을 수 없는 값(JSON · 시각 · base64 형식) — 없는 것으로 보고 DB로(조용히 넘기지 않는다: get 실패로 센다)
            val entry = raw?.let { form.decode(it) }
            if (entry != null && entry.epoch == current && readAt.isBefore(entry.readAt.plus(ttl))) return respond(entry.value, entry.readAt, fromCache)
        } catch (e: Exception) {
            redisFailure("get", scheduleId, e)
        }
        val seats = readDb(scheduleId)
        SeatMapTestHooks.afterDbRead?.invoke(scheduleId)
        val value = form.make(seats)
        if (current != null) {
            try {
                redis.set(key, form.encode(RedisValue(readAt, current, value)), ttl.plus(REDIS_EXPIRY_SLACK))
            } catch (e: RuntimeException) {
                redisFailure("put", scheduleId, e)
            }
        }
        return respond(value, readAt, fromDb)
    }

    /** Redis에서 꺼낸 값 — 읽기 시작 시각 · 그때 본 초기화 세대 · 담은 형태 */
    private class RedisValue<T>(val readAt: Instant, val epoch: Long, val value: T)

    /** 캐시 형태별 Redis 키 · 값 형식 */
    private class RedisForm<T : Any>(
        val keyPrefix: String,
        val make: (List<SeatMapSeat>) -> T,
        val encode: (RedisValue<T>) -> String,
        val decode: (String) -> RedisValue<T>,
    )

    /** objects: `seatmap:{회차}` = JSON `{readAt, epoch, seats}`(1단계 그대로) */
    private val objectsInRedis = RedisForm<List<SeatMapSeat>>(
        REDIS_KEY_PREFIX,
        { it },
        { mapper.writeValueAsString(RedisEntry(it.readAt.toString(), it.epoch, it.value)) },
        { raw -> mapper.readValue<RedisEntry>(raw).let { RedisValue(Instant.parse(it.readAt), it.epoch, it.seats) } },
    )

    /**
     * bytes: `seatmap-bytes:{회차}` = `{초기화 세대} {읽기 시작 시각 ISO-8601} {gzip 응답 본문 base64}`(공백 두 칸으로 셋).
     * gzip만 담는다 — 1만 석 JSON 약 0.7MB · gzip 약 54KB라 적중마다 Redis에서 옮기는 양이 1/10 남짓이다(JSON은 [SeatMapBody.json]이 푼다).
     * 키를 objects와 나눈다 — 형태를 바꿔 다시 띄워도 남은 objects 값(Redis 만료 전)을 읽을 수 없는 값으로 세지 않게.
     */
    private val bytesInRedis = RedisForm(
        REDIS_BYTES_KEY_PREFIX,
        ::toBody,
        { "${it.epoch} ${it.readAt} ${Base64.getEncoder().encodeToString(it.value.gzip)}" },
        { raw ->
            val parts = raw.split(' ', limit = 3)
            require(parts.size == 3) { "좌석 맵 bytes 값 형식이 아니다" }
            val gzip = Base64.getDecoder().decode(parts[2])
            require(gzip.size >= 2 && gzip[0] == 0x1f.toByte() && gzip[1] == 0x8b.toByte()) { "좌석 맵 bytes 값이 gzip이 아니다" }
            RedisValue(Instant.parse(parts[1]), parts[0].toLong(), SeatMapBody(gzip, null))
        },
    )

    /** 응답 바이트를 만든다 — 컨트롤러가 objects로 답할 때와 같은 ObjectMapper 빈 · 같은 기본 gzip(Deflater 기본 수준) */
    private fun toBody(seats: List<SeatMapSeat>): SeatMapBody {
        val json = mapper.writeValueAsBytes(seats)
        val gzip = ByteArrayOutputStream(json.size / 8 + 64).also { out -> GZIPOutputStream(out).use { it.write(json) } }.toByteArray()
        return SeatMapBody(gzip, json)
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
        const val REDIS_KEY_PREFIX = "seatmap:"
        /** bytes 형태의 맵 키 접두사(값 형식은 bytesInRedis) */
        const val REDIS_BYTES_KEY_PREFIX = "seatmap-bytes:"
        /** 초기화 세대(정수 · 없으면 0) — 초기화가 INCR한다. 맵 키 접두사와 겹치지 않는 이름 */
        const val REDIS_EPOCH_KEY = "seatmap-epoch"
        /** Redis 자체 만료 = TTL + 여유(청소용) — 낡음 판정은 앱 Clock이 한다(앱 시계와 Redis 시계가 어긋나도 TTL 지난 맵을 내지 않게) */
        private val REDIS_EXPIRY_SLACK: Duration = Duration.ofSeconds(60)
    }
}
