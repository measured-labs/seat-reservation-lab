package com.jun.labs.seatreservation.adr020

import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapTestHooks
import org.junit.jupiter.api.Test
import org.springframework.test.context.TestPropertySource
import java.util.concurrent.TimeUnit
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * single-flight · full(§5 2 · 3 · R2 · R3). 경쟁 순서는 afterDbRead 훅에서 재생성을 멈춰 만든다.
 * '기다리는 중'은 요청 스레드가 멈춤(WAITING 류) 상태로 판정한다(시간 sleep 판정 없음).
 */
@TestPropertySource(properties = [MAP_EVENT, FORM_BYTES, ENCODING_GZIP, "$TIMING=single-flight", "$BUILD=full"])
class Adr020SingleFlightTest : Adr020Base() {
    override val build = "full"

    @Test
    fun `R3 (5-2) 무효화 뒤 동시 미스 6개 — DB 전체 읽기 1번 · 6개 모두 같은 맵 · 합류 5`() {
        val (a, b) = seats(2)
        map()
        hold(a, 100) // 무효화
        val rebuildsBefore = rebuilds("full")
        val joinedBefore = counterSum(M_JOINED)
        val gate = DbReadGate(s, blockAll = true).also { it.install() }
        val first = Req("sf-1") { getRaw(gzip = true) }
        val reqs = mutableListOf(first)
        try {
            assertTrue(gate.entered.await(15, TimeUnit.SECONDS), "첫 미스가 재생성을 시작한다")
            (2..6).forEach { i -> reqs += Req("sf-$i") { getRaw(gzip = true) } }
            awaitSettled(reqs.map { it.thread }, "미스 6개가 재생성(또는 합류)에서 멈춘다")
            assertEquals(1, gate.calls.get(), "R3 — 같은 (epoch, 세대)의 미스는 재생성 하나에 합류한다(DB 읽기 ${gate.calls.get()}번)")
        } finally {
            gate.release.countDown()
        }
        reqs.forEach { it.join() }
        assertEquals(1, gate.calls.get(), "DB 전체 읽기 1번")
        val bodies = reqs.map { assertEquals(200, it.response!!.status, "${it.error}"); jsonOf(it.response!!) }
        val expected = fullReadJson()
        bodies.forEach { assertContentEquals(expected, it, "6개 모두 같은 맵(쓰기를 본 맵)") }
        assertEquals(mapOf(a to false, b to true), map())
        assertEquals(1.0, rebuilds("full") - rebuildsBefore, "R8 — $M_REBUILDS{build=full} +1(DB 읽기를 시작한 재생성마다 1)")
        assertEquals(5.0, counterSum(M_JOINED) - joinedBefore, "R8 — $M_JOINED +5(자기가 시작하지 않은 재생성의 결과를 받은 요청)")
    }

    @Test
    fun `R2 R3 (5-3) 재생성 도중 커밋 · 무효화 뒤 시작한 조회는 그 쓰기를 본다 — 옛 재생성에 합류하지 않고 · 동시 재생성은 1개`() {
        val (a, b) = seats(2)
        val gate = DbReadGate(s, blockAll = true).also { it.install() }
        val old = Req("old") { getRaw(gzip = true) } // 캐시 없음 → 재생성 A(쓰기 전 상태를 읽음)
        val fresh: Req
        try {
            assertTrue(gate.entered.await(15, TimeUnit.SECONDS), "재생성 A가 DB를 읽고 멈춘다")
            hold(a, 100) // 커밋 + 신호(세대 +1) — A는 이미 읽었다
            fresh = Req("fresh") { getRaw(gzip = true) }
            awaitSettled(listOf(fresh.thread), "쓰기 뒤 시작한 조회가 기다린다")
            assertEquals(1, gate.calls.get(), "R3 — 옛 세대 재생성이 도는 동안 새 재생성을 시작하지 않는다(동시 재생성 최대 1 · DB 읽기 ${gate.calls.get()}번)")
        } finally {
            gate.release.countDown()
        }
        old.join(); fresh.join()
        assertEquals(mapOf(a to true, b to true), mapOf(*objectMapper.readTree(jsonOf(old.response!!)).map { it["seatId"].asLong() to it["available"].asBoolean() }.toTypedArray()), "A 자신은 읽은 시점의 맵")
        assertEquals(200, fresh.response!!.status, "${fresh.error}")
        assertContentEquals(fullReadJson(), jsonOf(fresh.response!!), "R2 — 조회 시작 전에 커밋 · 무효화된 쓰기가 보인다(옛 재생성에 합류하지 않음)")
        assertEquals(2, gate.calls.get(), "A 뒤의 재생성 하나")
        assertEquals(mapOf(a to false, b to true), map(), "옛 맵이 캐시에 남지 않았다")
    }

