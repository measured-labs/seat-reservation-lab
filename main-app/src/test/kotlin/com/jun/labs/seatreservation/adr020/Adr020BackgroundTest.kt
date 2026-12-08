package com.jun.labs.seatreservation.adr020

import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapTestHooks
import org.junit.jupiter.api.Test
import org.springframework.test.context.TestPropertySource
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger
import kotlin.math.ceil
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * background · full · W = 300ms(§5 4 · 5 · R4).
 * '기다리지 않는다'는 재생성을 훅에서 멈춰 둔 채 조회가 제한 시간(5초) 안에 끝나는지로 본다(재생성을 기다리면 멈춘 동안 끝나지 않는다).
 */
@TestPropertySource(properties = [MAP_EVENT, FORM_BYTES, ENCODING_GZIP, "$TIMING=background", "$BUILD=full", "$MIN_INTERVAL=${Adr020BackgroundTest.W_MS}ms"])
class Adr020BackgroundTest : Adr020Base() {
    override val build = "full"
    override val background = true

    companion object {
        const val W_MS = 300L
    }

    /** 제한 시간 안에 끝나는 GET(끝나지 않으면 '조회가 재생성을 기다렸다') */
    private fun quickMap(why: String): Map<Long, Boolean> {
        val r = Req("quick") { getRaw(gzip = true) }
        r.thread.join(5_000)
        assertTrue(!r.thread.isAlive, "R4 — $why: 맵이 있으면 조회는 재생성을 기다리지 않는다(5초 안에 끝나지 않았다)")
        assertEquals(200, r.response?.status, "$why: ${r.error}")
        return objectMapper.readTree(jsonOf(r.response!!)).associate { it["seatId"].asLong() to it["available"].asBoolean() }
    }

    @Test
    fun `R4 (5-4) 맵이 있으면 무효화 뒤 조회는 기다리지 않고 옛 맵을 받는다 · 재생성 뒤 조회는 새 맵 · 낡은 응답을 센다`() {
        val (a, b) = seats(2)
        assertEquals(mapOf(a to true, b to true), map(), "첫 조회(맵 없음 — 재생성을 기다림)")
        val staleBefore = counterSum(M_STALE)
        val gate = DbReadGate(s, blockAll = true).also { it.install() }
        try {
            hold(a, 100) // 무효화 → 뒤에서 재생성 예약
            assertEquals(mapOf(a to true, b to true), quickMap("무효화 직후"), "옛 맵(낡음)")
            assertTrue(gate.entered.await(10, TimeUnit.SECONDS), "R4 — 무효화가 재생성을 예약해 뒤에서 시작한다(조회가 시작하지 않아도)")
            assertEquals(mapOf(a to true, b to true), quickMap("재생성이 멈춰 있는 동안"), "재생성 도중에도 옛 맵")
            assertTrue(counterSum(M_STALE) - staleBefore >= 2.0, "R8 — $M_STALE: 무효화 뒤 낡은 맵으로 답한 수(${counterSum(M_STALE) - staleBefore})")
        } finally {
            gate.release.countDown()
        }
        assertTrueWithin("재생성 뒤 조회는 새 맵을 받는다") { map() == mapOf(a to false, b to true) }
        SeatMapTestHooks.afterDbRead = null
    }

    @Test
    fun `R4 (5-4) W 안 연속 무효화 k번 — 재생성 수 ≤ ⌈기간 ÷ W⌉ + 1 · 마지막 쓰기가 보인다`() {
        val (a, b) = seats(2)
        map()
        val calls = AtomicInteger()
        SeatMapTestHooks.afterDbRead = { id -> if (id == s) calls.incrementAndGet() }
        val reading = AtomicBoolean(true)
        val staleBefore = counterSum(M_STALE)
        val reader = Thread {
            while (reading.get()) runCatching { getRaw(gzip = true) }
        }.apply { isDaemon = true; start() }
        val k = 40
        val start = System.nanoTime()
        try {
            repeat(k / 2) { i ->
                val h = hold(a, 1000L + i)
                Thread.sleep(20)
                assertEquals(204, releaseHold(h, 1000L + i).status, "해제")
                Thread.sleep(20)
            }
        } finally {
            reading.set(false)
            reader.join(10_000)
        }
        hold(b, 2000) // 마지막 쓰기(k + 1번째 무효화)
        val total = (System.nanoTime() - start) / 1_000_000.0 // 기간 = 첫 쓰기 시작 ~ 마지막 쓰기 끝(넓게 잡을수록 상한이 느슨 — 반대쪽으로 틀리지 않는다)
        assertTrueWithin("R4 — 쓰기가 멈추면 마지막 쓰기 뒤의 맵이 결국 담긴다") { map() == mapOf(a to true, b to false) }
        Thread.sleep(W_MS * 3) // 남은 예약이 있으면 돌게 둔다(판정은 위 조건 대기 · 이것은 세는 구간을 닫는 여유)
        val bound = ceil(total / W_MS).toInt() + 1
        assertTrue(calls.get() >= 1, "재생성이 있었다")
        assertTrue(calls.get() <= bound, "R4 — 연속 무효화 ${k + 1}번 · 기간 ${"%.0f".format(total)}ms · W ${W_MS}ms → 재생성 ${calls.get()}번 > 상한 $bound")
        assertTrue(counterSum(M_STALE) - staleBefore >= 1.0, "R8 — 쓰기 도중 조회는 낡은 맵을 받았다($M_STALE)")
    }

    @Test
    fun `R4 (5-5) 재생성 도중 무효화 — 결과를 담은 뒤 다시 예약해 결국 마지막 쓰기가 보인다`() {
        val (a, b) = seats(2)
        map()
        val gate = DbReadGate(s, blockAll = false).also { it.install() } // 첫 재생성만 멈춘다
        try {
            hold(a, 100)
            assertTrue(gate.entered.await(10, TimeUnit.SECONDS), "무효화 뒤 재생성이 뒤에서 DB를 읽고 멈춘다")
            hold(b, 101) // 재생성 도중 무효화 — 멈춘 재생성은 b를 담지 못했다
        } finally {
            gate.release.countDown()
        }
        assertTrueWithin("R4 — 마지막 쓰기(b)가 결국 보인다") { map() == mapOf(a to false, b to false) }
        assertTrue(gate.calls.get() >= 2, "재생성 도중 무효화가 다시 예약했다(재생성 ${gate.calls.get()}번)")
    }

    @Test
    fun `R4 재생성이 실패하면 옛 맵을 그대로 내고 실패를 센 뒤 다음 무효화에 다시 재생성한다`() {
        val (a, b) = seats(2)
        map()
        val failuresBefore = counterSum(M_REBUILD_FAILURES)
        DbReadGate(s, blockAll = false, failFirst = true, block = false).install()
        hold(a, 100)
        assertTrueWithin("R4 · R8 — 뒤 재생성 실패를 $M_REBUILD_FAILURES 로 센다") { counterSum(M_REBUILD_FAILURES) - failuresBefore >= 1.0 }
        assertEquals(mapOf(a to true, b to true), quickMap("재생성 실패 뒤"), "옛 맵을 그대로 낸다")
        hold(b, 101)
        assertTrueWithin("다음 무효화가 다시 예약해 새 맵이 담긴다") { map() == mapOf(a to false, b to false) }
    }
}
