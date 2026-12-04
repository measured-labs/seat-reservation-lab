package com.jun.labs.seatreservation.adr020impl

import com.jun.labs.seatreservation.adr019bytesimpl.FORM_BYTES
import com.jun.labs.seatreservation.adr019impl.MAP_EVENT
import com.jun.labs.seatreservation.adr019impl.SeatMapImplBase
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapChanges
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.dao.DataAccessResourceFailureException
import org.springframework.test.context.TestPropertySource
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/**
 * ADR-020 single-flight(명세 R2 · R3) — 경합 순서는 [BlockFirstRead](afterDbRead에서 첫 재생성을 멈춤)로 만든다.
 * 합류 여부는 재생성 수(afterDbRead 수 · `seat.seatmap.rebuilds`)와 합류 지표로 보고, 신선도는 멈춘 사이 커밋한 쓰기가 응답에 보이는지로 본다.
 */
@TestPropertySource(properties = [MAP_EVENT, TIMING_SINGLE_FLIGHT])
class SeatMapSingleFlightTest : SeatMapImplBase() {
    @Autowired lateinit var changes: SeatMapChanges

    private fun count(name: String): Double = meters.find(name).counters().sumOf { it.count() }
    private fun rebuilds(): Double = meters.find(M_REBUILDS).tags("build", "full").counter()?.count() ?: 0.0

    @Test
    fun `R3 — 동시 미스 N개는 DB 읽기 1번을 함께 받는다(합류 N-1 · 모두 같은 맵)`() {
        val (a, b) = seats(2)
        val hook = BlockFirstRead(s).also { it.install() }
        val rebuilds0 = rebuilds()
        val joined0 = count(M_JOINED)
        val leader = Request("leader") { map() }
        hook.awaitFirstRead()
        val others = (1..7).map { Request("joiner-$it") { map() } }
        awaitParked(others, "나머지 요청은 진행 중 재생성을 기다린다")
        assertEquals(1, hook.reads.get(), "기다리는 동안 두 번째 재생성이 시작되지 않는다")
        hook.release.countDown()
        (others + leader).forEach { it.join() }
        (others + leader).forEach { assertNull(it.failure, "${it.thread.name}: ${it.failure}") }
        (others + leader).forEach { assertEquals(mapOf(a to true, b to true), it.result, it.thread.name) }
        assertEquals(1, hook.reads.get(), "DB 읽기는 1번")
        assertEquals(rebuilds0 + 1, rebuilds(), "재생성 지표 1")
        assertEquals(joined0 + 7, count(M_JOINED), "합류 지표 = 기다린 요청 수")
        val hits = requests("event", "cache")
        map()
        assertEquals(hits + 1, requests("event", "cache"), "재생성 결과는 캐시에 담겼다")
    }

    @Test
    fun `source 지표 — 동시 미스 N개 중 재생성한 요청만 source=db +1 · 합류한 N-1은 source=cache(ADR-019 계약 — DB를 읽었으면 db)`() {
        seats(2)
        val hook = BlockFirstRead(s).also { it.install() }
        val db0 = requests("event", "db")
        val cache0 = requests("event", "cache")
        val joined0 = count(M_JOINED)
        val leader = Request("leader") { map() }
        hook.awaitFirstRead()
        val others = (1..7).map { Request("joiner-$it") { map() } }
        awaitParked(others, "나머지 요청은 진행 중 재생성을 기다린다")
        hook.release.countDown()
        (others + leader).forEach { it.join() }
        (others + leader).forEach { assertNull(it.failure, "${it.thread.name}: ${it.failure}") }
        assertEquals(1, hook.reads.get(), "DB 읽기는 1번")
        assertEquals(db0 + 1, requests("event", "db"), "source=db = DB를 읽은 요청 수(재생성한 요청 1)")
        assertEquals(cache0 + 7, requests("event", "cache"), "합류한 요청은 source=cache")
        assertEquals(joined0 + 7, count(M_JOINED), "합류 수는 합류 지표가 따로 센다")
    }

    @Test
    fun `R2 · R3 — 옛 세대 재생성 중 커밋된 쓰기 뒤의 조회는 거기 합류하지 않고 다음 재생성 하나를 함께 받는다`() {
        val (a, b) = seats(2)
        val hook = BlockFirstRead(s).also { it.install() }
        val rebuilds0 = rebuilds()
        val old = Request("old") { map() }
        hook.awaitFirstRead()
        hold(a, 100) // 커밋 + 무효화 — 옛 재생성은 이 쓰기 전에 DB를 읽었다
        val fresh = (1..4).map { Request("fresh-$it") { map() } }
        awaitParked(fresh, "새 세대 요청은 옛 재생성이 끝나기를 기다린다")
        assertEquals(1, hook.reads.get(), "옛 재생성이 도는 동안 새 재생성이 시작되지 않는다(회차당 1개)")
        hook.release.countDown()
        (fresh + old).forEach { it.join() }
        (fresh + old).forEach { assertNull(it.failure, "${it.thread.name}: ${it.failure}") }
        assertEquals(mapOf(a to true, b to true), old.result, "옛 재생성을 시작한 요청 자신은 읽은 시점의 맵")
        fresh.forEach { assertEquals(mapOf(a to false, b to true), it.result, "${it.thread.name} — 조회 전에 커밋된 쓰기가 보인다(옛 재생성에 합류 안 함)") }
        assertEquals(2, hook.reads.get(), "옛 재생성 1 + 다음 재생성 1(새 세대 요청 넷이 하나를 함께 받는다)")
        assertEquals(rebuilds0 + 2, rebuilds())
        assertEquals(mapOf(a to false, b to true), map(), "캐시에는 새 맵")
    }

