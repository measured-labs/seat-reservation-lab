package com.jun.labs.seatreservation.adr019default

import com.fasterxml.jackson.databind.ObjectMapper
import com.jun.labs.seatreservation.adr019.M19_REQUESTS
import com.jun.labs.seatreservation.adr019.SEAT_MAP_MODE_KEY
import com.jun.labs.seatreservation.adr019.availability
import com.jun.labs.seatreservation.adr019.parseSeatMap
import com.jun.labs.seatreservation.adr019bytes.ACCEPT_GZIP
import com.jun.labs.seatreservation.adr019bytes.RawHttp
import com.jun.labs.seatreservation.adr019bytes.assertSameBytes
import com.jun.labs.seatreservation.adr019bytes.gunzip
import com.jun.labs.seatreservation.adr019bytes.isGzipMagic
import com.jun.labs.seatreservation.adr019bytes.rawGet
import com.jun.labs.seatreservation.adr019bytes.rawPost
import com.jun.labs.seatreservation.incremental.BootTestBase
import com.jun.labs.seatreservation.incremental.OLD_DEFAULTS
import com.jun.labs.seatreservation.service.SeatMapMode
import com.jun.labs.seatreservation.service.SeatMapProperties
import io.micrometer.core.instrument.MeterRegistry
import org.junit.jupiter.api.Test
import org.springframework.boot.web.context.WebServerApplicationContext
import org.springframework.context.ConfigurableApplicationContext
import org.springframework.http.MediaType
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

/*
 * ADR-019 좌석 맵 기본값 교체 — 키 없는 기본 구성(sweep)의 HTTP 계약(blind — 명세만 보고 씀 · 구현 diff 미열람 · 기준 01924e40e).
 * 명세: docs/plans/2026-12-03/adr-019-default-switch/requirement-spec.md(§2 E2 · §5 3 · 6) · 계약 test-contract.md §2 · §3 · §5 · test-contract-bytes.md §1 · §2.
 *
 * 'test' 프로필(config/application.properties가 모든 테스트 기동에 include → application-test.yml)에는 명세 E5로 `seat.seat-map.mode: none`이 들어간다.
 * 새 기본값을 보려면 그 값을 넘어서야 한다 — Adr018DefaultBootTest 5번처럼 spring.config.location을 main의 application.yml 하나로 바꿔 test 프로필을 빼고,
 * 옛 동작 고정 키(OLD_DEFAULTS)도 모두 빼 업무 앱 기본값 그대로 띄운다(PG 주소만 준다 — 기본 보상 refund는 PG 주소가 있어야 뜬다 · 기동은 PG를 부르지 않는다).
 * 이 앱에는 `seat.seat-map.*` · `server.compression.*` 키를 주지 않는다.
 * 'none 응답'의 기준은 같은 DB를 보는 두 번째 앱(같은 구성 + `seat.seat-map.mode=none` 명시)의 Accept-Encoding 없는 응답 바이트다(캐시가 없어 늘 지금 DB 상태).
 * HTTP는 java.net.http(Accept-Encoding을 스스로 붙이지 않고 본문을 풀지 않는다 — 받은 바이트 그대로 · adr019bytes의 rawGet).
 * 좌석 맵은 작게 만든다(5석 · 2KB 미만) — 서버 응답 압축(Tomcat 최소 2KB)으로는 gzip이 나올 수 없는 크기라, gzip 응답은 좌석 맵 바이트 캐시에서만 나온다.
 */
class Adr019DefaultHttpTest : BootTestBase() {

    private val prodConfig = "spring.config.location" to "classpath:/application.yml"
    private val pg = "seat.payment.pg.base-url" to "http://127.0.0.1:1"
    private val sched = "seat.compensation.scheduler-enabled" to "false"

    /** 업무 앱 기본값 그대로(옛 동작 고정 키를 모두 빼 application.yml 값으로) — PG 주소만 준다 */
    private val defaults: Map<String, String?> = OLD_DEFAULTS.mapValues { null } + mapOf(prodConfig, pg, sched)

    private val om = ObjectMapper()

