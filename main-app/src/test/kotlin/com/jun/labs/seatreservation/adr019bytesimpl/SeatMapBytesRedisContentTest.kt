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
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

/**
 * Redis bytes 값의 본문 내용(계약 §3 — 2026-11-23): 본문(gzip이면 끝까지 푼 것)이 objects 응답과 같은 JSON이 아니면 손상이다 —
 * 길이 · CRC32(gzip이면 꼬리까지)를 그 본문에 맞춰 넣어도 get 실패 +1 · DB로 200 · objects와 같은 JSON.
 * 정상 값은 이 인스턴스가 처음 볼 때 한 번만 검사하고(자기가 적재한 값은 0번) · 기억은 상한을 넘지 않는다.
 */
abstract class SeatMapBytesRedisContentCases(private val gzipped: Boolean) : SeatMapBytesBase() {
    @Autowired lateinit var redis: StringRedisTemplate

    protected fun key(scheduleId: Long = s) = "${SeatMapView.REDIS_BYTES_KEY_PREFIX}$scheduleId"
    private fun epoch() = redis.opsForValue().get(SeatMapView.REDIS_EPOCH_KEY) ?: "0"
    protected fun gz(b: ByteArray) = ByteArrayOutputStream().also { o -> GZIPOutputStream(o).use { it.write(b) } }.toByteArray()

    /** 이 인스턴스 형태의 회차 [scheduleId] Redis 값 — 본문 = [json](gzip이면 gzip으로 감싼다) · 길이 · CRC32는 담는 바이트에 맞춘다 */
    protected fun value(json: ByteArray, readAtShift: Long = 0, scheduleId: Long = s): String =
        storedValue(if (gzipped) gz(json) else json, readAtShift, scheduleId)

