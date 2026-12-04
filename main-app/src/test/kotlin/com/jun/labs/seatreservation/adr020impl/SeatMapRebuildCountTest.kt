package com.jun.labs.seatreservation.adr020impl

import com.fasterxml.jackson.databind.ObjectMapper
import com.jun.labs.seatreservation.adr019impl.MAP_EVENT
import com.jun.labs.seatreservation.adr019impl.SeatMapImplBase
import com.jun.labs.seatreservation.service.RebuildTiming
import com.jun.labs.seatreservation.service.SeatMapMode
import com.jun.labs.seatreservation.service.SeatMapProperties
import com.jun.labs.seatreservation.service.impl.expiry.SeatMapQuery
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapRedis
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapTestHooks
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapView
import io.micrometer.core.instrument.simple.SimpleMeterRegistry
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.test.context.TestPropertySource
import java.time.Clock
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicLong
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * ADR-020 가정 1(명세 §8) 실증 — 같은 앱 · 같은 부하(동시 조회 + 선점 · 해제)에서 per-request와 single-flight의 재생성 수를 견준다.
 * 두 방식을 같은 컨텍스트에서 함께 돌리려고 SeatMapView를 둘 따로 만들고(각자 지표 레지스트리), 쓰기마다 두 뷰를 모두 무효화한다(커밋 뒤 — 앱의 신호와 같은 순서).
 * 단언: single-flight 재생성 ≤ 무효화 수 + 1(상태가 바뀐 수 + 처음) · per-request > single-flight(가정 1 — 차이가 없으면 실패해 보고한다 — 명세 §8.
 * 차이의 크기는 동시 조회 수 · 코어 수에 기대므로 문턱으로 두지 않고 표준 출력에 남긴다).
 */
@TestPropertySource(properties = [MAP_EVENT])
class SeatMapRebuildCountTest : SeatMapImplBase() {
    @Autowired lateinit var query: SeatMapQuery
    @Autowired lateinit var redis: SeatMapRedis
    @Autowired lateinit var mapper: ObjectMapper

    private fun view(timing: RebuildTiming, registry: SimpleMeterRegistry) =
        SeatMapView(query, SeatMapProperties(mode = SeatMapMode.EVENT, rebuild = SeatMapProperties.Rebuild(timing = timing)), Clock.systemUTC(), registry, redis, mapper)

    @Test
    fun `가정 1 — 같은 부하에서 single-flight 재생성은 무효화 수 + 1 이하이고 per-request보다 적다`() {
        val ids = seats(300)
        val perRequestMeters = SimpleMeterRegistry()
        val singleFlightMeters = SimpleMeterRegistry()
        val perRequest = view(RebuildTiming.PER_REQUEST, perRequestMeters)
        val singleFlight = view(RebuildTiming.SINGLE_FLIGHT, singleFlightMeters)
        val stop = AtomicBoolean()
        val reads = AtomicLong()
        val readers = listOf(perRequest, singleFlight).flatMap { v ->
            (1..8).map {
                Request("reader") {
                    while (!stop.get()) {
                        v.body(s)
                        reads.incrementAndGet()
                    }
                }
            }
        }
        var invalidations = 0
        val until = System.nanoTime() + 3_000_000_000L
        var i = 0
        while (System.nanoTime() < until) {
            val seat = ids[i++ % ids.size]
            val h = hold(seat, 100L + (i % 50))
            perRequest.invalidate(s); singleFlight.invalidate(s); invalidations++
            assertStatus(204, releaseHold(h, 100L + (i % 50)), "해제")
            perRequest.invalidate(s); singleFlight.invalidate(s); invalidations++
        }
        stop.set(true)
        readers.forEach { it.join(); assertEquals(null, it.failure, "${it.failure}") }
        val pr = perRequestMeters.find(M_REBUILDS).counter()!!.count()
        val sf = singleFlightMeters.find(M_REBUILDS).counter()!!.count()
        val joined = singleFlightMeters.find(M_JOINED).counter()!!.count()
        println("ADR-020 가정 1: 무효화 $invalidations · 조회 ${reads.get()} · 재생성 per-request ${pr.toLong()} · single-flight ${sf.toLong()}(합류 ${joined.toLong()})")
        assertTrue(sf <= invalidations + 1, "single-flight 재생성($sf) ≤ 무효화($invalidations) + 1")
        assertTrue(pr > sf, "per-request($pr) > single-flight($sf) — 차이가 없으면 가정 1이 깨진 것(보고)")
    }

    @Test
    fun `무효화의 지우기 — single-flight는 신호와 지우기 사이에 새 세대로 담긴 맵을 지우지 않는다 · per-request는 기준 코드대로 지운다`() {
        // single-flight: 같은 상태로 두 번 읽지 않는다(DB 읽기 2) · per-request(기본 — R1 불변): 기준 코드처럼 무조건 지워 다음 조회가 다시 읽는다(DB 읽기 3)
        seats(2)
        for (timing in listOf(RebuildTiming.PER_REQUEST, RebuildTiming.SINGLE_FLIGHT)) {
            val v = view(timing, SimpleMeterRegistry())
            val reads = AtomicLong()
            val signaled = CountDownLatch(1)
            val go = CountDownLatch(1)
            try {
                SeatMapTestHooks.afterDbRead = { id -> if (id == s) reads.incrementAndGet() }
                v.body(s)
                SeatMapTestHooks.afterSignal = { id -> if (id == s) { signaled.countDown(); go.await(30, TimeUnit.SECONDS) } }
                val inv = Request("invalidate") { v.invalidate(s) }
                assertTrue(signaled.await(10, TimeUnit.SECONDS), "$timing: 무효화가 세대를 올리고 지우기 전에 멈췄다")
                v.body(s) // 새 세대로 DB를 읽어 담는다
                assertEquals(2L, reads.get(), "$timing: 무효화 뒤 첫 조회가 재생성했다")
                go.countDown()
                inv.join()
                assertEquals(null, inv.failure, "$timing: ${inv.failure}")
                v.body(s)
                if (timing == RebuildTiming.SINGLE_FLIGHT) {
                    assertEquals(2L, reads.get(), "$timing: 새 세대로 담긴 맵을 늦은 지우기가 지우지 않았다 — 같은 상태로 다시 읽지 않는다")
                } else {
                    assertEquals(3L, reads.get(), "$timing: 기준 코드대로 늦은 지우기가 맵을 지워 다음 조회가 다시 읽었다(R1 — 기본값 동작 불변)")
                }
            } finally {
                SeatMapTestHooks.afterSignal = null
                go.countDown()
                v.shutdown()
            }
        }
    }
}
