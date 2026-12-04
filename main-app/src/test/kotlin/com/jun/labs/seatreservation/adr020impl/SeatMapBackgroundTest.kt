package com.jun.labs.seatreservation.adr020impl

import com.fasterxml.jackson.databind.ObjectMapper
import com.jun.labs.seatreservation.adr019impl.MAP_EVENT
import com.jun.labs.seatreservation.adr019impl.SeatMapImplBase
import com.jun.labs.seatreservation.domain.ProductSchedule
import com.jun.labs.seatreservation.domain.ProductSeat
import com.jun.labs.seatreservation.service.RebuildTiming
import com.jun.labs.seatreservation.service.SeatMapCacheForm
import com.jun.labs.seatreservation.service.SeatMapMode
import com.jun.labs.seatreservation.service.SeatMapProperties
import com.jun.labs.seatreservation.service.impl.expiry.SeatMapQuery
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapChanges
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapRedis
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapTestHooks
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapView
import io.micrometer.core.instrument.simple.SimpleMeterRegistry
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.dao.DataAccessResourceFailureException
import org.springframework.test.annotation.DirtiesContext
import org.springframework.test.context.TestPropertySource
import java.time.Clock
import java.time.Duration
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlin.test.assertEquals
import kotlin.test.assertTrue

const val TIMING_BACKGROUND = "seat.seat-map.rebuild.timing=background"

/**
 * ADR-020 background(명세 R4 · ADR 설계-3) 구현 시험. 앞 넷은 앱의 뷰(W 0 · HTTP 선점 · 해제가 커밋 뒤 무효화)로, 뒤 셋은 W · 스케줄러를 보려고
 * 따로 만든 뷰(각자 스케줄러 · 지표 레지스트리 — 무효화는 직접 부른다)로 본다. 경합 순서는 afterDbRead 훅에서 재생성을 멈춰 만든다.
 */
@TestPropertySource(properties = [MAP_EVENT, TIMING_BACKGROUND])
@DirtiesContext(classMode = DirtiesContext.ClassMode.AFTER_CLASS)
class SeatMapBackgroundTest : SeatMapImplBase() {
    @Autowired lateinit var changes: SeatMapChanges
    @Autowired lateinit var query: SeatMapQuery
    @Autowired lateinit var redis: SeatMapRedis
    @Autowired lateinit var mapper: ObjectMapper

    private fun count(name: String): Double = meters.find(name).counters().sumOf { it.count() }

    /** 5초 안에 끝나야 하는 조회(재생성을 기다리면 훅이 풀릴 때까지 끝나지 않는다) */
    private fun quickMap(why: String): Map<Long, Boolean> {
        val r = Request(why) { map() }
        r.thread.join(5_000)
        assertTrue(!r.thread.isAlive, "$why — 맵이 있으면 조회는 재생성을 기다리지 않는다")
        return r.result ?: throw AssertionError("$why: ${r.failure}", r.failure)
    }

    @Test
    fun `낡은 맵 즉시 응답 — 무효화 뒤 재생성이 멈춰 있어도 조회는 옛 맵을 캐시에서 받고 낡은 응답으로 센다 · 재생성은 스케줄러 스레드가 한다`() {
        val (a, b) = seats(2)
        map()
        val readers = CopyOnWriteArrayList<String>()
        val entered = CountDownLatch(1)
        val release = CountDownLatch(1)
        SeatMapTestHooks.afterDbRead = { id ->
            if (id == s) {
                readers += Thread.currentThread().name
                entered.countDown()
                release.await(30, TimeUnit.SECONDS)
            }
        }
        val stale0 = count(M_STALE)
        val cache0 = requests("event", "cache")
        val db0 = requests("event", "db")
        hold(a, 100)
        assertTrue(entered.await(10, TimeUnit.SECONDS), "무효화가 재생성을 예약해 뒤에서 시작한다")
        assertEquals(mapOf(a to true, b to true), quickMap("재생성이 멈춘 동안"), "옛 맵")
        assertEquals(mapOf(a to true, b to true), quickMap("다시"), "옛 맵")
        assertEquals(stale0 + 2, count(M_STALE), "낡은 응답 수")
        assertEquals(cache0 + 2, requests("event", "cache"), "낡은 맵도 캐시 응답")
        assertEquals(db0, requests("event", "db"), "조회는 DB를 읽지 않았다")
        release.countDown()
        assertTrueWithin("재생성 뒤 새 맵") { map() == mapOf(a to false, b to true) }
        assertEquals(listOf("seatmap-rebuild"), readers, "재생성은 한 번 · 스케줄러 스레드에서")
        val stale1 = count(M_STALE)
        map()
        assertEquals(stale1, count(M_STALE), "새 맵 응답은 낡은 응답이 아니다")
    }