    @Test
    fun `R2 — 전체 비움 전에 시작한 재생성의 결과는 비움 뒤 조회에 나가지 않는다(세대가 같아도)`() {
        val (a) = seats(1)
        val hook = BlockFirstRead(s).also { it.install() }
        val old = Request("before-clear") { map() }
        hook.awaitFirstRead()
        // 초기화 커밋을 흉내 낸다: 신호 없이 DB를 바꾸고 전체 비움만 — 회차 세대는 그대로이고 epoch만 오른다
        jdbcTemplate.update("UPDATE product_seat SET status = 'HELD' WHERE id = ?", a)
        changes.publishAll()
        val after = (1..3).map { Request("after-clear-$it") { map() } }
        awaitParked(after, "비움 뒤 요청은 비움 전 재생성을 기다린다(합류하지 않음)")
        hook.release.countDown()
        (after + old).forEach { it.join() }
        (after + old).forEach { assertNull(it.failure, "${it.thread.name}: ${it.failure}") }
        assertEquals(mapOf(a to true), old.result, "비움 전 재생성은 읽은 시점의 맵")
        after.forEach { assertEquals(mapOf(a to false), it.result, "${it.thread.name} — 비움 뒤 상태") }
        assertEquals(2, hook.reads.get())
        assertEquals(mapOf(a to false), map(), "비움 전 맵은 캐시에 남지 않았다")
    }

    @Test
    fun `R3 — 재생성이 실패하면 기다린 요청도 같은 실패를 받고 · 다음 요청은 다시 시도한다`() {
        val (a) = seats(1)
        val hook = BlockFirstRead(s) { throw DataAccessResourceFailureException("주입: DB 실패") }.also { it.install() }
        val failures0 = count(M_FAILURES)
        val leader = Request("leader") { mapRaw() }
        hook.awaitFirstRead()
        val joiners = (1..3).map { Request("joiner-$it") { mapRaw() } }
        awaitParked(joiners, "합류")
        hook.release.countDown()
        (joiners + leader).forEach { it.join() }
        val cause = { r: Request<*> -> generateSequence<Throwable>(assertNotNull(r.failure, "${r.thread.name}는 실패해야 한다")) { it.cause }.last() }
        val leaderCause = cause(leader)
        assertTrue(leaderCause is DataAccessResourceFailureException, "재생성 요청: $leaderCause")
        joiners.forEach {
            val c = cause(it)
            assertEquals<Any>(leaderCause.javaClass, c.javaClass, "${it.thread.name} — DB 실패와 같은 오류")
            assertEquals(leaderCause.message, c.message, it.thread.name)
        }
        assertEquals(failures0 + 1, count(M_FAILURES), "실패 지표는 재생성 1번")
        assertEquals(mapOf(a to true), map(), "다음 요청은 다시 시도해 성공한다")
        assertEquals(2, hook.reads.get())
    }

    @Test
    fun `R8 — event에서 재생성 지표 이름이 모두 보인다(stale은 등록만)`() {
        seats(1)
        map()
        for (name in listOf(M_REBUILDS, M_REBUILD_DURATION, M_JOINED, M_STALE, M_FAILURES)) assertTrue(meters.find(name).meters().isNotEmpty(), name)
        assertNotNull(meters.find(M_REBUILD_DURATION).tags("build", "full").timer()).also { assertTrue(it.count() >= 1) }
    }
}

/** 같은 합류를 bytes 형태(기본 cache-form)로 — 응답 본문이 담긴 바이트 하나에서 나간다 */
@TestPropertySource(properties = [MAP_EVENT, TIMING_SINGLE_FLIGHT, FORM_BYTES])
class SeatMapSingleFlightBytesTest : SeatMapImplBase() {
    @Test
    fun `R3 · R7 — bytes 형태도 동시 미스 N개가 DB 읽기 1번을 받고 응답 바이트 · 헤더가 같다`() {
        seats(3)
        val hook = BlockFirstRead(s).also { it.install() }
        val get = { mockMvc.perform(org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get("/api/schedules/$s/seats").header("Accept-Encoding", "gzip")).andReturn().response }
        val leader = Request("leader") { get() }
        hook.awaitFirstRead()
        val others = (1..4).map { Request("joiner-$it") { get() } }
        awaitParked(others, "합류")
        hook.release.countDown()
        (others + leader).forEach { it.join() }
        assertEquals(1, hook.reads.get())
        val first = assertNotNull(leader.result)
        (others + leader).forEach {
            val r = assertNotNull(it.result, "${it.thread.name}: ${it.failure}")
            assertEquals(200, r.status)
            assertEquals("gzip", r.getHeader("Content-Encoding"), it.thread.name)
            assertEquals("Accept-Encoding", r.getHeader("Vary"), it.thread.name)
            assertTrue(first.contentAsByteArray.contentEquals(r.contentAsByteArray), "${it.thread.name} — 같은 바이트")
        }
    }
}