    /** 담는 바이트([stored] — gzip 인스턴스면 gzip 바이트 그대로)로 만든 회차 [scheduleId] Redis 값 · 길이 · CRC32는 그 바이트에 맞춘다 */
    protected fun storedValue(stored: ByteArray, readAtShift: Long = 0, scheduleId: Long = s): String {
        val crc = CRC32().apply { update(stored) }.value.toString(16)
        val text = if (gzipped) Base64.getEncoder().encodeToString(stored) else String(stored, Charsets.UTF_8)
        return "$scheduleId ${epoch()} ${clock.instant().minusMillis(readAtShift)} ${if (gzipped) "gzip" else "identity"} ${stored.size} $crc $text"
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

    /** 본문 [b](gzip이면 푼다)가 [expected]와 같은지 — 압축 없는 GET · gzip GET 응답 공용 */
    private fun bodyOf(r: org.springframework.mock.web.MockHttpServletResponse) =
        if (r.getHeader("Content-Encoding") == "gzip") gunzipOnce(r.contentAsByteArray) else r.contentAsByteArray

    /**
     * 값은 자기 회차를 담는다(계약 §3 · 명세 M9 '다른 회차 키에 쓴 값') — 회차 A가 적재한 정상 값을 회차 B 키에 그대로 두면 손상이다:
     * B의 GET(압축 없는 · gzip)은 get 실패 +1 · DB로 B의 맵. 같은 값을 없는 회차 키에 두면 get 실패 +1 · DB가 404(SEAT_NOT_FOUND) — DB 읽기에서 404가 난다(캐시를 본 뒤).
     */
    @Test
    fun `다른 회차 키에 쓴 정상 값 — 그 회차는 DB로 자기 맵 · 없는 회차는 404 · get 실패 +1`() {
        mixedSeats(30)
        val a = s
        assertEquals(200, mapRaw(a).status) // A 적재
        val rawA = assertNotNull(redis.opsForValue().get(key(a)))
        val b = productScheduleRepository.save(com.jun.labs.seatreservation.domain.ProductSchedule(productId = schedule.productId, startsAt = schedule.startsAt)).id!!
        productSeatRepository.saveAll((1..5).map { com.jun.labs.seatreservation.domain.ProductSeat(scheduleId = b, section = "B", rowNo = 1, seatNo = it) })
        val jsonB = objectsBytes(adapter, view.readDb(b))
        for (gzipRequest in listOf(false, true)) {
            redis.opsForValue().set(key(b), rawA)
            val get0 = redisFailures("get")
            val db0 = requests("redis", "db")
            val why = "gzip 요청=$gzipRequest"
            val r = if (gzipRequest) gzipRaw(b) else mapRaw(b)
            assertEquals(200, r.status, why)
            assertContentEquals(jsonB, bodyOf(r), "B의 맵 · $why")
            assertEquals(get0 + 1, redisFailures("get"), why)
            assertEquals(db0 + 1, requests("redis", "db"), "DB로 답했다 · $why")
        }
        val missing = 987_654_321L
        try {
            for (gzipRequest in listOf(false, true)) {
                redis.opsForValue().set(key(missing), rawA)
                val get0 = redisFailures("get")
                val r = if (gzipRequest) gzipRaw(missing) else mapRaw(missing)
                assertEquals(404, r.status, "없는 회차 · gzip 요청=$gzipRequest")
                assertEquals("SEAT_NOT_FOUND", objectMapper.readTree(bodyOf(r)).get("code").asText())
                assertEquals(get0 + 1, redisFailures("get"), "없는 회차 · gzip 요청=$gzipRequest")
            }
        } finally {
            redis.delete(key(missing))
        }
    }

    /** 회차 칸이 없는 옛 형식 값(세대 · 시각 · 형태 · 길이 · CRC32 · 본문 — 칸이 모두 맞음)은 읽을 수 없는 값이다 — get 실패 +1 · DB로 200 */
    @Test
    fun `회차 칸이 없는 옛 형식 값 — get 실패 +1 · DB로 200`() {
        mixedSeats(30)
        val json = objectsBytes(adapter, view.readDb(s))
        val stored = if (gzipped) gz(json) else json
        val crc = CRC32().apply { update(stored) }.value.toString(16)
        val text = if (gzipped) Base64.getEncoder().encodeToString(stored) else String(stored, Charsets.UTF_8)
        val old = "${epoch()} ${clock.instant().minusMillis(1)} ${if (gzipped) "gzip" else "identity"} ${stored.size} $crc $text"
        for (gzipRequest in listOf(false, true)) {
            redis.opsForValue().set(key(), old)
            val get0 = redisFailures("get")
            val db0 = requests("redis", "db")
            val r = if (gzipRequest) gzipRaw() else mapRaw()
            assertEquals(200, r.status)
            assertContentEquals(json, bodyOf(r), "gzip 요청=$gzipRequest")
            assertEquals(get0 + 1, redisFailures("get"), "gzip 요청=$gzipRequest")
            assertEquals(db0 + 1, requests("redis", "db"), "gzip 요청=$gzipRequest")
        }
    }

    /**
     * 기억에는 상한이 있다([SeatMapView.VERIFIED_VALUES_LIMIT]) — 상한 + 3개 회차의 남이 적재한 값을 차례로 본 뒤 거꾸로 다시 보면,
     * 가장 최근 상한 개는 검사 없이 적중하고 가장 오래된 3개만 다시 검사한다(기억에 남은 값 = 정확히 상한 개).
     * 값마다 자기 키의 회차를 싣는다(회차 칸이 키와 같아야 적중 — DB에 없는 회차 번호지만 캐시 층은 DB에 회차가 있는지 보지 않는다).
     */
    @Test
    fun `검사를 통과한 값의 기억은 상한을 넘지 않는다 — 넘으면 가장 오래된 것부터 버린다`() {
        val limit = SeatMapView.VERIFIED_VALUES_LIMIT
        val extra = 3
        val base = 900_000_000L
        val ids = (base until base + limit + extra).toList()
        for (id in ids) redis.opsForValue().set(key(id), value("[]".toByteArray(), scheduleId = id))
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

/**
 * gzip 본문은 풀어 낸 크기에 상한이 있다([SeatMapView.GUNZIP_LIMIT] — 계약 §3 · 명세 M9 '비정상으로 큰 값'): 넘는 값은 끝까지 풀지 않고 손상이다 —
 * 압축 없는 GET · gzip GET 모두 DB로 200 · objects와 같은 JSON · get 실패 +1. 본문이 objects 직렬화 그대로인 좌석 목록이어도(지어낸 좌석) 상한을 넘으면 손상이다.
 * 상한과 같은 크기는 받는다(경계).
 */
@Import(RedisTestcontainersConfiguration::class)
@TestPropertySource(properties = [MAP_REDIS, FORM_BYTES, ENCODING_GZIP])
class SeatMapBytesRedisGzipContentTest : SeatMapBytesRedisContentCases(gzipped = true) {

    /** objects 직렬화 그대로인 좌석 목록 JSON(지어낸 좌석 · seatId 오름차순) — 바이트 수가 정확히 [size] */
    private fun fabricatedMapJson(size: Int): ByteArray {
        val e = objectMapper.writeValueAsBytes(SeatMapSeat(1_000_000L, "A", 1, 1, true)).size // seatId 일곱 자리 — 칸마다 같은 길이
        val n = (size - 1) / (e + 1) // '[' ']' + 칸 n개 + 쉼표 n-1개 ≤ size
        val pad = size - (2 + n * e + (n - 1))
        val seats = (0 until n).map { SeatMapSeat(1_000_000L + it, if (it == n - 1) "A" + "x".repeat(pad) else "A", 1, 1, true) }
        return objectMapper.writeValueAsBytes(seats).also { assertEquals(size, it.size, "지어낸 JSON 크기") }
    }

    /** gzip 꼬리 ISIZE(마지막 4바이트 · little-endian)를 [isize]로 바꾼다 */
    private fun withIsize(g: ByteArray, isize: Int) = g.copyOf().also {
        for (i in 0 until 4) it[it.size - 4 + i] = (isize ushr (8 * i)).toByte()
    }

    @Test
    fun `풀어 낸 크기가 상한을 넘는 gzip — 압축 없는 GET · gzip GET 모두 DB로 200 · objects와 같은 JSON · get 실패 +1`() {
        val limit = SeatMapView.GUNZIP_LIMIT
        mixedSeats(30)
        val json = objectsBytes(adapter, view.readDb(s))
        val over = gz(fabricatedMapJson(limit + 1))
        val zeros = gz(ByteArray(limit + 1))
        val bodies = mapOf(
            "좌석 목록 JSON · 상한 + 1바이트" to over,
            "좌석 목록 JSON · 상한 + 1바이트 · ISIZE를 작게 위조" to withIsize(over, 2),
            "0 바이트 · 상한 + 1바이트" to zeros,
            "0 바이트 · 상한 + 1바이트 · ISIZE를 작게 위조" to withIsize(zeros, 2),
        )
        for ((what, stored) in bodies) for (gzipRequest in listOf(false, true)) {
            redis.opsForValue().set(key(), storedValue(stored))
            val get0 = redisFailures("get")
            val db0 = requests("redis", "db")
            val why = "$what · gzip 요청=$gzipRequest"
            val r = if (gzipRequest) gzipRaw() else mapRaw()
            assertEquals(200, r.status, why)
            val b = if (r.getHeader("Content-Encoding") == "gzip") gunzipOnce(r.contentAsByteArray) else r.contentAsByteArray
            // 큰 배열을 실패 메시지에 싣지 않는다(시험 보고가 수십 MB가 된다)
            assertTrue(json.contentEquals(b), "objects와 같은 JSON이 아니다(응답 ${b.size}바이트 · 기대 ${json.size}바이트) · $why")
            assertEquals(get0 + 1, redisFailures("get"), why)
            assertEquals(db0 + 1, requests("redis", "db"), "DB로 답했다 · $why")
        }
    }

    @Test
    fun `풀어 낸 크기가 상한과 같은 gzip은 받는다(경계)`() {
        val atLimit = fabricatedMapJson(SeatMapView.GUNZIP_LIMIT)
        redis.opsForValue().set(key(), storedValue(gz(atLimit)))
        val get0 = redisFailures("get")
        val hit0 = requests("redis", "cache")
        assertTrue(atLimit.contentEquals(view.body(s).json()), "상한과 같은 크기는 적중으로 쓴다")
        assertEquals(hit0 + 1, requests("redis", "cache"))
        assertEquals(get0, redisFailures("get"))
    }
}

@Import(RedisTestcontainersConfiguration::class)
@TestPropertySource(properties = [MAP_REDIS, FORM_BYTES, ENCODING_IDENTITY])
class SeatMapBytesRedisIdentityContentTest : SeatMapBytesRedisContentCases(gzipped = false)
