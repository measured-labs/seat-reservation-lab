package com.jun.labs.seatreservation.adr019bytesimpl

import com.fasterxml.jackson.databind.ObjectMapper
import com.jun.labs.seatreservation.TestcontainersConfiguration
import com.jun.labs.seatreservation.adr019impl.MAP_EVENT
import com.jun.labs.seatreservation.adr019impl.MAP_TTL
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapView
import com.jun.labs.seatreservation.support.IntegrationTest
import com.jun.labs.seatreservation.support.PIN_A_OFF
import com.jun.labs.seatreservation.support.PIN_C_OFF
import com.jun.labs.seatreservation.support.PIN_CLEANUP_OFF
import com.jun.labs.seatreservation.support.PIN_FLYWAY_BASE
import com.jun.labs.seatreservation.support.PIN_INC_OFF
import com.jun.labs.seatreservation.support.PIN_METHOD_NONE
import com.jun.labs.seatreservation.support.PIN_SAFETY_OFF
import com.jun.labs.seatreservation.support.PIN_SHAPE_ONE_SHOT
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.boot.test.context.SpringBootTest
import org.springframework.boot.test.context.SpringBootTest.WebEnvironment.RANDOM_PORT
import org.springframework.boot.test.web.server.LocalServerPort
import org.springframework.context.annotation.Import
import org.springframework.test.annotation.DirtiesContext
import org.springframework.test.context.TestPropertySource
import org.springframework.web.servlet.mvc.method.annotation.RequestMappingHandlerAdapter
import java.net.URI
import java.net.http.HttpClient
import java.net.http.HttpRequest
import java.net.http.HttpResponse
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 실제 서버(Tomcat — 응답 압축 설정이 실제로 걸린다)에서 본 좌석 맵 GET. java.net.http는 gzip을 풀지 않으므로 받은 바이트 그대로 본다.
 * 하위 클래스마다 형태 · 모드 · 압축 설정이 다르고, 단언은 같다: 본문(gzip이면 한 번 푼 것)이 손으로 적은 기준 JSON · objects 변환기 출력과 바이트 단위로 같다 ·
 * Content-Encoding은 요청을 따르고 한 겹이다 · 404 · 빈 배열.
 */
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        "seat.hold.expiry-scheduler-enabled=false", "seat.compensation.scheduler-enabled=false", PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF,
        PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT, PIN_FLYWAY_BASE,
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class)
// 이 패키지의 설정 조합(형태 · 인코딩 · 압축 · 모드)마다 컨텍스트가 하나씩 생긴다 — 끝나면 닫아 전체 실행의 컨텍스트 캐시(최대 32 · 힙 2g)를 차지하지 않게 한다
@DirtiesContext(classMode = DirtiesContext.ClassMode.AFTER_CLASS)
abstract class SeatMapBytesHttpCases(
    /** 이 설정에서 gzip을 받는 요청에 gzip으로 답하는 최소 본문 크기(없으면 압축하지 않는다) */
    private val gzipFrom: Int?,
) : IntegrationTest() {
    @LocalServerPort var port: Int = 0
    @Autowired lateinit var adapter: RequestMappingHandlerAdapter
    @Autowired lateinit var view: SeatMapView

    private val http: HttpClient = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).build()
    private val mapper = ObjectMapper()
    private val s: Long get() = schedule.id!!

    private fun get(scheduleId: Long, acceptEncoding: String?): HttpResponse<ByteArray> = http.send(
        HttpRequest.newBuilder(URI.create("http://localhost:$port/api/schedules/$scheduleId/seats"))
            .apply { if (acceptEncoding != null) header("Accept-Encoding", acceptEncoding) }.GET().build(),
        HttpResponse.BodyHandlers.ofByteArray(),
    )

    /** 상태 200 · Content-Type JSON · Content-Encoding은 없거나 gzip 한 겹 — 푼 본문을 돌려준다 */
    private fun body(r: HttpResponse<ByteArray>, gzipExpected: Boolean): ByteArray {
        assertEquals(200, r.statusCode())
        assertTrue(r.headers().firstValue("Content-Type").orElse("").startsWith("application/json"), "Content-Type: ${r.headers().map()}")
        val encodings = r.headers().allValues("Content-Encoding")
        return if (gzipExpected) {
            assertEquals(listOf("gzip"), encodings, "Content-Encoding gzip 한 겹")
            assertTrue(isGzip(r.body()))
            gunzipOnce(r.body())
        } else {
            assertEquals(emptyList(), encodings, "압축 없음")
            assertTrue(!isGzip(r.body()))
            r.body()
        }
    }

    private fun gzipFor(size: Int) = gzipFrom != null && size >= gzipFrom

    @Test
    fun `작은 맵 — 손으로 적은 기준 JSON과 바이트 단위로 같다(gzip 있음 · 없음 · 캐시 적중)`() {
        val seats = mixedSeats(14)
        val expected = golden(seats).toByteArray()
        repeat(2) { // 첫 번째 = DB · 두 번째 = 캐시
            assertContentEquals(expected, body(get(s, null), false))
            assertContentEquals(expected, body(get(s, "gzip, deflate"), gzipFor(expected.size)))
        }
    }

    @Test
    fun `1500석 맵 — objects 변환기 출력과 바이트 단위로 같다 · 이중 압축 없음`() {
        val seats = mixedSeats(1500)
        val expected = objectsBytes(adapter, view.readDb(s))
        assertContentEquals(golden(seats).toByteArray(), expected, "기준 둘이 서로 같다")
        repeat(2) {
            assertContentEquals(expected, body(get(s, null), false))
            assertContentEquals(expected, body(get(s, "gzip"), gzipFor(expected.size)))
            assertContentEquals(expected, body(get(s, "deflate, GZIP;q=0.5"), gzipFor(expected.size)))
        }
    }

    @Test
    fun `회차 없음 404 SEAT_NOT_FOUND · 0석 회차 빈 배열`() {
        for (ae in listOf(null, "gzip")) {
            val r = get(987_654_321, ae)
            assertEquals(404, r.statusCode())
            val b = if (r.headers().firstValue("Content-Encoding").isPresent) gunzipOnce(r.body()) else r.body()
            assertEquals("SEAT_NOT_FOUND", mapper.readTree(b).get("code").asText())
        }
        assertContentEquals("[]".toByteArray(), body(get(s, null), false))
        assertContentEquals("[]".toByteArray(), body(get(s, "gzip"), gzipFor(2)))
    }
}