    @Test
    fun `재생성 중 무효화 — 조회가 없어도 결과를 담은 뒤 다시 예약해 마지막 쓰기가 담긴다`() {
        val (a, b) = seats(2)
        map()
        val hook = BlockFirstRead(s).also { it.install() }
        hold(a, 100)
        hook.awaitFirstRead()
        hold(b, 101) // 멈춘 재생성은 이 쓰기 전에 DB를 읽었다
        hook.release.countDown()
        // 여기서는 조회하지 않는다 — 다시 예약하는 것은 재생성의 끝이다(낡은 조회가 아니라)
        assertTrueWithin("재생성 중 무효화가 다음 재생성을 예약했다(조회 없이)") { hook.reads.get() >= 2 }
        assertTrueWithin("마지막 쓰기가 담긴다") { map() == mapOf(a to false, b to false) }
        assertEquals(2, hook.reads.get(), "재생성 2번")
    }

    @Test
    fun `오래된 결과 — 전체 비움 전에 시작한 뒤 재생성이 비움 뒤에 끝나도 그 맵은 담기지도 나가지도 않는다`() {
        val (a, b) = seats(2)
        map()
        val hook = BlockFirstRead(s).also { it.install() }
        hold(a, 100)
        hook.awaitFirstRead() // 비움 전 epoch의 재생성이 a만 본 맵을 들고 멈췄다
        jdbcTemplate.update("UPDATE product_seat SET status = 'HELD' WHERE id = ?", b) // 초기화 흉내 — 신호 없이 바꾸고 전체 비움만
        changes.publishAll()
        hook.release.countDown()
        Thread.sleep(300) // 옛 재생성이 끝날 때까지(DB 읽기는 이미 끝났다 — 남은 것은 직렬화 · 담기)
        assertEquals(mapOf(a to false, b to false), map(), "비움 뒤 첫 조회는 비움 뒤 상태(옛 재생성의 a만 본 맵이 아니다)")
        assertEquals(2, hook.reads.get(), "비움 전 재생성 1 + 비움 뒤 조회의 재생성 1")
        assertEquals(mapOf(a to false, b to false), map(), "캐시에는 비움 뒤 맵")
    }

    @Test
    fun `전체 비움 중 뒤 재생성이 돌면 비움 뒤 첫 조회는 그것에 합류하지 않고 기다려 지금 상태를 받는다`() {
        val (a, b) = seats(2)
        map()
        val hook = BlockFirstRead(s).also { it.install() }
        hold(a, 100)
        hook.awaitFirstRead()
        jdbcTemplate.update("UPDATE product_seat SET status = 'HELD' WHERE id = ?", b)
        changes.publishAll()
        val after = Request("after-clear") { map() }
        awaitParked(listOf(after), "비움 뒤 첫 조회는 낼 맵이 없어 기다린다")
        hook.release.countDown()
        after.join()
        assertEquals(mapOf(a to false, b to false), after.result, "비움 뒤 상태(${after.failure})")
        assertEquals(2, hook.reads.get(), "비움 전 재생성 1 + 비움 뒤 재생성 1")
    }

