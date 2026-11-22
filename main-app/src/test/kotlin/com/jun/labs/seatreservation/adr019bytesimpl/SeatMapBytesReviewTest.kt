package com.jun.labs.seatreservation.adr019bytesimpl

import com.jun.labs.seatreservation.RedisTestcontainersConfiguration
import com.jun.labs.seatreservation.adr019impl.MAP_REDIS
import com.jun.labs.seatreservation.adr019impl.MAP_TTL
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapView
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.context.annotation.Import
import org.springframework.data.redis.core.StringRedisTemplate
import org.springframework.test.context.TestPropertySource
import org.springframework.test.web.servlet.get
import java.util.Base64
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertNotNull

/** B1 — Redis bytes 값이 gzip 머리만 맞고 본문이 손상됐으면 적중으로 쓰지 않는다: get 실패 +1 · DB로 200(gzip을 받든 안 받든) */
@Import(RedisTestcontainersConfiguration::class)
@TestPropertySource(properties = [MAP_REDIS, FORM_BYTES])
class SeatMapBytesRedisCorruptTest : SeatMapBytesBase() {
    @Autowired lateinit var redis: StringRedisTemplate

    /** 값의 마지막 칸(gzip base64)을 풀어 머리 두 바이트는 두고 가운데를 뒤집어 다시 넣는다 */
    private fun corruptStored() {
        val key = "${SeatMapView.REDIS_BYTES_KEY_PREFIX}$s"
        val raw = assertNotNull(redis.opsForValue().get(key))
        val head = raw.substringBeforeLast(' ')
        val body = Base64.getDecoder().decode(raw.substringAfterLast(' '))
        for (i in body.size / 3 until body.size * 2 / 3) body[i] = (body[i].toInt() xor 0x5a).toByte()
        redis.opsForValue().set(key, "$head ${Base64.getEncoder().encodeToString(body)}")
    }

    @Test
    fun `B1 — 손상된 값 · gzip 요청과 비압축 요청 모두 DB로 200 · get 실패 +1`() {
        mixedSeats(300)
        val expected = objectsBytes(adapter, view.readDb(s))
        for (gzipRequest in listOf(true, false)) {
            mapRaw() // 적재(또는 이미 있음)
            corruptStored()
            val get0 = redisFailures("get")
            val r = if (gzipRequest) gzipRaw() else mapRaw()
            assertEquals(200, r.status, "gzip 요청=$gzipRequest")
            val b = if (r.getHeader("Content-Encoding") == "gzip") gunzipOnce(r.contentAsByteArray) else r.contentAsByteArray
            assertContentEquals(expected, b, "손상된 본문을 내지 않는다(gzip 요청=$gzipRequest)")
            assertEquals(get0 + 1, redisFailures("get"), "get 실패로 센다(gzip 요청=$gzipRequest)")
        }
    }
}

/** B4 — ttl × bytes에서 body()와 seats()가 섞여도 예외 없이 각자 맞는 값 */
@TestPropertySource(properties = [MAP_TTL, FORM_BYTES])
class SeatMapBytesMixedCallsTest : SeatMapBytesBase() {
    @Test
    fun `B4 — body 뒤 seats · seats 뒤 body`() {
        val (a, b) = seats(2)
        val json = objectsBytes(adapter, view.readDb(s))
        view.body(s)
        assertEquals(view.readDb(s), view.seats(s), "body 뒤 seats")
        assertEquals(listOf(a, b), view.seats(s).map { it.seatId })
        clock.advance(java.time.Duration.ofSeconds(2)) // TTL 지남 — 다시 적재
        view.seats(s)
        val body = view.body(s)
        assertContentEquals(json, body.json(), "seats 뒤 body")
    }
}

/** B5 — JSON을 받지 않는 요청(Accept: text/html)은 objects처럼 406 */
@TestPropertySource(properties = [MAP_TTL, FORM_BYTES])
class SeatMapBytesNotAcceptableTest : SeatMapBytesBase() {
    @Test
    fun `B5 — Accept text_html은 406 · Accept 없음 · JSON · 별표는 200`() {
        seats(1)
        assertEquals(406, mockMvc.get("/api/schedules/$s/seats") { header("Accept", "text/html") }.andReturn().response.status)
        assertEquals(406, mockMvc.get("/api/schedules/$s/seats") { header("Accept", "text/html"); header("Accept-Encoding", "gzip") }.andReturn().response.status)
        for (accept in listOf(null, "application/json", "*/*", "text/html, application/json;q=0.9", "application/*")) {
            val r = mockMvc.get("/api/schedules/$s/seats") { if (accept != null) header("Accept", accept) }.andReturn().response
            assertEquals(200, r.status, "Accept=$accept")
        }
    }
}

/** B5 비교 기준 — objects는 지금 그대로 406 */
@TestPropertySource(properties = [MAP_TTL, FORM_OBJECTS])
class SeatMapObjectsNotAcceptableTest : SeatMapBytesBase() {
    @Test
    fun `objects — Accept text_html은 406`() {
        seats(1)
        assertEquals(406, mockMvc.get("/api/schedules/$s/seats") { header("Accept", "text/html") }.andReturn().response.status)
    }
}

/**
 * 담은 형태가 이 인스턴스 설정과 다른 Redis 값(셀을 바꿔 다시 띄울 때 TTL 안에 남은 값) — 적중으로 쓰지 않고 미스로 본다:
 * DB에서 지금 형태로 다시 담고 그 형태대로 답한다. 손상이 아니므로 get 실패로 세지 않는다.
 */
@Import(RedisTestcontainersConfiguration::class)
@TestPropertySource(properties = [MAP_REDIS, FORM_BYTES, ENCODING_IDENTITY, COMPRESSION_OFF])
class SeatMapBytesRedisFormMismatchTest : SeatMapBytesBase() {
    @Autowired lateinit var redis: StringRedisTemplate

