package com.jun.labs.seatreservation.adr019bytesimpl

import com.jun.labs.seatreservation.RedisTestcontainersConfiguration
import com.jun.labs.seatreservation.adr019impl.MAP_REDIS
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapSeat
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapTestHooks
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapView
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.context.annotation.Import
import org.springframework.data.redis.core.StringRedisTemplate
import org.springframework.test.context.TestPropertySource
import java.io.ByteArrayOutputStream
import java.util.Base64
import java.util.concurrent.atomic.AtomicInteger
import java.util.zip.CRC32
import java.util.zip.GZIPOutputStream
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals

/**
 * Redis bytes 값의 본문 내용(계약 §3 — 2026-11-23): 본문(gzip이면 끝까지 푼 것)이 objects 응답과 같은 JSON이 아니면 손상이다 —
 * 길이 · CRC32(gzip이면 꼬리까지)를 그 본문에 맞춰 넣어도 get 실패 +1 · DB로 200 · objects와 같은 JSON.
 * 정상 값은 이 인스턴스가 처음 볼 때 한 번만 검사하고(자기가 적재한 값은 0번) · 기억은 상한을 넘지 않는다.
 */
abstract class SeatMapBytesRedisContentCases(private val gzipped: Boolean) : SeatMapBytesBase() {
    @Autowired lateinit var redis: StringRedisTemplate

    private fun key(scheduleId: Long = s) = "${SeatMapView.REDIS_BYTES_KEY_PREFIX}$scheduleId"
    private fun epoch() = redis.opsForValue().get(SeatMapView.REDIS_EPOCH_KEY) ?: "0"
    private fun gz(b: ByteArray) = ByteArrayOutputStream().also { o -> GZIPOutputStream(o).use { it.write(b) } }.toByteArray()

    /** 이 인스턴스 형태의 Redis 값 — 본문 = [json](gzip이면 gzip으로 감싼다) · 길이 · CRC32는 담는 바이트에 맞춘다 */
    private fun value(json: ByteArray, readAtShift: Long = 0): String {
        val stored = if (gzipped) gz(json) else json
        val crc = CRC32().apply { update(stored) }.value.toString(16)
        val text = if (gzipped) Base64.getEncoder().encodeToString(stored) else String(stored, Charsets.UTF_8)
        return "${epoch()} ${clock.instant().minusMillis(readAtShift)} ${if (gzipped) "gzip" else "identity"} ${stored.size} $crc $text"
    }

    @Test
    fun `본문 내용이 objects JSON이 아닌 값 — 압축 없는 GET · gzip GET 모두 DB로 200 · objects와 같은 JSON · get 실패 +1`() {
        mixedSeats(30)
        val seats = view.readDb(s)
        val json = objectsBytes(adapter, seats)
        val text = String(json, Charsets.UTF_8)
        fun ser(list: List<SeatMapSeat>) = objectMapper.writeValueAsBytes(list)
        val bodies = mapOf(
            "JSON 아님" to "not".toByteArray(),
            "필드가 빠진 객체 배열" to text.replace(Regex(""","available":(true|false)"""), "").toByteArray(),
            "필드 이름이 다름" to text.replace("\"seatNo\"", "\"seat_no\"").toByteArray(),
            "좌석 순서를 뒤집음" to ser(seats.reversed()),
            "같은 seatId 중복" to ser(listOf(seats[0]) + seats),
            "공백을 넣음(직렬화 바이트만 다름)" to text.replace("},{", "}, {").toByteArray(),
            "정상 JSON 뒤에 쓰레기" to (text + "xyz").toByteArray(),
            "null 한 칸" to "[null]".toByteArray(),
        )
        for ((what, body) in bodies) for (gzipRequest in listOf(false, true)) {
            redis.opsForValue().set(key(), value(body))
            val get0 = redisFailures("get")
            val db0 = requests("redis", "db")
            val why = "$what · gzip 요청=$gzipRequest"
            val r = if (gzipRequest) gzipRaw() else mapRaw()
            assertEquals(200, r.status, why)
            val b = if (r.getHeader("Content-Encoding") == "gzip") gunzipOnce(r.contentAsByteArray) else r.contentAsByteArray
            assertContentEquals(json, b, why)
            assertEquals(get0 + 1, redisFailures("get"), why)
            assertEquals(db0 + 1, requests("redis", "db"), "DB로 답했다 · $why")
        }
    }