    @Test
    fun `전체 비움 뒤 기다림 — 맵이 없으면 조회가 직접 재생성하고(single-flight) 그 결과를 받는다`() {
        val (a) = seats(1)
        map()
        changes.publishAll()
        jdbcTemplate.update("UPDATE product_seat SET status = 'HELD' WHERE id = ?", a)
        val readers = CopyOnWriteArrayList<String>()
        SeatMapTestHooks.afterDbRead = { id -> if (id == s) readers += Thread.currentThread().name }
        val stale0 = count(M_STALE)
        assertEquals(mapOf(a to false), Request("first-after-clear") { map() }.join().result, "비움 뒤 첫 조회는 지금 상태")
        assertEquals(listOf("first-after-clear"), readers, "조회 스레드가 재생성했다(기다림)")
        assertEquals(stale0, count(M_STALE), "낡은 응답이 아니다")
    }

    @Test
    fun `source 지표 — 맵 없는 회차의 동시 미스는 재생성한 요청만 source=db +1 · 기다려 합류한 요청은 source=cache`() {
        seats(2)
        val hook = BlockFirstRead(s).also { it.install() }
        val db0 = requests("event", "db")
        val cache0 = requests("event", "cache")
        val joined0 = count(M_JOINED)
        val leader = Request("leader") { map() }
        hook.awaitFirstRead()
        val others = (1..3).map { Request("joiner-$it") { map() } }
        awaitParked(others, "맵이 없어 진행 중 재생성을 기다린다")
        hook.release.countDown()
        (others + leader).forEach { it.join() }
        (others + leader).forEach { assertEquals(null, it.failure, "${it.thread.name}: ${it.failure}") }
        assertEquals(1, hook.reads.get(), "DB 읽기는 1번")
        assertEquals(db0 + 1, requests("event", "db"), "source=db = DB를 읽은 요청 수")
        assertEquals(cache0 + 3, requests("event", "cache"), "합류한 요청은 source=cache")
        assertEquals(joined0 + 3, count(M_JOINED), "합류 수는 합류 지표가 따로 센다")
    }

    @Test
    fun `실패 뒤 재예약 — 실패한 재생성은 스스로 다시 돌지 않고 옛 맵을 낸다 · 다음 낡은 조회가 다시 예약한다`() {
        val (a) = seats(1)
        map()
        val hook = BlockFirstRead(s) { throw DataAccessResourceFailureException("주입: DB 실패") }.also { it.install() }
        hook.release.countDown()
        val failures0 = count(M_FAILURES)
        hold(a, 100)
        assertTrueWithin("뒤 재생성 실패를 센다") { count(M_FAILURES) - failures0 >= 1.0 }
        Thread.sleep(300) // W 0 — 스스로 다시 예약했다면 이미 돌았다
        assertEquals(1, hook.reads.get(), "실패한 재생성은 스스로 다시 예약하지 않는다(DB가 계속 실패할 때 혼자 돌지 않게)")
        assertEquals(mapOf(a to true), quickMap("실패 뒤"), "옛 맵을 낸다")
        assertTrueWithin("그 낡은 조회가 다시 예약해 새 맵이 담긴다") { map() == mapOf(a to false) }
        assertEquals(2, hook.reads.get())
        assertEquals(failures0 + 1, count(M_FAILURES))
    }

    // ---- 따로 만든 뷰(W · 스케줄러) ----

    private fun view(minInterval: Duration, registry: SimpleMeterRegistry) = SeatMapView(
        query,
        SeatMapProperties(
            mode = SeatMapMode.EVENT,
            cacheForm = SeatMapCacheForm.OBJECTS,
            rebuild = SeatMapProperties.Rebuild(timing = RebuildTiming.BACKGROUND, minInterval = minInterval),
        ),
        Clock.systemUTC(),
        registry,
        redis,
        mapper,
    )

