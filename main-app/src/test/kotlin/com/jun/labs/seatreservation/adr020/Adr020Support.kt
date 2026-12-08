package com.jun.labs.seatreservation.adr020

import com.jun.labs.seatreservation.adr019bytesimpl.gunzipOnce
import com.jun.labs.seatreservation.adr019bytesimpl.golden
import com.jun.labs.seatreservation.adr019bytesimpl.isGzip
import com.jun.labs.seatreservation.adr019bytesimpl.mixedSeats
import com.jun.labs.seatreservation.adr019bytesimpl.objectsBytes
import com.jun.labs.seatreservation.adr019impl.SeatMapImplBase
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapChanges
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapTestHooks
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapView
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.mock.web.MockHttpServletResponse
import org.springframework.test.annotation.DirtiesContext
import org.springframework.test.web.servlet.get
import org.springframework.web.servlet.mvc.method.annotation.RequestMappingHandlerAdapter
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertTrue
import kotlin.test.fail

/*
 * ADR-020 좌석 맵 재생성 합치기 blind 계약 시험(task T04 — 명세만 보고 씀 · 구현 diff 미열람 · 기준 fc48f21dd).
 * 명세: docs/plans/2026-12-04/seat-map-rebuild-coalescing/requirement-spec.md(§2 R1~R8 · §5 blind 1~8 · §10 인터페이스 고정) · 설계 docs/adr/ADR-020-seat-map-rebuild.md.
 * 키 · 값 · 지표 이름 · 훅은 명세 §10 '인터페이스 고정'을 그대로 쓴다. 새 API(설정 클래스의 새 필드 · enum)는 컴파일 시점에 참조하지 않는다 —
 * 구현 전 기준 SHA에서도 시험 모듈이 컴파일되어 '계약 위반'으로 실패하게(설정 키는 문자열 · 지표는 이름으로 찾는다).
 * 경쟁 순서는 SeatMapTestHooks.afterDbRead(§10 — 모든 재생성의 DB 읽기 직후 · 직렬화와 적재 전 · 그 재생성 스레드)에서 재생성을 멈춰 만든다.
 */
const val TIMING = "seat.seat-map.rebuild.timing"
const val BUILD = "seat.seat-map.rebuild.build"
const val MIN_INTERVAL = "seat.seat-map.rebuild.min-interval"

const val MAP_EVENT = "seat.seat-map.mode=event"
const val FORM_BYTES = "seat.seat-map.cache-form=bytes"
const val FORM_OBJECTS = "seat.seat-map.cache-form=objects"
const val ENCODING_GZIP = "seat.seat-map.bytes-encoding=gzip"

const val M_REBUILDS = "seat.seatmap.rebuilds"
const val M_REBUILD_DURATION = "seat.seatmap.rebuild.duration"
const val M_JOINED = "seat.seatmap.rebuild.joined"
const val M_STALE = "seat.seatmap.stale"
const val M_REBUILD_FAILURES = "seat.seatmap.rebuild.failures"
const val M_SIGNAL_FAILURES = "seat.seatmap.signal.failures"

/**
 * afterDbRead 훅(이 시험 회차만) — 부른 수를 세고, [release]가 열릴 때까지 멈춘다([blockAll]이면 모든 호출 · 아니면 첫 호출만).
 * [failFirst]면 첫 호출이 멈춤에서 풀린 뒤 던진다(재생성 실패 주입 — 재생성 스레드에서 DB 읽기 직후 던지는 예외).
 */
class DbReadGate(private val scheduleId: Long, private val blockAll: Boolean, private val failFirst: Boolean = false, block: Boolean = true) {
    val calls = AtomicInteger()
    val entered = CountDownLatch(1)
    val release = CountDownLatch(if (block) 1 else 0)

    fun install() {
        SeatMapTestHooks.afterDbRead = { id ->
            if (id == scheduleId) {
                val n = calls.incrementAndGet()
                entered.countDown()
                if (blockAll || n == 1) release.await(30, TimeUnit.SECONDS)
                if (failFirst && n == 1) throw IllegalStateException("시험 주입: 재생성 실패(afterDbRead)")
            }
        }
    }
}

