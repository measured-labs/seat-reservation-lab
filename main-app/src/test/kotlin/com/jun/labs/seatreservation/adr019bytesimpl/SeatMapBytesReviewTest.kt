package com.jun.labs.seatreservation.adr019bytesimpl

import com.jun.labs.seatreservation.RedisTestcontainersConfiguration
import com.jun.labs.seatreservation.adr019impl.MAP_REDIS
import com.jun.labs.seatreservation.adr019impl.MAP_TTL
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapTestHooks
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
import kotlin.test.assertFailsWith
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

/**
 * 캐시 형태는 하나만 담는다(계약 §1 · §3) — bytes 설정에서는 [SeatMapView.body]만 · objects(또는 none)에서는 [SeatMapView.seats]만 쓴다.
 * 섞어 부르면 IllegalStateException이고 다른 형태의 캐시(앱 메모리 · Redis 좌석 목록 키)는 채워지지 않는다.
 */
@TestPropertySource(properties = [MAP_TTL, FORM_BYTES])
class SeatMapBytesMixedCallsTest : SeatMapBytesBase() {
    @Test
    fun `ttl × bytes — seats는 던지고 DB를 읽지 않는다 · body는 자기 형태 그대로`() {
        seats(2)
        val json = objectsBytes(adapter, view.readDb(s))
        assertContentEquals(json, view.body(s).json())
        val db = requests("ttl", "db")
        val hit = requests("ttl", "cache")
        assertFailsWith<IllegalStateException> { view.seats(s) }
        assertEquals(db, requests("ttl", "db"), "seats는 DB를 읽지 않는다(좌석 목록 캐시를 채우지 않는다)")
        assertEquals(hit, requests("ttl", "cache"))
        assertContentEquals(json, view.body(s).json(), "body는 여전히 자기 캐시에서")
        assertEquals(hit + 1, requests("ttl", "cache"))
    }
}

@Import(RedisTestcontainersConfiguration::class)
@TestPropertySource(properties = [MAP_REDIS, FORM_BYTES])
class SeatMapBytesRedisMixedCallsTest : SeatMapBytesBase() {
    @Autowired lateinit var redis: StringRedisTemplate

    @Test
    fun `redis × bytes — seats는 던지고 좌석 목록 키를 만들지 않는다`() {
        seats(1)
        view.body(s)
        assertFailsWith<IllegalStateException> { view.seats(s) }
        assertEquals(true, redis.hasKey("${SeatMapView.REDIS_BYTES_KEY_PREFIX}$s"))
        assertEquals(false, redis.hasKey("${SeatMapView.REDIS_KEY_PREFIX}$s"), "좌석 목록 키는 없다")
    }
}

@TestPropertySource(properties = [MAP_TTL, FORM_OBJECTS])
class SeatMapObjectsMixedCallsTest : SeatMapBytesBase() {
    @Test
    fun `ttl × objects — body는 던진다 · seats는 그대로`() {
        val (a) = seats(1)
        assertEquals(listOf(a), view.seats(s).map { it.seatId })
        assertFailsWith<IllegalStateException> { view.body(s) }
    }
}

/**
 * 손상된 Redis bytes 값(계약 §3 — 형식 · 길이 · 무결성) — 담긴 형태대로 모든 칸을 검사한 뒤에만 형태가 설정과 다른지 본다:
 * 형태 칸이 설정과 달라도 깨진 값은 get 실패 · gzip 표지인데 본문이 gzip이 아닌 값(길이 · CRC를 그 바이트에 맞춤)도 get 실패 → DB로 200.
 */
@Import(RedisTestcontainersConfiguration::class)
@TestPropertySource(properties = [MAP_REDIS, FORM_BYTES])
class SeatMapBytesRedisMalformedTest : SeatMapBytesBase() {
    @Autowired lateinit var redis: StringRedisTemplate

    private fun key() = "${SeatMapView.REDIS_BYTES_KEY_PREFIX}$s"
    private fun epoch() = redis.opsForValue().get(SeatMapView.REDIS_EPOCH_KEY) ?: "0"
    private fun crc(b: ByteArray) = java.util.zip.CRC32().apply { update(b) }.value.toString(16)

    /** 이 회차 · gzip 표지 · 본문 = [body](길이 · CRC32는 그 바이트에 맞춘다) */
    private fun gzipLabelled(body: ByteArray) =
        "$s ${epoch()} ${clock.instant()} gzip ${body.size} ${crc(body)} ${Base64.getEncoder().encodeToString(body)}"

