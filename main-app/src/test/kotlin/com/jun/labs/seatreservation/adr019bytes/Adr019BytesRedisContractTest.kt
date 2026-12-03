package com.jun.labs.seatreservation.adr019bytes

import com.jun.labs.seatreservation.RedisTestcontainersConfiguration
import com.jun.labs.seatreservation.TestcontainersConfiguration
import com.jun.labs.seatreservation.adr019.DEFAULT_SEAT_MAP_TTL
import com.jun.labs.seatreservation.adr019.M19_REDIS_FAILURES
import com.jun.labs.seatreservation.adr019.P19_REDIS
import com.jun.labs.seatreservation.domain.SeatStatus
import com.jun.labs.seatreservation.support.IntegrationTest
import com.jun.labs.seatreservation.support.PIN_A_OFF
import com.jun.labs.seatreservation.support.PIN_CLEANUP_OFF
import com.jun.labs.seatreservation.support.PIN_C_OFF
import com.jun.labs.seatreservation.support.PIN_FLYWAY_BASE
import com.jun.labs.seatreservation.support.PIN_INC_OFF
import com.jun.labs.seatreservation.support.PIN_METHOD_NONE
import com.jun.labs.seatreservation.support.PIN_SAFETY_OFF
import com.jun.labs.seatreservation.support.PIN_SHAPE_ONE_SHOT
import org.junit.jupiter.api.Assumptions.assumeTrue
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.boot.test.context.SpringBootTest
import org.springframework.boot.test.context.SpringBootTest.WebEnvironment.RANDOM_PORT
import org.springframework.context.annotation.Import
import org.springframework.data.redis.connection.DataType
import org.springframework.data.redis.core.StringRedisTemplate
import org.springframework.test.annotation.DirtiesContext
import org.testcontainers.containers.GenericContainer
import java.time.Duration
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

/** test-contract-bytes §3 — bytes의 Redis 키 `seatmap-bytes:{회차}`(값 형식은 구현 세부 — 시험은 형식을 단언하지 않는다). */
fun bytesRedisKey(scheduleId: Long): ByteArray = "seatmap-bytes:$scheduleId".toByteArray()

/** 값 안에서 gzip 머리(1f 8b)를 찾는다 — 원시 · base64("H4sI" = 1f 8b 08) · hex("1f8b"). 반환 = (머리 시작, 머리 두 바이트를 지난 자리) 또는 null. */
private fun findGzipHead(v: ByteArray): Pair<Int, Int>? {
    for (i in 0 until v.size - 1) if (v[i] == 0x1f.toByte() && v[i + 1] == 0x8b.toByte()) return i to i + 2
    val text = String(v, Charsets.ISO_8859_1)
    text.indexOf("H4sI").takeIf { it >= 0 }?.let { return it to it + 4 }
    text.indexOf("1f8b", ignoreCase = true).takeIf { it >= 0 }?.let { return it to it + 4 }
    return null
}

private fun isPrintableAscii(v: ByteArray): Boolean = v.all { it in 0x20..0x7e }

/** 바이트 하나를 다른 값으로 — 글자 값이면 같은 글자 집합(영숫자) 안에서 바꿔 '형식'은 그대로 두고 내용만 깨뜨린다 */
private fun flipAt(v: ByteArray, i: Int): ByteArray = v.copyOf().also { c ->
    c[i] = if (isPrintableAscii(v)) (if (v[i] == 'A'.code.toByte()) 'B' else 'A').code.toByte() else (v[i].toInt() xor 0xff).toByte()
}

/** redis 공통 — 시험마다 Redis를 비운다(1단계 시험과 같게). */
abstract class Adr019BytesRedisBase : Adr019BytesTtlCacheBase() {
    override val modeValue = "redis"
    override val ttl: Duration = DEFAULT_SEAT_MAP_TTL

    @Autowired lateinit var redis: StringRedisTemplate

    @BeforeEach
    fun flushRedis() {
        redis.connectionFactory!!.connection.use { it.serverCommands().flushDb() }
    }

    @Test
    fun `§1 · §3 — redis × bytes도 맵을 Redis에 둔다(GET 뒤 키 seatmap-bytes 회차가 생긴다)`() {
        seat()
        assertGet(true, "적재")
        val exists = redis.connectionFactory!!.connection.use { c -> c.keyCommands().exists(bytesRedisKey(s)) }
        assertEquals(true, exists, "redis 모드의 bytes 캐시는 Redis 키 seatmap-bytes:$s 에 담는다(§1 · §3)")
    }