/** 요청 하나를 자기 스레드에서 돌린다 — 스레드 상태로 '기다리는 중'을 본다 */
class Req(name: String, block: () -> MockHttpServletResponse) {
    @Volatile var response: MockHttpServletResponse? = null
    @Volatile var error: Throwable? = null
    val thread = Thread({ try { response = block() } catch (e: Throwable) { error = e } }, name).apply { isDaemon = true; start() }

    fun join(): Req = apply { thread.join(30_000); assertTrue(!thread.isAlive, "요청이 30초 안에 끝나지 않았다(${thread.name})") }
    /** 실패 = 예외(MockMvc가 처리 안 된 예외를 던진다) 또는 5xx */
    val failed: Boolean get() = error != null || (response?.status ?: 0) >= 500
}

/** 모든 스레드가 끝났거나 멈춰(WAITING · TIMED_WAITING · BLOCKED) 있는 상태가 연속 몇 번 보일 때까지 기다린다(합류 대기 · 훅 대기를 시간 sleep 없이 판정) */
fun awaitSettled(threads: List<Thread>, why: String, millis: Long = 15_000) {
    val parked = setOf(Thread.State.WAITING, Thread.State.TIMED_WAITING, Thread.State.BLOCKED)
    val until = System.nanoTime() + millis * 1_000_000
    var stable = 0
    while (stable < 4) {
        stable = if (threads.all { !it.isAlive || it.state in parked }) stable + 1 else 0
        if (System.nanoTime() > until) fail("$why — 스레드가 멈추지도 끝나지도 않았다: ${threads.map { "${it.name}=${it.state}" }}")
        Thread.sleep(50)
    }
}

/**
 * ADR-020 계약 시험 공용(MockMvc · event 모드). 하위 클래스가 `@TestPropertySource`로 timing · build · W · 형태를 준다.
 * 조합마다 컨텍스트가 생기므로 끝나면 닫는다(adr019bytesimpl과 같은 이유).
 */
@DirtiesContext(classMode = DirtiesContext.ClassMode.AFTER_CLASS)
abstract class Adr020Base : SeatMapImplBase() {
    @Autowired lateinit var adapter: RequestMappingHandlerAdapter
    @Autowired lateinit var view: SeatMapView
    @Autowired lateinit var changes: SeatMapChanges

    /** 이 조합의 build 태그 값(full · patch) */
    abstract val build: String
    /** 담는 형태가 bytes + gzip인가(아니면 objects) */
    open val bytesGzip: Boolean = true
    /** background인가 — 쓰기 뒤 맵이 바로 새것이 아니다(R4) */
    open val background: Boolean = false
    /** 재생성 지표(R8)를 이 조합에서 단언하나 — 기본 조합(R1 '지표가 지금과 같다')은 새 지표를 단언하지 않는다 */
    open val newMetrics: Boolean = true

    fun rebuilds(build: String): Double = meters.find(M_REBUILDS).tag("build", build).counter()?.count() ?: 0.0
    fun counterSum(name: String): Double = meters.find(name).counters().sumOf { it.count() }

    fun getRaw(gzip: Boolean, scheduleId: Long = s): MockHttpServletResponse =
        mockMvc.get("/api/schedules/$scheduleId/seats") { if (gzip) header("Accept-Encoding", "gzip") }.andReturn().response

    /** 응답 JSON 바이트(Content-Encoding gzip이면 한 번 푼 것) */
    fun jsonOf(r: MockHttpServletResponse): ByteArray =
        if (r.getHeaders("Content-Encoding").contains("gzip")) gunzipOnce(r.contentAsByteArray) else r.contentAsByteArray

    /** 같은 앱의 전체 읽기(DB)를 none · objects 응답과 같은 Jackson 변환기로 쓴 바이트 — '전체 읽기 맵'의 기준 */
    fun fullReadJson(scheduleId: Long = s): ByteArray = objectsBytes(adapter, view.readDb(scheduleId))

    /** gzip을 받는 GET의 JSON 바이트(200 단언) */
    fun mapJson(): ByteArray = getRaw(gzip = true).let { assertEquals(200, it.status, it.contentAsString); jsonOf(it) }