    private fun SeatMapView.availability(scheduleId: Long = s) = seats(scheduleId).associate { it.seatId to it.available }
    private fun SimpleMeterRegistry.count(name: String) = find(name).counters().sumOf { it.count() }
    private fun setHeld(seatId: Long) = jdbcTemplate.update("UPDATE product_seat SET status = 'HELD' WHERE id = ?", seatId)

    @Test
    fun `예약 합치기(W) — 예약이 돌기 전 무효화 여럿은 재생성 하나로 합쳐지고 마지막 재생성 시작 + W 전에는 시작하지 않는다 · 그동안 조회는 옛 맵`() {
        val (a, b) = seats(2)
        // 예약이 무효화 열 번보다 먼저 돌지 않게(실행 속도와 무관하게) 다른 회차의 재생성으로 스케줄러 스레드 하나를 잡아 둔다 — 스케줄러 대기(R4 상한)
        val s2 = productScheduleRepository.save(ProductSchedule(productId = schedule.productId, startsAt = schedule.startsAt.plusSeconds(3600))).id!!
        productSeatRepository.save(ProductSeat(scheduleId = s2, section = "A", rowNo = 1, seatNo = 1))
        val w = Duration.ofMillis(500)
        val registry = SimpleMeterRegistry()
        val v = view(w, registry)
        val occupied = CountDownLatch(1)
        val free = CountDownLatch(1)
        try {
            v.availability(s2)
            val reads = CopyOnWriteArrayList<Long>()
            SeatMapTestHooks.afterDbRead = { id ->
                if (id == s) reads += System.nanoTime()
                if (id == s2 && Thread.currentThread().name == "seatmap-rebuild") { occupied.countDown(); free.await(30, TimeUnit.SECONDS) }
            }
            v.invalidate(s2)
            assertTrue(occupied.await(10, TimeUnit.SECONDS), "회차 2 재생성이 스케줄러 스레드를 잡았다")
            val t0 = System.nanoTime()
            assertEquals(mapOf(a to true, b to true), v.availability(), "첫 조회(맵 없음 — 직접 재생성)")
            setHeld(a)
            repeat(5) { v.invalidate(s) }
            assertEquals(mapOf(a to true, b to true), v.availability(), "예약 전 — 옛 맵")
            setHeld(b)
            repeat(5) { v.invalidate(s) }
            assertEquals(1, reads.size, "무효화 열 번 동안 예약된 재생성은 돌지 않았다(스케줄러 스레드가 잡혀 있다)")
            free.countDown()
            assertTrueWithin("예약된 재생성이 돈다", 5_000) { reads.size >= 2 }
            assertTrue(reads[1] - t0 >= w.toNanos(), "마지막 재생성 시작 + W 전에 시작하지 않는다(${(reads[1] - t0) / 1_000_000}ms < ${w.toMillis()}ms)")
            assertTrueWithin("두 쓰기가 모두 담긴다") { v.availability() == mapOf(a to false, b to false) }
            Thread.sleep(w.toMillis() * 2) // 남은 예약이 있었다면 돌았다
            assertEquals(2, reads.size, "무효화 10번이 예약 하나로 합쳐졌다(첫 조회 1 + 재생성 1)")
            assertTrue(registry.count(M_STALE) >= 1.0, "W 안 조회는 낡은 응답으로 센다")
        } finally {
            free.countDown()
            v.shutdown()
        }
    }