    // ── §3 손상된 Redis 값(리뷰 B1) — 캐시로 쓰지 않고 redis.failures{op=get} +1 · DB로 200(gzip · plain 둘 다) ───────────────

    private fun readRaw(): ByteArray = redis.connectionFactory!!.connection.use { c ->
        val type = c.keyCommands().type(bytesRedisKey(s))
        assertEquals(DataType.STRING, type, "시험 가정 — seatmap-bytes:$s 값이 문자열(바이트열) 키다 — 아니면 이 손상 방식을 쓸 수 없다(건너뛰지 않고 실패)")
        assertNotNull(c.stringCommands().get(bytesRedisKey(s)), "적재 뒤 seatmap-bytes:$s 값이 있다")
    }

    /**
     * 값만 바꾼다. 키에 Redis 자체 만료가 있었으면 30초 이상으로 둔다 — 실제 시간으로 키가 사라져 '손상 값'이 아니라 '없는 값'을 읽는 일이 없게
     * (캐시 수명 판정은 앱 Clock 기준 — 1단계 test-contract §1 — 이라 Redis 만료를 늘려도 판정은 그대로다).
     */
    private fun writeRaw(v: ByteArray) = redis.connectionFactory!!.connection.use { c ->
        val pttl = c.keyCommands().pTtl(bytesRedisKey(s)) ?: -1L
        c.stringCommands().set(bytesRedisKey(s), v)
        if (pttl > 0) c.keyCommands().pExpire(bytesRedisKey(s), maxOf(pttl, 30_000L))
    }

    /**
     * 요청 형태(gzip · plain)마다: 두 형태로 캐시에 올림(source=cache 확인) → 앱 밖 쓰기로 DB만 바꿈(정상 적중이면 옛 바이트가 나온다)
     * → Redis 값을 [corrupt]로 바꿈 → GET 한 번: 200 · 지금 DB의 objects 바이트(§2 규칙) · `redis.failures{op=get}` +1 · source=db +1.
     */
    private fun corruptedValueGoesToDb(why: String, corrupt: (ByteArray) -> ByteArray) {
        val ids = (1..40).map { i -> if (i % 4 == 1) seat(SeatStatus.HELD) else seat() } // 2KB를 넘게 — identity · 압축 켬도 gzip이 정해진다
        listOf(true, false).forEachIndexed { round, gzipReq ->
            val form = if (gzipReq) "gzip" else "plain"
            val o1 = primeBoth(why = "$why · $form 적재")
            val target = ids[2 + round * 4] // AVAILABLE 좌석(라운드마다 다른 좌석)
            jdbcTemplate.update("UPDATE product_seat SET status = 'RESERVED' WHERE id = ?", target)
            val o2 = objectsBody(why = "$why · $form 쓰기 뒤")
            assertFalse(o1.contentEquals(o2), "자기 점검 — 캐시와 DB가 갈렸다")

            val v = readRaw()
            val bad = corrupt(v)
            assertFalse(bad.contentEquals(v), "자기 점검 — 값을 바꿨다")
            writeRaw(bad)

            val get0 = redisFailures("get")
            val db0 = requests("db")
            val c0 = requests("cache")
            assertGet(gzipReq, "$why · 손상 값 · $form 요청 → DB로 200(손상된 본문을 내지 않는다)", expected = o2)
            assertEquals(get0 + 1, redisFailures("get"), "$why · $form — 손상 값은 $M19_REDIS_FAILURES{op=get} +1(§3 · 리뷰 B1)")
            assertEquals(db0 + 1, requests("db"), "$why · $form — DB에서 답했다(source=db)")
            assertEquals(c0, requests("cache"), "$why · $form — 손상 값을 캐시 적중으로 세지 않는다")
            assertGet(!gzipReq, "$why · 손상 뒤 다른 형태 요청도 지금 DB 바이트", expected = o2)
        }
    }

    @Test
    fun `§3 손상 — 값 끝 1바이트 잘림(길이) → 캐시로 쓰지 않음 · failures get +1 · DB로 200(gzip · plain)`() =
        corruptedValueGoesToDb("끝 1바이트 잘림") { it.copyOf(it.size - 1) }