    @Test
    fun `R2 (5-3) 전체 비움 전에 시작한 재생성의 결과는 비움 뒤 조회에 나가지 않는다(epoch)`() {
        val (a) = seats(1)
        val gate = DbReadGate(s, blockAll = true).also { it.install() }
        val old = Req("old") { getRaw(gzip = true) }
        val fresh: Req
        try {
            assertTrue(gate.entered.await(15, TimeUnit.SECONDS), "재생성 A가 DB를 읽고 멈춘다")
            jdbcTemplate.update("UPDATE product_seat SET status = 'HELD' WHERE id = ?", a) // 신호 없는 변경 — 비움 뒤 DB를 읽어야만 보인다
            changes.publishAll() // 트랜잭션 밖 → 곧바로 전체 비움(epoch +1)
            fresh = Req("fresh") { getRaw(gzip = true) }
            awaitSettled(listOf(fresh.thread), "비움 뒤 조회가 기다린다")
            assertEquals(1, gate.calls.get(), "R3 — 옛 epoch 재생성이 도는 동안 새 재생성을 시작하지 않는다(DB 읽기 ${gate.calls.get()}번)")
        } finally {
            gate.release.countDown()
        }
        old.join(); fresh.join()
        assertEquals(200, fresh.response!!.status, "${fresh.error}")
        assertContentEquals(fullReadJson(), jsonOf(fresh.response!!), "R2 — 비움 전 재생성(a=true)의 결과가 비움 뒤 조회에 나가지 않는다")
        assertEquals(mapOf(a to false), map())
    }

    @Test
    fun `R3 재생성이 실패하면 기다리던 요청도 실패를 받고 다음 요청은 다시 시도한다`() {
        val (a) = seats(1)
        val failuresBefore = counterSum(M_REBUILD_FAILURES)
        val gate = DbReadGate(s, blockAll = true, failFirst = true).also { it.install() }
        val reqs = mutableListOf(Req("f-1") { getRaw(gzip = true) })
        try {
            assertTrue(gate.entered.await(15, TimeUnit.SECONDS), "재생성이 DB를 읽고 멈춘다")
            (2..4).forEach { i -> reqs += Req("f-$i") { getRaw(gzip = true) } }
            awaitSettled(reqs.map { it.thread }, "미스 4개가 멈춘다")
        } finally {
            gate.release.countDown()
        }
        reqs.forEach { it.join() }
        assertEquals(1, gate.calls.get(), "재생성 하나(DB 읽기 ${gate.calls.get()}번)")
        reqs.forEach { assertTrue(it.failed, "합류한 요청도 재생성 실패를 받는다(${it.thread.name}: status=${it.response?.status} error=${it.error})") }
        assertTrue(counterSum(M_REBUILD_FAILURES) - failuresBefore >= 1.0, "R8 — $M_REBUILD_FAILURES 증가")
        SeatMapTestHooks.afterDbRead = null
        assertEquals(mapOf(a to true), map(), "다음 요청은 다시 시도해 성공한다")
    }
}
