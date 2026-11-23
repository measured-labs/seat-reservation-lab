package com.jun.labs.seatreservation.adr019bytesimpl

import com.jun.labs.seatreservation.RedisTestcontainersConfiguration
import com.jun.labs.seatreservation.adr019impl.MAP_EVENT
import com.jun.labs.seatreservation.adr019impl.MAP_REDIS
import com.jun.labs.seatreservation.adr019impl.MAP_TTL
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapView
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.context.annotation.Import
import org.springframework.data.redis.core.StringRedisTemplate
import org.springframework.test.context.TestPropertySource
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** 재합의 2(Q/A 15) — bytes는 bytes-encoding 형태 하나만 담는다 · 요청이 다른 형태를 바라면 응답 때 바꾼다 */
@TestPropertySource(properties = [MAP_TTL, FORM_BYTES])
class SeatMapBytesStoredGzipTest : SeatMapBytesBase() {
    @Test
    fun `기본 gzip — 앱 메모리는 gzip 바이트 하나 · 비압축 요청은 풀어서 같은 JSON`() {
        mixedSeats(50)
        val json = objectsBytes(adapter, view.readDb(s))
        val stored = view.body(s)
        assertTrue(stored.gzipped)
        assertTrue(isGzip(stored.bytes))
        assertContentEquals(json, gunzipOnce(stored.bytes))
        assertContentEquals(json, mapRaw().contentAsByteArray, "gzip을 받지 않는 요청 = 풀어서")
        assertContentEquals(stored.bytes, gzipRaw().contentAsByteArray, "gzip 요청 = 담은 바이트 그대로")
        sameBothWays()
    }
}

@TestPropertySource(properties = [MAP_EVENT, FORM_BYTES, ENCODING_IDENTITY])
class SeatMapBytesStoredIdentityTest : SeatMapBytesBase() {
    @Test
    fun `identity — 앱 메모리는 JSON 바이트 하나 · gzip 요청도 JSON(MockMvc는 서버 압축 없음 — 압축 설정은 SeatMapBytesHttpTest)`() {
        val (a) = seats(1)
        mixedSeats(50)
        val json = objectsBytes(adapter, view.readDb(s))
        val stored = view.body(s)
        assertFalse(stored.gzipped)
        assertContentEquals(json, stored.bytes)
        val gz = gzipRaw()
        assertNull(gz.getHeader("Content-Encoding"))
        assertContentEquals(json, gz.contentAsByteArray)
        hold(a, 100) // 무효화
        assertEquals(false, map()[a])
        assertFalse(view.body(s).gzipped)
    }
}

/** identity · redis — 값에 형태 identity · 본문은 JSON 문자열 그대로 · 길이 · CRC32 · 손상이면 get 실패 */
@Import(RedisTestcontainersConfiguration::class)
@TestPropertySource(properties = [MAP_REDIS, FORM_BYTES, ENCODING_IDENTITY])
class SeatMapBytesRedisIdentityTest : SeatMapBytesBase() {
    @Autowired lateinit var redis: StringRedisTemplate

    private fun key() = "${SeatMapView.REDIS_BYTES_KEY_PREFIX}$s"

    @Test
    fun `Redis 값 = 회차 · 세대 · 시각 · identity · 길이 · CRC32 · JSON — 적중은 같은 바이트 · 손상은 DB`() {
        mixedSeats(80)
        val json = objectsBytes(adapter, view.readDb(s))
        assertContentEquals(json, mapRaw().contentAsByteArray)
        val parts = assertNotNull(redis.opsForValue().get(key())).split(' ', limit = 7)
        val head = listOf(s.toString(), "0", clock.instant().toString(), "identity", json.size.toString())
        assertEquals(head + bytesValueCrc(head.joinToString(" "), json), parts.take(6), "무결성은 머리 다섯 칸 + 본문을 덮는다")
        assertContentEquals(json, parts[6].toByteArray())
        val hit = requests("redis", "cache")
        val gz = gzipRaw()
        assertNull(gz.getHeader("Content-Encoding"))
        assertContentEquals(json, gz.contentAsByteArray)
        assertEquals(hit + 1, requests("redis", "cache"))

        // 손상: 길이는 같고 한 글자만 바뀜 — CRC32가 잡는다
        val tampered = parts.take(6).joinToString(" ") + " " + parts[6].replaceFirst("\"available\":true", "\"available\":tru1")
        redis.opsForValue().set(key(), tampered)
        val get0 = redisFailures("get")
        val db = requests("redis", "db")
        assertContentEquals(json, mapRaw().contentAsByteArray, "손상된 본문을 내지 않는다")
        assertEquals(get0 + 1, redisFailures("get"))
        assertEquals(db + 1, requests("redis", "db"))
    }
}