    @Test
    fun `§3 손상 — 값 절반 잘림 → 캐시로 쓰지 않음 · failures get +1 · DB로 200(gzip · plain)`() =
        corruptedValueGoesToDb("절반 잘림") { it.copyOf(it.size / 2) }

    @Test
    fun `§3 손상 — 값 가운데 한 바이트 빠짐(길이) → 캐시로 쓰지 않음 · failures get +1 · DB로 200(gzip · plain)`() =
        corruptedValueGoesToDb("가운데 한 바이트 빠짐") { v -> val i = v.size * 3 / 4; v.copyOfRange(0, i) + v.copyOfRange(i + 1, v.size) }

    @Test
    fun `§3 손상 — 엉뚱한 값(형식) → 캐시로 쓰지 않음 · failures get +1 · DB로 200(gzip · plain)`() =
        corruptedValueGoesToDb("엉뚱한 값") { "not-a-seat-map-entry".toByteArray() }

    @Test
    fun `§3 손상 — 빈 값(형식 · 길이) → 캐시로 쓰지 않음 · failures get +1 · DB로 200(gzip · plain)`() =
        corruptedValueGoesToDb("빈 값") { ByteArray(0) }

    @Test
    fun `§3 손상 — gzip을 담을 때 gzip 머리 두 바이트 뒤 잘린 값 → 캐시로 쓰지 않음 · failures get +1 · DB로 200(gzip · plain)`() {
        assumeTrue(storedEncoding == "gzip", "gzip을 담는 컨텍스트만")
        corruptedValueGoesToDb("gzip 머리 뒤 잘림") { v ->
            val head = assertNotNull(findGzipHead(v), "시험 가정 — 값 안에서 gzip 머리(원시 · base64 · hex)를 찾는다(값 형식은 구현 세부 — 못 찾으면 건너뛰지 않고 실패)")
            v.copyOf(head.second)
        }
    }

    @Test
    fun `§3 손상 — gzip을 담을 때 gzip 본문 가운데 바이트를 바꾼 값(무결성) → 캐시로 쓰지 않음 · failures get +1 · DB로 200(gzip · plain)`() {
        assumeTrue(storedEncoding == "gzip", "gzip을 담는 컨텍스트만")
        corruptedValueGoesToDb("gzip 본문 바이트 바꿈") { v ->
            val head = assertNotNull(findGzipHead(v), "시험 가정 — 값 안에서 gzip 머리를 찾는다(값 형식은 구현 세부 — 못 찾으면 건너뛰지 않고 실패)")
            flipAt(v, head.second + (v.size - head.second) / 2)
        }
    }

    @Test
    fun `§3 손상 — identity를 담을 때 JSON 끝이 잘린 값 → 캐시로 쓰지 않음 · failures get +1 · DB로 200(gzip · plain)`() {
        assumeTrue(storedEncoding == "identity", "identity를 담는 컨텍스트만")
        corruptedValueGoesToDb("identity JSON 끝 잘림") { v ->
            val end = String(v, Charsets.ISO_8859_1).lastIndexOf(']')
            assertTrue(end > 0, "시험 가정 — 값 안에 JSON 배열 끝(])이 보인다(원문 JSON — 못 찾으면 건너뛰지 않고 실패)")
            v.copyOf(end) // 배열 닫는 괄호부터 잘라 냄
        }
    }
}

/** redis × bytes(기본 gzip) × 응답 압축 켬 — TTL 기본 1s(키를 주지 않음). */
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        B_SCHED_OFF, B_COMP_SCHED_OFF, PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF, PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT,
        PIN_FLYWAY_BASE, P19_REDIS, F_BYTES, COMPRESSION_ON,
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class, RedisTestcontainersConfiguration::class)
class Adr019BytesRedisCompressionOnTest : Adr019BytesRedisBase()

/** redis × bytes(기본 gzip) × 응답 압축 끔(명시). */
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        B_SCHED_OFF, B_COMP_SCHED_OFF, PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF, PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT,
        PIN_FLYWAY_BASE, P19_REDIS, F_BYTES, COMPRESSION_OFF,
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class, RedisTestcontainersConfiguration::class)
class Adr019BytesRedisCompressionOffTest : Adr019BytesRedisBase()

