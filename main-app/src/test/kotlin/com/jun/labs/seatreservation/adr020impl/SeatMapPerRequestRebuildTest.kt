package com.jun.labs.seatreservation.adr020impl

import com.jun.labs.seatreservation.adr019impl.MAP_EVENT
import com.jun.labs.seatreservation.adr019impl.SeatMapImplBase
import org.junit.jupiter.api.Test
import org.springframework.test.context.TestPropertySource
import kotlin.test.assertEquals
import kotlin.test.assertNull

/**
 * ADR-020 R1 — 키를 주지 않은 event(per-request)는 지금 그대로: 동시 미스는 요청마다 DB를 읽고(합류 없음) · `seat.seatmap.requests` source 지표도 지금처럼
 * 요청마다 db로 센다. 새 재생성 지표는 DB 읽기마다 1이다.
 */
@TestPropertySource(properties = [MAP_EVENT])
class SeatMapPerRequestRebuildTest : SeatMapImplBase() {

    private fun counter(name: String): Double = meters.find(name).counters().sumOf { it.count() }

    @Test
    fun `R1 — per-request는 동시 미스마다 DB를 읽는다 · source=db와 재생성 지표가 요청 수와 같다 · 합류 0`() {
        val (a) = seats(1)
        // 다섯 요청이 모두 DB를 읽을 때까지 각 재생성을 멈춘다 — 서로 기다리지 않는다면(합류 없음) 다섯이 동시에 여기 닿는다
        val all = java.util.concurrent.CountDownLatch(5)
        val reads = java.util.concurrent.atomic.AtomicInteger()
        com.jun.labs.seatreservation.service.impl.seatmap.SeatMapTestHooks.afterDbRead = { id ->
            if (id == s) {
                reads.incrementAndGet()
                all.countDown()
                all.await(30, java.util.concurrent.TimeUnit.SECONDS)
            }
        }
        val db0 = requests("event", "db")
        val rebuilds0 = counter(M_REBUILDS)
        val joined0 = counter(M_JOINED)
        val rs = (1..5).map { Request("r-$it") { map() } }.map { it.join() }
        rs.forEach { assertNull(it.failure, "${it.thread.name}: ${it.failure}"); assertEquals(mapOf(a to true), it.result) }
        assertEquals(0L, all.count, "다섯이 동시에 DB를 읽었다(서로 기다리지 않음)")
        assertEquals(5, reads.get())
        assertEquals(db0 + 5, requests("event", "db"), "source=db = 요청 수(지금 그대로)")
        assertEquals(rebuilds0 + 5, counter(M_REBUILDS), "재생성 지표 = DB 읽기 수")
        assertEquals(joined0, counter(M_JOINED), "per-request에는 합류가 없다")
    }
}