    /** 맵이 [expected]와 같아질 때까지(background) 또는 곧바로(그 밖) — 같아진 바이트를 돌려준다 */
    fun awaitMapEquals(expected: ByteArray, why: String, millis: Long = 10_000): ByteArray {
        val until = System.nanoTime() + millis * 1_000_000
        while (true) {
            val got = mapJson()
            if (got.contentEquals(expected)) return got
            if (!background || System.nanoTime() > until) {
                assertContentEquals(expected, got, "$why — 맵이 전체 읽기와 다르다:\n기대 ${String(expected).take(600)}\n실제 ${String(got).take(600)}")
            }
            Thread.sleep(50)
        }
    }

    /**
     * R7 · R8(§5 8) — 응답 형식 · 헤더 · 상태 코드가 지금과 같다(조합 무관):
     * gzip을 받는 요청 → bytes + gzip이면 Content-Encoding gzip · Vary Accept-Encoding · 풀면 none 응답(전체 읽기를 objects 변환기로 쓴 바이트)과 같다 ·
     * 받지 않는 요청 → 압축 없이 같은 JSON. objects 형태는 지금처럼 Content-Encoding이 없다(MockMvc — 서버 압축 없음). 쓰기 뒤 재생성 경로에서도 같다.
     * 회차 없음 404. R8: 재생성이 일어난 뒤 `seat.seatmap.rebuilds{build}` · `seat.seatmap.rebuild.duration{build}`가 나온다.
     */
    @Test
    fun `R7 R8 (5-8) 응답 형식 · 헤더 · 상태 코드가 지금과 같고 재생성 지표가 build 태그로 나온다`() {
        val seats = mixedSeats(20)
        val free = seats.filter { it.status.name == "AVAILABLE" }
        fun check(why: String) {
            val expected = fullReadJson()
            for (gzip in listOf(true, false)) {
                val r = getRaw(gzip)
                assertEquals(200, r.status, "$why gzip=$gzip")
                assertTrue(r.contentType.orEmpty().startsWith("application/json"), "$why Content-Type: ${r.contentType}")
                val ce = r.getHeaders("Content-Encoding")
                if (bytesGzip && gzip) {
                    assertEquals(listOf("gzip"), ce, "$why — gzip 요청엔 Content-Encoding gzip 한 겹")
                    assertTrue(isGzip(r.contentAsByteArray))
                } else {
                    assertEquals(emptyList(), ce, "$why gzip=$gzip — Content-Encoding 없음")
                }
                if (bytesGzip) assertTrue(r.getHeaders("Vary").any { it.contains("Accept-Encoding", ignoreCase = true) }, "$why — Vary Accept-Encoding: ${r.getHeaders("Vary")}")
                val json = jsonOf(r)
                assertContentEquals(expected, json, "$why gzip=$gzip — none 응답(전체 읽기)과 같은 바이트")
                assertEquals(objectMapper.readTree(expected), objectMapper.readTree(json), "$why gzip=$gzip — 풀어서 본 JSON")
            }
        }
        assertContentEquals(golden(seats).toByteArray(), fullReadJson(), "전제 — 기준 둘(손으로 적은 JSON · 전체 읽기)이 같다")
        check("첫 조회(전체 읽기)")
        check("캐시 적중")
        hold(free[0].id!!, 100)
        hold(free[1].id!!, 101)
        awaitMapEquals(fullReadJson(), "쓰기 뒤 재생성")
        check("쓰기 뒤 재생성")
        assertEquals(404, getRaw(gzip = true, scheduleId = s + 1_000_000).status, "회차 없음 404")
        assertEquals(404, getRaw(gzip = false, scheduleId = s + 1_000_000).status, "회차 없음 404")
        if (newMetrics) {
            val c = assertNotNull(meters.find(M_REBUILDS).tag("build", build).counter(), "R8 — $M_REBUILDS{build=$build}가 없다")
            assertTrue(c.count() > 0, "R8 — $M_REBUILDS{build=$build} > 0")
            val t = assertNotNull(meters.find(M_REBUILD_DURATION).tag("build", build).timer(), "R8 — $M_REBUILD_DURATION{build=$build}가 없다")
            assertTrue(t.count() > 0, "R8 — $M_REBUILD_DURATION{build=$build} 기록 > 0")
        }
    }
}