    @Test
    fun `identity 인스턴스 — 남은 gzip 값은 미스 · gzip 요청에도 압축 없는 JSON · 값은 identity로 다시 담긴다 · 실패 지표 없음`() {
        mixedSeats(50)
        val json = objectsBytes(adapter, view.readDb(s))
        val key = "${SeatMapView.REDIS_BYTES_KEY_PREFIX}$s"
        val epoch = redis.opsForValue().get(SeatMapView.REDIS_EPOCH_KEY) ?: "0"
        val g = java.io.ByteArrayOutputStream().also { o -> java.util.zip.GZIPOutputStream(o).use { it.write(json) } }.toByteArray()
        val crc = java.util.zip.CRC32().apply { update(g) }.value.toString(16)
        redis.opsForValue().set(key, "$epoch ${clock.instant()} gzip ${g.size} $crc ${Base64.getEncoder().encodeToString(g)}")
        val get0 = redisFailures("get")
        val db = requests("redis", "db")
        val r = gzipRaw()
        assertEquals(200, r.status)
        assertEquals(null, r.getHeader("Content-Encoding"), "identity · 압축 끔 셀은 gzip 요청에도 압축 없는 JSON")
        assertContentEquals(json, r.contentAsByteArray)
        assertEquals(db + 1, requests("redis", "db"), "형태가 다른 값은 미스")
        assertEquals(get0, redisFailures("get"), "손상이 아니다 — get 실패로 세지 않는다")
        assertEquals("identity", assertNotNull(redis.opsForValue().get(key)).split(' ')[2], "지금 형태로 다시 담는다")
        val hit = requests("redis", "cache")
        assertContentEquals(json, gzipRaw().contentAsByteArray)
        assertEquals(hit + 1, requests("redis", "cache"), "다시 담은 값은 적중")
    }
}

/**
 * Accept 협상이 objects와 같다 — 같은 Accept 목록에 대해 상태 코드 · Content-Type · 본문(gzip이면 푼 것)이 objects와 같은 표를 지킨다.
 * 표는 objects(SeatMapObjectsAcceptTableTest)가 지키는 것을 그대로 적었다(Content-Type은 응답 머리 문자열 그대로 비교).
 */
abstract class SeatMapAcceptTableCases : SeatMapBytesBase() {
    /** 표를 다 돈 뒤 — 하위 클래스가 담은 것을 확인한다(bytes는 자기 형태 하나만) */
    open fun afterTable() {}

    /** Accept → (상태, Content-Type) */
    private val table = listOf(
        null to (200 to "application/json"),
        "*/*" to (200 to "application/json"),
        "application/json" to (200 to "application/json"),
        "text/html" to (406 to null),
        "text/html, application/json;q=0.9" to (200 to "application/json"),
        "application/vnd.test+json" to (200 to "application/vnd.test+json"),
        "application/problem+json" to (200 to "application/problem+json"),
        "application/vnd.test+json, application/json;q=0.5" to (200 to "application/vnd.test+json"),
        "application/json;q=0.5, application/vnd.test+json" to (200 to "application/vnd.test+json"),
        "application/*" to (200 to "application/json"),
    )

    @Test
    fun `Accept 표 — 상태 · Content-Type · 본문(gzip 요청 · 아닌 요청)`() {
        mixedSeats(20)
        val json = objectsBytes(adapter, view.readDb(s))
        for ((accept, expected) in table) for (gzipRequest in listOf(false, true)) {
            val r = mockMvc.get("/api/schedules/$s/seats") {
                if (accept != null) header("Accept", accept)
                if (gzipRequest) header("Accept-Encoding", "gzip")
            }.andReturn().response
            val why = "Accept=$accept gzip=$gzipRequest"
            assertEquals(expected.first, r.status, why)
            if (expected.first != 200) continue
            assertEquals(expected.second, r.contentType, why)
            val b = if (r.getHeader("Content-Encoding") == "gzip") gunzipOnce(r.contentAsByteArray) else r.contentAsByteArray
            assertContentEquals(json, b, why)
        }
        afterTable()
    }
}

@TestPropertySource(properties = [MAP_TTL, FORM_OBJECTS])
class SeatMapObjectsAcceptTableTest : SeatMapAcceptTableCases()

@TestPropertySource(properties = [MAP_TTL, FORM_BYTES])
class SeatMapBytesAcceptTableTest : SeatMapAcceptTableCases()

/** redis × 두 형태 — 어떤 Accept로 물어도 Redis에는 `seatmap-bytes:` 키 하나만(좌석 목록 키 `seatmap:`은 생기지 않는다) */
abstract class SeatMapBytesRedisAcceptTableCases : SeatMapAcceptTableCases() {
    @Autowired lateinit var redis: StringRedisTemplate

    override fun afterTable() {
        assertEquals(true, redis.hasKey("${SeatMapView.REDIS_BYTES_KEY_PREFIX}$s"), "bytes 키는 있다")
        assertEquals(false, redis.hasKey("${SeatMapView.REDIS_KEY_PREFIX}$s"), "좌석 목록 키는 없다(형태 하나만 담는다)")
    }
}

@Import(RedisTestcontainersConfiguration::class)
@TestPropertySource(properties = [MAP_REDIS, FORM_BYTES, ENCODING_IDENTITY])
class SeatMapBytesRedisIdentityAcceptTableTest : SeatMapBytesRedisAcceptTableCases()

@Import(RedisTestcontainersConfiguration::class)
@TestPropertySource(properties = [MAP_REDIS, FORM_BYTES])
class SeatMapBytesRedisGzipAcceptTableTest : SeatMapBytesRedisAcceptTableCases()