    @Test
    fun `gzip 표지 · 본문은 gzip 아님 — 압축 없는 GET · gzip GET 모두 DB로 200 · get 실패 +1`() {
        mixedSeats(30)
        val json = objectsBytes(adapter, view.readDb(s))
        val realGzip = java.io.ByteArrayOutputStream().also { o -> java.util.zip.GZIPOutputStream(o).use { it.write(json) } }.toByteArray()
        val wrongMethod = realGzip.copyOf().also { it[2] = 0x07 }
        val bodies = listOf("[]".toByteArray(), json, byteArrayOf(0x1f), byteArrayOf(0x1f, 0x8b.toByte()), wrongMethod)
        for (body in bodies) for (gzipRequest in listOf(false, true)) {
            redis.opsForValue().set(key(), gzipLabelled(body))
            val get0 = redisFailures("get")
            val why = "본문 앞 ${body.take(3)} · gzip 요청=$gzipRequest"
            val r = if (gzipRequest) gzipRaw() else mapRaw()
            assertEquals(200, r.status, why)
            val b = if (r.getHeader("Content-Encoding") == "gzip") gunzipOnce(r.contentAsByteArray) else r.contentAsByteArray
            assertContentEquals(json, b, why)
            assertEquals(get0 + 1, redisFailures("get"), why)
        }
    }