    private val ConfigurableApplicationContext.port: Int get() = (this as WebServerApplicationContext).webServer.port

    private fun ConfigurableApplicationContext.requests(source: String): Double =
        getBean(MeterRegistry::class.java).find(M19_REQUESTS).tag("source", source).counters().sumOf { it.count() }

    private fun ConfigurableApplicationContext.requestModes(): Set<String> =
        getBean(MeterRegistry::class.java).find(M19_REQUESTS).counters().map { it.id.getTag("mode") ?: "<없음>" }.toSet()

    private fun assertJson(r: RawHttp, why: String) {
        val ct = assertNotNull(r.contentType, "$why — Content-Type이 있다: $r")
        assertTrue(MediaType.APPLICATION_JSON.equalsTypeAndSubtype(MediaType.parseMediaType(ct)), "$why — Content-Type application/json: $r")
    }

    /** gzip 요청 → 200 · Content-Encoding gzip · 한 번 풀면 [expected](none 응답)와 바이트 같음(두 번 압축 없음) */
    private fun assertGzipMap(r: RawHttp, expected: ByteArray, why: String) {
        assertEquals(200, r.status, "$why — 200: $r")
        assertJson(r, why)
        assertTrue(r.isGzipEncoded, "$why — 키 없는 기본 구성(event · bytes · gzip)의 gzip 요청은 Content-Encoding: gzip(E2): $r")
        assertTrue(isGzipMagic(r.body), "$why — 본문이 gzip 스트림이다: $r")
        val once = gunzip(r.body)
        assertFalse(isGzipMagic(once), "$why — 한 번 풀면 JSON이다(두 번 압축 없음)")
        assertSameBytes(expected, once, "$why(gzip을 한 번 푼 본문 = none 응답)")
    }

    /** gzip 아닌 요청 → 200 · 압축 없음 · [expected](none 응답)와 바이트 같음 */
    private fun assertPlainMap(r: RawHttp, expected: ByteArray, why: String) {
        assertEquals(200, r.status, "$why — 200: $r")
        assertJson(r, why)
        val ce = r.contentEncoding
        assertTrue(ce == null || ce.trim().equals("identity", ignoreCase = true), "$why — gzip을 받지 않는 요청은 압축 없는 JSON(E2): $r")
        assertFalse(isGzipMagic(r.body), "$why — 압축 없는 JSON이다: $r")
        assertSameBytes(expected, r.body, "$why(압축 없는 본문 = none 응답)")
    }