    @Test
    fun `W 반영 주기 — 쓰기가 W보다 짧은 간격으로 계속되는 동안에도 재생성이 돌고(무효화가 예약을 뒤로 미루지 않는다) 재생성 시작 간격은 W 이상이다`() {
        // 명세 R4 예약 시각 = max(지금, 마지막 재생성 시작 + W) — 무효화마다 '지금 + W'로 다시 미루면(debounce) 쓰기가 계속되는 동안 재생성이 돌지 않는다.
        // 시간 상한은 단언하지 않는다(실행 환경에 기댄다 — 출력만) · 재생성 시작 = DB를 읽기 시작하기 직전(beforeRebuild)
        val ids = seats(40)
        val w = Duration.ofMillis(300)
        // 훅 시각은 W 기준(마지막 재생성 시작 — RebuildState.readStarted)을 기록한 조금 뒤다(보통 마이크로초 · GC 멈춤이 끼면 더) — 그 차이만 허용한다.
        // 무효화가 W를 무시하면 간격은 쓰기 간격(≈ 50ms)이라 이 허용으로 가려지지 않는다
        val hookSlack = Duration.ofMillis(10)
        val v = view(w, SimpleMeterRegistry())
        try {
            val reads = CopyOnWriteArrayList<Long>()
            SeatMapTestHooks.beforeRebuild = { id -> if (id == s) reads += System.nanoTime() }
            v.availability() // 맵 담기(첫 재생성)
            val first = ids[0]
            setHeld(first); v.invalidate(s)
            val firstWrite = System.nanoTime()
            var seenAt: Long? = null
            var i = 1
            val until = firstWrite + Duration.ofMillis(1_500).toNanos()
            while (System.nanoTime() < until && i < ids.size) {
                Thread.sleep(50)
                setHeld(ids[i++]); v.invalidate(s)
                if (seenAt == null && v.availability()[first] == false) seenAt = System.nanoTime()
            }
            val writesEnd = System.nanoTime()
            val during = reads.count { it in firstWrite..writesEnd }
            val gaps = reads.zipWithNext { x, y -> (y - x) / 1_000_000.0 }
            println("ADR-020 W 반영 주기: W ${w.toMillis()}ms · 쓰기 ${i}번(50ms 간격) · 쓰기 도중 재생성 $during · 시작 간격 ${gaps.map { "%.1f".format(it) }}ms · 첫 쓰기 반영 ${seenAt?.let { (it - firstWrite) / 1_000_000 }}ms")
            assertTrue(during >= 1, "쓰기가 계속되는 동안 재생성 $during ≥ 1(무효화가 예약을 미루면 쓰기가 멈출 때까지 0)")
            reads.zipWithNext().forEach { (x, y) ->
                assertTrue(y - x >= (w - hookSlack).toNanos(), "재생성 시작 간격 ${(y - x) / 1_000_000.0}ms ≥ W ${w.toMillis()}ms(마지막 재생성 시작 + W 전에 시작하지 않는다)")
            }
            assertTrue(seenAt != null, "쓰기 도중 조회가 첫 쓰기 반영을 보았다(무효화가 예약을 계속 미루지 않았다)")
        } finally {
            SeatMapTestHooks.beforeRebuild = null
            v.shutdown()
        }
    }