    /**
     * gzip 머리는 맞고 그 뒤가 깨진 본문(길이 · CRC32는 그 바이트에 맞춤) — 끝까지 풀어 보는 검사가 잡는다:
     * 머리 세 바이트만 · 중간에서 자름 · 꼬리 CRC32를 바꿈 · 꼬리 ISIZE를 바꿈 · 꼬리 뒤 쓰레기 · 뒤에 gzip 한 덩이를 더 붙임
     */
    @Test
    fun `gzip 머리 뒤가 깨진 본문 — 압축 없는 GET · gzip GET 모두 DB로 200 · objects와 같은 JSON · get 실패 +1`() {
        mixedSeats(300)
        val json = objectsBytes(adapter, view.readDb(s))
        fun gz(b: ByteArray) = java.io.ByteArrayOutputStream().also { o -> java.util.zip.GZIPOutputStream(o).use { it.write(b) } }.toByteArray()
        val realGzip = gz(json)
        val bodies = mapOf(
            "머리 세 바이트만" to byteArrayOf(0x1f, 0x8b.toByte(), 0x08),
            "중간에서 자름" to realGzip.copyOf(realGzip.size / 2),
            "꼬리 8바이트만 잘라냄" to realGzip.copyOf(realGzip.size - 8),
            "꼬리 CRC32 바꿈" to realGzip.copyOf().also { it[it.size - 8] = (it[it.size - 8].toInt() xor 0x01).toByte() },
            "꼬리 ISIZE 바꿈" to realGzip.copyOf().also { it[it.size - 4] = (it[it.size - 4].toInt() xor 0x01).toByte() },
            "꼬리 뒤 쓰레기" to realGzip + byteArrayOf(1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27),
            "gzip 한 덩이를 더 붙임" to realGzip + gz("x".toByteArray()),
        )
        for ((what, body) in bodies) for (gzipRequest in listOf(false, true)) {
            redis.opsForValue().set(key(), gzipLabelled(body))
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

    /**
     * 정상 gzip 값은 값마다 처음 한 번만 끝까지 푼다 — 다른 인스턴스가 적재한 값(시험이 직접 넣음)은 첫 적중에서 한 번 · 같은 값의 다음 적중은 풀지 않는다 ·
     * 값이 바뀌면(읽기 시작 시각이 다름) 다시 한 번. 이 인스턴스가 적재한 값은 적중에서 한 번도 풀지 않는다(요청당 비용이 그대로).
     */
    @Test
    fun `정상 값은 처음 한 번만 끝까지 푼다 · 자기가 적재한 값은 풀지 않는다`() {
        mixedSeats(300)
        val json = objectsBytes(adapter, view.readDb(s))
        val checks = java.util.concurrent.atomic.AtomicInteger()
        SeatMapTestHooks.beforeContentCheck = { if (it == s) checks.incrementAndGet() }
        try {
            // 이 인스턴스가 적재 → 적중 여러 번: 풀지 않는다
            assertContentEquals(json, mapRaw().contentAsByteArray)
            val hit0 = requests("redis", "cache")
            repeat(3) { assertContentEquals(json, mapRaw().contentAsByteArray) }
            repeat(2) { assertContentEquals(json, gunzipOnce(gzipRaw().contentAsByteArray)) }
            assertEquals(hit0 + 5, requests("redis", "cache"))
            assertEquals(0, checks.get(), "자기가 적재한 값은 풀어 검사하지 않는다")

            // 다른 인스턴스가 적재한 값(같은 내용 · 다른 읽기 시작 시각) → 첫 적중에서만 한 번
            val g = java.io.ByteArrayOutputStream().also { o -> java.util.zip.GZIPOutputStream(o).use { it.write(json) } }.toByteArray()
            redis.opsForValue().set(key(), gzipLabelled(g).replaceFirst(clock.instant().toString(), clock.instant().minusMillis(1).toString()))
            val get0 = redisFailures("get")
            val hit1 = requests("redis", "cache")
            repeat(3) { assertContentEquals(json, mapRaw().contentAsByteArray) }
            repeat(2) { assertContentEquals(g, gzipRaw().contentAsByteArray, "그 gzip 바이트 그대로") }
            assertEquals(hit1 + 5, requests("redis", "cache"), "모두 적중")
            assertEquals(1, checks.get(), "값마다 한 번만 끝까지 푼다")
            assertEquals(get0, redisFailures("get"))

            // 값이 바뀌면(시각이 다름) 다시 한 번
            redis.opsForValue().set(key(), gzipLabelled(g).replaceFirst(clock.instant().toString(), clock.instant().minusMillis(2).toString()))
            repeat(3) { assertContentEquals(json, mapRaw().contentAsByteArray) }
            assertEquals(hit1 + 8, requests("redis", "cache"))
            assertEquals(2, checks.get(), "새 값은 다시 한 번")
        } finally {
            SeatMapTestHooks.beforeContentCheck = null
        }
    }

    @Test
    fun `gzip 인스턴스 · identity 표지인데 깨진 값 — 형태가 달라도 get 실패 +1 · DB로 200`() {
        val (a) = seats(1)
        val now = clock.instant()
        val e = epoch()
        val bad = listOf(
            "$s $e $now identity 3 0 []", // CRC32 틀림
            "$s $e $now identity 9 ${crc("[]".toByteArray())} []", // 길이 틀림
            "$s $e $now identity 2 ${crc("[]".toByteArray())}", // 칸 모자람
            "$s $e notatime identity 2 ${crc("[]".toByteArray())} []", // 시각 형식
            "$s x $now identity 2 ${crc("[]".toByteArray())} []", // 세대 형식
            "x $e $now identity 2 ${crc("[]".toByteArray())} []", // 회차 형식
        )
        for (v in bad) {
            redis.opsForValue().set(key(), v)
            val get0 = redisFailures("get")
            assertEquals(mapOf(a to true), map(), v)
            assertEquals(get0 + 1, redisFailures("get"), v)
        }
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
        redis.opsForValue().set(key, "$s $epoch ${clock.instant()} gzip ${g.size} $crc ${Base64.getEncoder().encodeToString(g)}")
        val get0 = redisFailures("get")
        val db = requests("redis", "db")
        val r = gzipRaw()
        assertEquals(200, r.status)
        assertEquals(null, r.getHeader("Content-Encoding"), "identity · 압축 끔 셀은 gzip 요청에도 압축 없는 JSON")
        assertContentEquals(json, r.contentAsByteArray)
        assertEquals(db + 1, requests("redis", "db"), "형태가 다른 값은 미스")
        assertEquals(get0, redisFailures("get"), "손상이 아니다 — get 실패로 세지 않는다")
        assertEquals("identity", assertNotNull(redis.opsForValue().get(key)).split(' ')[3], "지금 형태로 다시 담는다")
        val hit = requests("redis", "cache")
        assertContentEquals(json, gzipRaw().contentAsByteArray)
        assertEquals(hit + 1, requests("redis", "cache"), "다시 담은 값은 적중")
    }

    @Test
    fun `identity 인스턴스 — gzip 표지인데 깨진 값(base64 · CRC32 · gzip 머리 · 잘린 gzip)은 형태가 달라도 get 실패 +1 · DB로 200`() {
        mixedSeats(5)
        val json = objectsBytes(adapter, view.readDb(s))
        val key = "${SeatMapView.REDIS_BYTES_KEY_PREFIX}$s"
        val epoch = redis.opsForValue().get(SeatMapView.REDIS_EPOCH_KEY) ?: "0"
        val notGzip = "[]".toByteArray()
        val notGzipCrc = java.util.zip.CRC32().apply { update(notGzip) }.value.toString(16)
        val g = java.io.ByteArrayOutputStream().also { o -> java.util.zip.GZIPOutputStream(o).use { it.write(json) } }.toByteArray()
        val cut = g.copyOf(g.size - 3)
        val cutCrc = java.util.zip.CRC32().apply { update(cut) }.value.toString(16)
        val bad = listOf(
            "$s $epoch ${clock.instant()} gzip 3 0 !!!", // base64 아님
            "$s $epoch ${clock.instant()} gzip 2 0 ${Base64.getEncoder().encodeToString(notGzip)}", // CRC32 틀림
            "$s $epoch ${clock.instant()} gzip 2 $notGzipCrc ${Base64.getEncoder().encodeToString(notGzip)}", // gzip 머리 아님
            "$s $epoch ${clock.instant()} gzip ${cut.size} $cutCrc ${Base64.getEncoder().encodeToString(cut)}", // 머리는 맞고 꼬리가 잘림
        )
        for (v in bad) {
            redis.opsForValue().set(key, v)
            val get0 = redisFailures("get")
            val r = gzipRaw()
            assertEquals(200, r.status, v)
            assertContentEquals(json, r.contentAsByteArray, v)
            assertEquals(get0 + 1, redisFailures("get"), v)
        }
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
