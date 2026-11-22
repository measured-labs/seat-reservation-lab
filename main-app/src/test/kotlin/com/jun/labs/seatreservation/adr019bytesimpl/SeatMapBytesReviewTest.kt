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
