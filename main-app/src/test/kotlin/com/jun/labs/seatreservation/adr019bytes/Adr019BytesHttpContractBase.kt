package com.jun.labs.seatreservation.adr019bytes

import com.jun.labs.seatreservation.adr019.M19_AGE
import com.jun.labs.seatreservation.adr019.M19_REQUESTS
import com.jun.labs.seatreservation.domain.SeatStatus
import org.junit.jupiter.api.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/*
 * test-contract-bytes §2 HTTP · §3 지표 · 406 — bytes 형태(ttl · redis · event)가 같은 테스트를 돈다.
 * 하위 클래스가 모드 · 담는 형태(bytes-encoding gzip 기본 · identity) · 압축(켬 · 끔)을 준다 — 기대 Content-Encoding은 Adr019BytesBase.expectGzip.
 * 모든 GET은 실제 포트로, 받은 바이트 그대로 본다. 기준 = 같은 DB의 objects 응답(ObjectsOracle).
 * 데이터는 첫 GET 전에 다 만든다 — 캐시 낡음과 무관하게 '같은 상태'를 비교한다.
 */
abstract class Adr019BytesHttpContractBase : Adr019BytesBase() {

    /** `seat.seat-map.mode` 값 */
    abstract val modeValue: String

    /** 섞인 상태의 큰 맵(응답 압축 최소 크기 2KB를 넘게) — 빈자리 · 선점(API) · 저장 HELD · RESERVED */
    private fun mixedMap(n: Int = 60) {
        repeat(n) { i ->
            when (i % 5) {
                1 -> seat(SeatStatus.HELD)
                3 -> seat(SeatStatus.RESERVED)
                4 -> holdOk(seat(), 1_000L + i)
                else -> seat()
            }
        }
    }

    @Test
    fun `§2 — 섞인 큰 맵 plain(db) → gzip(cache) → plain(cache) → gzip(cache) 모두 objects 응답과 바이트 같음 · Content-Encoding은 요청을 따른다`() {
        mixedMap()
        val o = objectsBody(why = "기준")
        assertTrue(o.size > 2048, "자기 점검 — 맵이 2KB를 넘는다(${o.size}B)")
        val db0 = requests("db")
        val c0 = requests("cache")

        assertGet(false, "1 plain", expected = o)
        assertEquals(db0 + 1, requests("db"), "첫 GET은 DB(source=db)")
        val g1 = assertGet(true, "2 gzip", expected = o)
        assertGet(false, "3 plain", expected = o)
        val g2 = assertGet(true, "4 gzip", expected = o)
        assertEquals(c0 + 3, requests("cache"), "읽은 뒤 GET 셋은 캐시(source=cache)")
        assertEquals(db0 + 1, requests("db"))
        if (storedEncoding == "gzip") {
            assertTrue(g1.body.contentEquals(g2.body), "gzip을 담으면 담은 gzip 바이트를 그대로 낸다(Q/A 13 · 15 — 적중마다 같은 gzip 바이트)")
        }
    }

    @Test
    fun `§3 B5 — Accept가 JSON을 받지 않으면(text_html) objects와 같게 406 · 캐시 미스 · 적중 · gzip 요청 · plain 모두 · JSON을 받는 Accept는 200`() {
        mixedMap(25)
        assertEquals(406, objectsRaw(accept = "text/html").status, "자기 점검 — objects 기준 앱도 Accept: text/html에 406")
        val db0 = requests("db")
        assertEquals(406, getMapAccept("text/html", ACCEPT_GZIP).status, "캐시 미스 · gzip 요청 · Accept: text/html → 406(§3 · 리뷰 B5)")
        assertEquals(406, getMapAccept("text/html").status, "캐시 미스 · plain · Accept: text/html → 406")
        val o = primeBoth(why = "406 뒤 적재")
        assertTrue(requests("db") >= db0 + 1, "자기 점검 — 적재에서 DB를 읽었다")
        for (ae in listOf(ACCEPT_GZIP, null)) {
            val r = getMapAccept("text/html", ae)
            assertEquals(406, r.status, "캐시 적중 뒤 · Accept-Encoding=$ae · Accept: text/html → 406(objects와 같음): $r")
        }
        for (accept in listOf("application/json", "*/*", "application/json, text/html;q=0.5")) {
            assertBytesResponse(getMapAccept(accept, ACCEPT_GZIP), true, o, "Accept: $accept · gzip")
            assertBytesResponse(getMapAccept(accept), false, o, "Accept: $accept · plain")
        }
    }