    @Test
    fun `5-3 키 없음 + sweep(기본) — 뜬다 · gzip 요청은 gzip · 아닌 요청은 압축 없는 같은 JSON · 캐시에서 나옴 · 앱을 거친 선점이 다음 GET에 바로 보인다`() {
        val url = freshDbUrl()
        boot(url, defaults).use { app ->
            assertFalse("test" in app.environment.activeProfiles, "test 프로필이 빠져야 운영 기본값을 본다: ${app.environment.activeProfiles.toList()}")
            assertEquals("sweep", app.environment.getProperty("seat.hold.expiry-mode"), "전제: 만료 방식 기본 sweep")

            val jdbc = jdbcFor(url)
            val scheduleId = jdbc.seedSchedule()
            val seats = List(5) { jdbc.seat(scheduleId) }
            val path = "/api/schedules/$scheduleId/seats"

            boot(url, defaults + (SEAT_MAP_MODE_KEY to "none")).use { noneApp ->
                assertEquals(SeatMapMode.NONE, noneApp.getBean(SeatMapProperties::class.java).mode, "전제: 기준 앱은 none")
                fun noneBody(why: String): ByteArray {
                    val r = rawGet(noneApp.port, path)
                    assertEquals(200, r.status, "$why — none 기준 GET 200: $r")
                    assertFalse(r.isGzipEncoded, "$why — none 기준은 압축 없이 받는다: $r")
                    parseSeatMap(om, String(r.body, Charsets.UTF_8), why)
                    return r.body
                }

                val before = noneBody("선점 전 기준")
                assertTrue(before.size < 2048, "전제: 맵이 2KB 미만 — 서버 응답 압축으로는 gzip이 나올 수 없는 크기(${before.size}B)")

                // 첫 GET(gzip 아님 — 캐시를 채움) → gzip · 아님 GET은 캐시에서(source=cache — test-contract §3 · bytes §3)
                assertPlainMap(rawGet(app.port, path), before, "1 plain(채움)")
                val cache0 = app.requests("cache")
                assertGzipMap(rawGet(app.port, path, ACCEPT_GZIP), before, "2 gzip")
                assertPlainMap(rawGet(app.port, path), before, "3 plain")
                assertEquals(cache0 + 2, app.requests("cache"), "맵을 한 번 읽은 뒤의 gzip · plain GET은 캐시에서 답한다($M19_REQUESTS{source=cache} +2)")
                assertEquals(setOf("event"), app.requestModes().map { it.lowercase() }.toSet(), "$M19_REQUESTS mode 태그 = event(키 없는 기본)")

                // 앱을 거친 선점(커밋 뒤 무효화 — test-contract §5) → 다음 GET에 바로 보인다
                val target = seats[2]
                val hold = rawPost(app.port, "/api/schedules/$scheduleId/seats/$target/hold", 1L)
                assertEquals(201, hold.status, "준비 — 앱을 거친 선점 201: $hold")
                val after = noneBody("선점 뒤 기준")
                assertEquals(false, parseSeatMap(om, String(after, Charsets.UTF_8)).availability()[target], "전제: none 기준에서 선점 좌석은 available=false")

                val g = rawGet(app.port, path, ACCEPT_GZIP)
                assertGzipMap(g, after, "4 선점 뒤 gzip(무효화)")
                assertPlainMap(rawGet(app.port, path), after, "5 선점 뒤 plain")
            }
        }
    }

    @Test
    fun `5-6 좌석 맵이 아닌 2KB 넘는 JSON 응답 — gzip 요청에도 압축되지 않는다(서버 응답 압축 꺼짐)`() {
        // 좌석 맵 밖의 2KB 넘는 JSON = 오류 응답(Spring Boot /error JSON — path를 그대로 담는다). 기본 프로필의 업무 API 응답은 모두 2KB보다 작다
        // (선점 · 묶음 · 결제 시작 · 확정 — 묶음은 seat.hold.max-per-user 2석 상한) · loadtest 프로필 /internal은 기본 기동에 없다.
        boot(freshDbUrl(), defaults).use { app ->
            val r = longJsonError(app)
            val ce = r.contentEncoding
            assertTrue(ce == null || ce.trim().equals("identity", ignoreCase = true), "서버 응답 압축은 기본으로 켜지지 않는다 — 다른 API 응답 형태 불변(E2 · Q/A 1): $r")
            assertFalse(isGzipMagic(r.body), "압축 없는 JSON이다: $r")
        }
    }

    @Test
    fun `5-6 대조 — 서버 응답 압축을 켜면 같은 요청이 gzip이 된다(위 시험이 압축을 볼 수 있음을 보인다)`() {
        boot(freshDbUrl(), defaults + ("server.compression.enabled" to "true")).use { app ->
            val r = longJsonError(app)
            assertTrue(r.isGzipEncoded, "압축 켬이면 2KB 넘는 JSON은 Content-Encoding: gzip: $r")
        }
    }

    /** 좌석 맵이 아닌 2KB 넘는 JSON 응답 — 없는 경로(3000자)의 404 오류 JSON(gzip 요청) */
    private fun longJsonError(app: ConfigurableApplicationContext): RawHttp {
        val r = rawGet(app.port, "/api/no-such-resource/" + "x".repeat(3000), ACCEPT_GZIP, MediaType.APPLICATION_JSON_VALUE)
        assertEquals(404, r.status, "전제: 없는 경로 404: $r")
        assertJson(r, "전제: 오류 응답도 JSON")
        val body = runCatching { r.decodedOnce() }.getOrDefault(r.body)
        assertTrue(body.size > 2048, "전제: 2KB 넘는 JSON(${body.size}B)")
        assertTrue(om.readTree(body).isObject, "전제: JSON 객체")
        return r
    }
}