/** bytes · ttl · 응답 압축 켬 — gzip을 받는 요청에는 크기와 무관하게 캐시의 gzip 바이트(한 겹) */
@TestPropertySource(properties = [MAP_TTL, FORM_BYTES, COMPRESSION_ON])
class SeatMapBytesTtlCompressionOnTest : SeatMapBytesHttpCases(gzipFrom = 0)

/** bytes · event · 응답 압축 끔 — 서버 압축이 꺼져 있어도 gzip을 받는 요청에는 캐시의 gzip 바이트 */
@TestPropertySource(properties = [MAP_EVENT, FORM_BYTES, COMPRESSION_OFF])
class SeatMapBytesEventCompressionOffTest : SeatMapBytesHttpCases(gzipFrom = 0)

/**
 * 비교 기준 — objects · ttl · 응답 압축 켬 — 같은 기준 JSON을 낸다. objects 응답은 Content-Length 없이 흘려 쓰므로 Tomcat의 최소 크기(2KB) 판정이 걸리지 않아
 * gzip을 받는 요청에는 크기와 무관하게 gzip이다(bytes와 같다)
 */
@TestPropertySource(properties = [MAP_TTL, FORM_OBJECTS, COMPRESSION_ON])
class SeatMapObjectsTtlCompressionOnTest : SeatMapBytesHttpCases(gzipFrom = 0)

/** 비교 기준 — objects(기본 키 없음) · ttl · 응답 압축 끔 — 압축하지 않는다 */
@TestPropertySource(properties = [MAP_TTL, COMPRESSION_OFF])
class SeatMapObjectsTtlCompressionOffTest : SeatMapBytesHttpCases(gzipFrom = null)

/** bytes · redis · 응답 압축 켬 — Redis 적중(gzip만 담음)도 같은 바이트 · gzip을 받지 않으면 푼 JSON */
@Import(com.jun.labs.seatreservation.RedisTestcontainersConfiguration::class)
@TestPropertySource(properties = [com.jun.labs.seatreservation.adr019impl.MAP_REDIS, FORM_BYTES, COMPRESSION_ON])
class SeatMapBytesRedisCompressionOnTest : SeatMapBytesHttpCases(gzipFrom = 0)

/**
 * bytes · identity · 응답 압축 켬 — JSON을 담고, gzip을 받는 요청은 Tomcat이 압축한다(한 겹). bytes 응답은 Content-Length가 있어
 * Tomcat의 최소 크기(2KB) 판정이 걸린다 — 그보다 작은 본문은 압축하지 않는다(응답 압축 설정을 따름)
 */
@TestPropertySource(properties = [MAP_TTL, FORM_BYTES, ENCODING_IDENTITY, COMPRESSION_ON])
class SeatMapBytesIdentityCompressionOnTest : SeatMapBytesHttpCases(gzipFrom = 2048)

/** bytes · identity · 응답 압축 끔 — gzip을 받는 요청에도 JSON 그대로 */
@TestPropertySource(properties = [MAP_EVENT, FORM_BYTES, ENCODING_IDENTITY, COMPRESSION_OFF])
class SeatMapBytesIdentityCompressionOffTest : SeatMapBytesHttpCases(gzipFrom = null)

/** bytes · gzip(명시) · 응답 압축 끔 · redis — gzip 바이트를 담고 받는 요청엔 그대로 */
@Import(com.jun.labs.seatreservation.RedisTestcontainersConfiguration::class)
@TestPropertySource(properties = [com.jun.labs.seatreservation.adr019impl.MAP_REDIS, FORM_BYTES, ENCODING_GZIP, COMPRESSION_OFF])
class SeatMapBytesRedisGzipCompressionOffTest : SeatMapBytesHttpCases(gzipFrom = 0)