    @Test
    fun `§2 — 첫 GET이 gzip이어도(db) 다음 plain(cache)이 objects와 바이트 같음`() {
        mixedMap(25)
        val o = objectsBody()
        val db0 = requests("db")
        val c0 = requests("cache")
        assertGet(true, "1 gzip", expected = o)
        assertGet(false, "2 plain", expected = o)
        assertGet(true, "3 gzip", expected = o)
        assertEquals(db0 + 1, requests("db"), "DB는 처음 한 번")
        assertEquals(c0 + 2, requests("cache"), "담은 형태 하나에서 다른 요청 형태도 캐시로 답한다(§1 — 그때 변환)")
    }

    @Test
    fun `§2 — Accept-Encoding에 gzip이 있으면 gzip(목록 · 순서 무관) · 없으면 압축 없음(deflate · identity)`() {
        mixedMap(25)
        val o = objectsBody()
        assertGet(false, "적재", expected = o)
        for (ae in listOf("gzip, deflate", "deflate, gzip", "gzip, deflate, br")) {
            assertBytesResponse(getMap(s, ae), true, o, "Accept-Encoding: $ae")
        }
        for (ae in listOf("deflate", "identity")) {
            assertBytesResponse(getMap(s, ae), false, o, "Accept-Encoding: $ae")
        }
    }

    @Test
    fun `§2 — 작은 맵(1석)도 같은 규칙(gzip · plain 둘 다 objects와 바이트 같음)`() {
        seat()
        val o = objectsBody()
        assertTrue(o.size < 2048, "자기 점검 — 작은 맵(${o.size}B)")
        assertGet(true, "1석 gzip(db)", expected = o)
        assertGet(false, "1석 plain(cache)", expected = o)
        assertGet(true, "1석 gzip(cache)", expected = o)
    }

    @Test
    fun `§2 — 회차 없음 404 SEAT_NOT_FOUND(plain · gzip · 되풀이)`() {
        assertNotFound(objectsRaw(noSuchSchedule), "자기 점검 — objects 기준도 404")
        repeat(2) { i ->
            assertNotFound(getMap(noSuchSchedule, gzip = false), "plain ${i + 1}")
            assertNotFound(getMap(noSuchSchedule, gzip = true), "gzip ${i + 1}")
        }
    }

    @Test
    fun `§2 — 0석 회차는 빈 배열(plain · gzip · 되풀이 — objects와 바이트 같음)`() {
        val o = objectsBody(why = "0석 기준")
        assertTrue(objectMapper.readTree(o).let { it.isArray && it.isEmpty }, "자기 점검 — 0석 회차 objects = []")
        repeat(2) { i ->
            assertGet(false, "0석 plain ${i + 1}", expected = o)
            assertGet(true, "0석 gzip ${i + 1}", expected = o)
        }
    }

    @Test
    fun `§3 지표 — GET 한 번에 requests 합 +1(형태 무관) · mode 태그 = 이 모드 · age 응답마다 1`() {
        mixedMap(10)
        val before = requests("db") + requests("cache")
        val age0 = ageStat().count
        assertGet(true, "1")
        assertGet(false, "2")
        assertGet(true, "3")
        assertEquals(before + 3, requests("db") + requests("cache"), "$M19_REQUESTS — GET 한 번에 1(gzip · plain 같음)")
        assertEquals(setOf(modeValue), requestModeTags().map { it.lowercase() }.toSet(), "$M19_REQUESTS mode 태그 = 지금 모드")
        assertEquals(age0 + 3, ageStat().count, "$M19_AGE — 응답한 맵마다 1")
        assertEquals(setOf(modeValue), ageModeTags().map { it.lowercase() }.toSet())
    }
}