    @Test
    fun `정상 값은 처음 한 번만 내용을 검사한다 · 자기가 적재한 값은 검사하지 않는다`() {
        mixedSeats(300)
        val json = objectsBytes(adapter, view.readDb(s))
        val checks = AtomicInteger()
        SeatMapTestHooks.beforeContentCheck = { if (it == s) checks.incrementAndGet() }
        try {
            assertContentEquals(json, mapRaw().contentAsByteArray) // 이 인스턴스가 적재
            val hit0 = requests("redis", "cache")
            repeat(3) { assertContentEquals(json, mapRaw().contentAsByteArray) }
            assertEquals(hit0 + 3, requests("redis", "cache"))
            assertEquals(0, checks.get(), "자기가 적재한 값은 검사하지 않는다")

            redis.opsForValue().set(key(), value(json, readAtShift = 1)) // 다른 인스턴스가 적재한 값(같은 내용 · 다른 읽기 시작 시각)
            val get0 = redisFailures("get")
            val hit1 = requests("redis", "cache")
            repeat(3) { assertContentEquals(json, mapRaw().contentAsByteArray) }
            repeat(2) {
                val r = gzipRaw()
                assertContentEquals(json, if (r.getHeader("Content-Encoding") == "gzip") gunzipOnce(r.contentAsByteArray) else r.contentAsByteArray)
            }
            assertEquals(hit1 + 5, requests("redis", "cache"), "모두 적중")
            assertEquals(1, checks.get(), "값마다 한 번만 검사한다")
            assertEquals(get0, redisFailures("get"))

            redis.opsForValue().set(key(), value(json, readAtShift = 2)) // 값이 바뀌면 다시 한 번
            repeat(2) { assertContentEquals(json, mapRaw().contentAsByteArray) }
            assertEquals(2, checks.get(), "새 값은 다시 한 번")
        } finally {
            SeatMapTestHooks.beforeContentCheck = null
        }
    }

    /**
     * 기억에는 상한이 있다([SeatMapView.VERIFIED_VALUES_LIMIT]) — 상한 + 3개 회차의 남이 적재한 값을 차례로 본 뒤 거꾸로 다시 보면,
     * 가장 최근 상한 개는 검사 없이 적중하고 가장 오래된 3개만 다시 검사한다(기억에 남은 값 = 정확히 상한 개).
     */
    @Test
    fun `검사를 통과한 값의 기억은 상한을 넘지 않는다 — 넘으면 가장 오래된 것부터 버린다`() {
        val limit = SeatMapView.VERIFIED_VALUES_LIMIT
        val extra = 3
        val base = 900_000_000L
        val ids = (base until base + limit + extra).toList()
        val empty = value("[]".toByteArray())
        for (id in ids) redis.opsForValue().set(key(id), empty)
        val checks = AtomicInteger()
        SeatMapTestHooks.beforeContentCheck = { if (it >= base) checks.incrementAndGet() }
        try {
            val get0 = redisFailures("get")
            for (id in ids) assertContentEquals("[]".toByteArray(), view.body(id).json())
            assertEquals(ids.size, checks.get(), "처음 보는 값은 모두 한 번씩")
            checks.set(0)
            for (id in ids.reversed()) assertContentEquals("[]".toByteArray(), view.body(id).json())
            assertEquals(extra, checks.get(), "기억에 남은 값 = 가장 최근 $limit 개(오래된 $extra 개만 다시 검사)")
            assertEquals(get0, redisFailures("get"))
        } finally {
            SeatMapTestHooks.beforeContentCheck = null
            redis.delete(ids.map { key(it) })
        }
    }
}

@Import(RedisTestcontainersConfiguration::class)
@TestPropertySource(properties = [MAP_REDIS, FORM_BYTES, ENCODING_GZIP])
class SeatMapBytesRedisGzipContentTest : SeatMapBytesRedisContentCases(gzipped = true)

@Import(RedisTestcontainersConfiguration::class)
@TestPropertySource(properties = [MAP_REDIS, FORM_BYTES, ENCODING_IDENTITY])
class SeatMapBytesRedisIdentityContentTest : SeatMapBytesRedisContentCases(gzipped = false)
