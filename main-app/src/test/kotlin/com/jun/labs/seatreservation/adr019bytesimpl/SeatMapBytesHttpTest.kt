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

    private fun get(scheduleId: Long, acceptEncoding: String?): HttpResponse<ByteArray> = get(scheduleId, listOfNotNull(acceptEncoding))

    /** [lines] = Accept-Encoding 머리 줄들(줄마다 따로 보낸다 · 빈 목록 = 머리 없음) */
    private fun get(scheduleId: Long, lines: List<String>): HttpResponse<ByteArray> = http.send(
        HttpRequest.newBuilder(URI.create("http://localhost:$port/api/schedules/$scheduleId/seats"))
            .apply { for (l in lines) header("Accept-Encoding", l) }.GET().build(),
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

    /**
     * Accept-Encoding 표(1500석 — Tomcat 압축 대상 크기) — Content-Encoding 유무가 표(objects · 응답 압축 켬에서 Tomcat이 정하는 것)와 같고 푼 본문이 objects와 같다.
     * 이 셀이 gzip으로 답하는 것은 표가 gzip이고 이 셀이 gzip을 내는 셀일 때다([gzipFor]). DB 한 번 · 캐시 적중 한 번씩.
     */
    @Test
    fun `Accept-Encoding 표 — Content-Encoding이 objects 압축 켬과 같다`() {
        mixedSeats(1500)
        val expected = objectsBytes(adapter, view.readDb(s))
        for ((lines, gzip) in ACCEPT_ENCODING_TABLE) repeat(2) {
            val r = get(s, lines)
            val encodings = r.headers().allValues("Content-Encoding")
            val want = gzip && gzipFor(expected.size)
            assertEquals(if (want) listOf("gzip") else emptyList(), encodings, "Accept-Encoding=$lines")
            assertContentEquals(expected, if (want) gunzipOnce(r.body()) else r.body(), "Accept-Encoding=$lines")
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

/**
 * Accept-Encoding 머리 줄들 → objects · 응답 압축 켬(압축 대상 크기)에서 Tomcat 10.1이 gzip으로 답하나.
 * Tomcat 규칙(CompressionConfig.useCompression · AcceptEncoding.parse · HttpParser.readWeight): 줄마다 토큰 목록 · q가 0보다 큰 `gzip`(대소문자 무시)이 하나라도 있으면 gzip.
 * q는 소문자 `q=`만 읽고 소수 셋째 자리까지 · 1보다 크거나 형식이 틀리면(대문자 Q · q 뒤 다른 매개변수 · q 아닌 매개변수) 0으로 보고 버린다. `*` · `x-gzip` · `identity`는 gzip이 아니다.
 * 이 표를 objects 셀(SeatMapObjectsTtlCompressionOnTest)이 실제 Tomcat으로 지킨다.
 */
val ACCEPT_ENCODING_TABLE: List<Pair<List<String>, Boolean>> = listOf(
    emptyList<String>() to false,
    listOf("") to false,
    listOf("gzip") to true,
    listOf("GZip") to true,
    listOf("gzip;q=0") to false,
    listOf("gzip;q=0.0") to false,
    listOf("gzip;q=0.000") to false,
    listOf("gzip;q=0.0001") to false,
    listOf("gzip;q=0.001") to true,
    listOf("gzip;q=1") to true,
    listOf("gzip;q=1.0") to true,
    listOf("gzip;q=1.5") to false,
    listOf("gzip ; q = 0.5") to true,
    listOf("GZIP;Q=0") to false,
    listOf("gzip;Q=1") to false,
    listOf("gzip;level=1") to false,
    listOf("gzip;q=0.5;level=1") to false,
    listOf("*") to false,
    listOf("*;q=0") to false,
    listOf("deflate, gzip;q=0") to false,
    listOf("deflate, gzip;q=0.5") to true,
    listOf("identity") to false,
    listOf("gzip, *;q=0") to true,
    listOf("gzip;q=0, gzip") to true,
    listOf("gzip, gzip;q=0") to true,
    listOf("x-gzip") to false,
    listOf("gzipx") to false,
    listOf("@@, gzip") to true,
    listOf("deflate", "gzip") to true,
    listOf("gzip;q=0", "deflate") to false,
    listOf("gzip;q=0", "gzip") to true,
)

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

/** 비교 기준 — objects(키를 주지 않음 — 'test' 프로필 값 objects · 운영 기본은 bytes) · ttl · 응답 압축 끔 — 압축하지 않는다 */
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
