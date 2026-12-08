package com.jun.labs.seatreservation.adr020

import org.junit.jupiter.api.Test
import org.springframework.test.context.TestPropertySource
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * §5 1 · R1 기본 불변 — rebuild 키를 주지 않으면(per-request · full · W 0) event 캐시가 지금과 같다:
 * 무효화 뒤 동시에 온 미스 요청은 각자 DB를 읽는다(합치지 않는다 — 지금 SeatMapView.local과 같은 동작) · 응답 형식 · 헤더는 공용 R7 시험이 본다.
 * 이 클래스의 시험은 지금 코드(fc48f21dd)에서도 통과해야 한다(회귀 방지).
 */
@TestPropertySource(properties = [MAP_EVENT, FORM_BYTES, ENCODING_GZIP])
class Adr020DefaultTest : Adr020Base() {
    override val build = "full"
    override val newMetrics = false

    @Test
    fun `R1 (5-1) 키 없음 = per-request — 무효화 뒤 동시 미스 3개가 각자 DB를 읽는다`() {
        val (a) = seats(2)
        map()
        hold(a, 100) // 무효화
        val gate = DbReadGate(s, blockAll = true).also { it.install() }
        val reqs = (1..3).map { Req("r1-$it") { getRaw(gzip = true) } }
        try {
            assertTrueWithin("per-request — 미스 3개가 모두 DB를 읽고 훅에 닿는다(합치지 않는다): ${gate.calls.get()}", 15_000) { gate.calls.get() == 3 }
        } finally {
            gate.release.countDown()
        }
        reqs.forEach { it.join() }
        assertEquals(3, gate.calls.get(), "DB 읽기 3번")
        val bodies = reqs.map { assertEquals(200, it.response!!.status); jsonOf(it.response!!) }
        bodies.forEach { assertContentEquals(fullReadJson(), it, "모두 쓰기를 본 맵") }
        assertTrue(map()[a] == false)
    }
}