    @Test
    fun `W 기준은 DB를 읽은 재생성 — 맵 없는 회차의 늦은 미스가 이미 담긴 맵으로 끝나면 마지막 재생성 시작을 바꾸지 않는다`() {
        // 명세 R4 예약 = max(지금, 마지막 재생성 시작 + W) — '재생성'은 DB 읽기를 시작한 것. 담긴 맵을 낸 시도(DB를 읽지 않음)는 W 기준이 아니다
        val (a) = seats(1)
        val w = Duration.ofSeconds(1)
        val v = view(w, SimpleMeterRegistry())
        try {
            val starts = CopyOnWriteArrayList<Long>()
            SeatMapTestHooks.beforeRebuild = { id -> if (id == s) starts += System.nanoTime() }
            val lateMissed = CountDownLatch(1)
            val lateGo = CountDownLatch(1)
            SeatMapTestHooks.afterMiss = { id ->
                if (id == s && Thread.currentThread().name == "late") { lateMissed.countDown(); lateGo.await(30, TimeUnit.SECONDS) }
            }
            val late = Request("late") { v.availability() }
            assertTrue(lateMissed.await(10, TimeUnit.SECONDS), "늦은 조회가 맵 없음(미스)을 보고 멈췄다")
            assertEquals(mapOf(a to true), v.availability(), "첫 조회가 재생성해 담는다")
            assertEquals(1, starts.size)
            Thread.sleep(w.toMillis() + 200) // 첫 재생성 시작 + W가 지났다
            lateGo.countDown()
            assertEquals(mapOf(a to true), late.join().result, "늦은 조회는 이미 담긴 같은 상태의 맵을 낸다(${late.failure})")
            assertEquals(1, starts.size, "늦은 조회는 DB를 읽지 않았다")
            setHeld(a)
            val signaled = System.nanoTime()
            v.invalidate(s)
            assertTrueWithin("무효화가 재생성을 예약해 돈다", 5_000) { starts.size >= 2 }
            val waited = (starts[1] - signaled) / 1_000_000
            assertTrue(waited < w.toMillis() / 2, "마지막 재생성 시작 + W가 이미 지났다 — 곧바로 재생성한다(${waited}ms · W ${w.toMillis()}ms)")
            assertTrueWithin("새 맵") { v.availability() == mapOf(a to false) }
        } finally {
            SeatMapTestHooks.beforeRebuild = null
            SeatMapTestHooks.afterMiss = null
            v.shutdown()
        }
    }

    @Test
    fun `스케줄러 대기 — 재생성 스레드는 하나라 한 회차의 재생성이 다른 회차의 재생성을 늦춘다(그동안 그 회차는 옛 맵)`() {
        val (a) = seats(1)
        val s2 = productScheduleRepository.save(ProductSchedule(productId = schedule.productId, startsAt = schedule.startsAt.plusSeconds(3600))).id!!
        val c = productSeatRepository.save(ProductSeat(scheduleId = s2, section = "A", rowNo = 1, seatNo = 1)).id!!
        val v = view(Duration.ZERO, SimpleMeterRegistry())
        try {
            v.availability(); v.availability(s2)
            val s2Reads = CopyOnWriteArrayList<Long>()
            val blocked = CountDownLatch(1)
            val release = CountDownLatch(1)
            SeatMapTestHooks.afterDbRead = { id ->
                if (id == s) { blocked.countDown(); release.await(30, TimeUnit.SECONDS) }
                if (id == s2) s2Reads += System.nanoTime()
            }
            setHeld(a); setHeld(c)
            v.invalidate(s)
            assertTrue(blocked.await(10, TimeUnit.SECONDS), "회차 1 재생성이 스케줄러 스레드를 잡았다")
            v.invalidate(s2)
            Thread.sleep(300)
            assertEquals(0, s2Reads.size, "회차 2 재생성은 스케줄러 대기 중")
            assertEquals(mapOf(c to true), v.availability(s2), "그동안 회차 2는 옛 맵")
            release.countDown()
            assertTrueWithin("회차 1이 끝나면 회차 2가 돈다") { v.availability(s2) == mapOf(c to false) }
            assertEquals(mapOf(a to false), v.availability())
        } finally {
            v.shutdown()
        }
    }

    @Test
    fun `스케줄러 거부 — 실패로 세고 옛 맵을 낸다 · 다음 낡은 조회가 다시 예약을 시도한다`() {
        val (a) = seats(1)
        val registry = SimpleMeterRegistry()
        val v = view(Duration.ZERO, registry)
        v.availability()
        v.shutdown() // 앱 종료 — 이제 예약은 거부된다
        setHeld(a)
        v.invalidate(s)
        assertEquals(1.0, registry.count(M_FAILURES), "거부를 재생성 실패로 센다")
        assertEquals(mapOf(a to true), v.availability(), "옛 맵")
        assertEquals(2.0, registry.count(M_FAILURES), "낡은 조회가 다시 예약을 시도했다(또 거부)")
        assertEquals(1.0, registry.count(M_STALE))
    }
}