/** redis × bytes × identity를 담음 × 응답 압축 켬(재합의 2 Q/A 15). */
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        B_SCHED_OFF, B_COMP_SCHED_OFF, PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF, PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT,
        PIN_FLYWAY_BASE, P19_REDIS, F_BYTES, E_IDENTITY, COMPRESSION_ON,
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class, RedisTestcontainersConfiguration::class)
class Adr019BytesRedisIdentityCompressionOnTest : Adr019BytesRedisBase()

/** redis × bytes × identity를 담음 × 응답 압축 끔. */
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        B_SCHED_OFF, B_COMP_SCHED_OFF, PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF, PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT,
        PIN_FLYWAY_BASE, P19_REDIS, F_BYTES, E_IDENTITY, COMPRESSION_OFF,
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class, RedisTestcontainersConfiguration::class)
class Adr019BytesRedisIdentityCompressionOffTest : Adr019BytesRedisBase()

/*
 * §3 Redis 실패 격리(1단계 S6) — redis × bytes에서 Redis가 멈추면 GET은 DB로 200(지금 상태 · 두 형태 모두 §2 규칙) · `seat.seatmap.redis.failures` 증가.
 * Redis 컨테이너를 멈추므로 이 컨텍스트는 다시 쓰지 않는다(@DirtiesContext). 명령 제한 시간은 1단계 시험과 같은 키로 짧게.
 */
abstract class Adr019BytesRedisFailureBase : Adr019BytesBase() {

    @Test
    fun `§3 Redis 실패 — Redis가 멈추면 GET은 DB로 200(지금 상태 · gzip · plain 둘 다 objects와 바이트 같음) · 실패 지표 증가`() {
        val a = seat()
        repeat(39) { seat() }
        val o1 = primeBoth(why = "Redis 살아 있을 때")

        jdbcTemplate.update("UPDATE product_seat SET status = 'HELD' WHERE id = ?", a) // 캐시(TTL 안 — 고정 시계)와 DB가 갈림
        val o2 = objectsBody(why = "쓰기 뒤")
        assertFalse(o1.contentEquals(o2), "자기 점검 — 캐시와 DB가 갈렸다")
        (appCtx.getBean("redisContainer") as GenericContainer<*>).stop()

        val failures0 = redisFailures()
        val get0 = redisFailures("get")
        val db0 = requests("db")
        assertGet(true, "Redis 멈춤 gzip 1", expected = o2)
        assertGet(false, "Redis 멈춤 plain 2", expected = o2)
        assertGet(true, "Redis 멈춤 gzip 3", expected = o2)
        assertTrue(redisFailures("get") >= get0 + 3, "$M19_REDIS_FAILURES{op=get} — Redis 읽기 실패마다 +1: ${redisFailures("get")} (전 $get0)")
        assertTrue(redisFailures() > failures0, "$M19_REDIS_FAILURES 합이 늘었다")
        assertEquals(db0 + 3, requests("db"), "Redis 실패 때는 DB에서 답했다(source=db)")
    }
}

/** Redis 실패 × bytes(기본 gzip) × 응답 압축 켬. */
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        B_SCHED_OFF, B_COMP_SCHED_OFF, PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF, PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT,
        PIN_FLYWAY_BASE, P19_REDIS, F_BYTES, COMPRESSION_ON, "spring.data.redis.timeout=1s", "spring.data.redis.connect-timeout=1s",
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class, RedisTestcontainersConfiguration::class)
@DirtiesContext(classMode = DirtiesContext.ClassMode.AFTER_CLASS)
class Adr019BytesRedisFailureTest : Adr019BytesRedisFailureBase()

/** Redis 실패 × bytes × identity를 담음 × 응답 압축 끔. */
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        B_SCHED_OFF, B_COMP_SCHED_OFF, PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF, PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT,
        PIN_FLYWAY_BASE, P19_REDIS, F_BYTES, E_IDENTITY, COMPRESSION_OFF, "spring.data.redis.timeout=1s", "spring.data.redis.connect-timeout=1s",
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class, RedisTestcontainersConfiguration::class)
@DirtiesContext(classMode = DirtiesContext.ClassMode.AFTER_CLASS)
class Adr019BytesRedisIdentityFailureTest : Adr019BytesRedisFailureBase()
