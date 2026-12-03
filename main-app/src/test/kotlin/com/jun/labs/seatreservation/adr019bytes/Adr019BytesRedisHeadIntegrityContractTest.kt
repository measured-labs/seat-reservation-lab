package com.jun.labs.seatreservation.adr019bytes

import com.fasterxml.jackson.databind.node.ArrayNode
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
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.boot.test.context.SpringBootTest
import org.springframework.boot.test.context.SpringBootTest.WebEnvironment.RANDOM_PORT
import org.springframework.context.annotation.Import
import org.springframework.data.redis.connection.DataType
import org.springframework.data.redis.core.StringRedisTemplate
import java.io.ByteArrayOutputStream
import java.time.Instant
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertTrue
import kotlin.test.fail

/*
 * test-contract-bytes §3(2026-11-23 · 새 문구):
 * - 무결성 검사는 본문만이 아니라 값의 머리 칸(회차 · 세대 · 시각 · 형태 · 길이)도 덮는다 — 머리 칸 한 글자가 바뀐 값도 손상
 *   → 캐시 적중으로 쓰지 않고 redis.failures{op=get} +1 · DB로 200 · 본문은 objects 기준 응답과 같다.
 * - 본문은 크기에 상한(1만 석 맵의 수십 배 — identity는 담긴 JSON) — 넘으면 손상(명세 M9 크기 보장 범위 · 우연한 손상 · 쓰는 쪽 결함).
 *
 * 머리 칸의 뜻 · 형식은 구현 세부라 시험이 정하지 않는다 — 적재된 값을 [BytesValueCodec]으로 읽어 본문 · 길이 칸 · 무결성 칸을 찾고,
 * 무결성 칸을 뺀 머리의 영숫자 칸마다 한 글자를 같은 글자 집합의 다른 글자로 바꾼다(무결성 칸은 그대로 — 우연한 손상 흉내).
 * 시각 칸은 적재 때 앱 Clock 시각의 표현(ISO-8601 · epoch 초 · 밀리초 · 마이크로초 · 나노초)을 머리에서 찾아 정한다.
 * 형식을 알아내지 못하면 건너뛰지 않고 실패한다.
 */

/** 한 글자를 같은 글자 집합(숫자 · 소문자 · 대문자) 안의 다른 글자로 */
private fun otherChar(c: Char): Char = when (c) {
    in '0'..'8' -> c + 1
    '9' -> '0'
    in 'a'..'y' -> c + 1
    'z' -> 'a'
    in 'A'..'Y' -> c + 1
    'Z' -> 'A'
    else -> fail("시험 가정 — 영숫자 칸만 바꾼다: '$c'")
}

private fun replaceAt(head: String, i: Int, c: Char): String = StringBuilder(head).also { it.setCharAt(i, c) }.toString()

/** 시각 칸의 표현 — 이름 · 적재 시각을 쓴 글자열 · 바꾼 글자열을 시각으로 읽기(못 읽으면 null) */
private class TimeRepr(val name: String, val format: (Instant) -> String, val parse: (String) -> Instant?)

private val ISO_MILLIS: DateTimeFormatter = DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ss.SSSX").withZone(ZoneOffset.UTC)

private val TIME_REPRS = listOf(
    TimeRepr("ISO-8601", { it.toString() }, { runCatching { Instant.parse(it) }.getOrNull() }),
    TimeRepr("ISO-8601 밀리초", { ISO_MILLIS.format(it) }, { runCatching { Instant.parse(it) }.getOrNull() }),
    TimeRepr("epoch 밀리초", { it.toEpochMilli().toString() }, { s -> s.toLongOrNull()?.let { runCatching { Instant.ofEpochMilli(it) }.getOrNull() } }),
    TimeRepr("epoch 초", { it.epochSecond.toString() }, { s -> s.toLongOrNull()?.let { runCatching { Instant.ofEpochSecond(it) }.getOrNull() } }),
    TimeRepr(
        "epoch 마이크로초", { (it.epochSecond * 1_000_000 + it.nano / 1_000).toString() },
        { s -> s.toLongOrNull()?.let { runCatching { Instant.ofEpochSecond(Math.floorDiv(it, 1_000_000L), Math.floorMod(it, 1_000_000L) * 1_000) }.getOrNull() } },
    ),
    TimeRepr(
        "epoch 나노초", { (it.epochSecond * 1_000_000_000 + it.nano).toString() },
        { s -> s.toLongOrNull()?.let { runCatching { Instant.ofEpochSecond(Math.floorDiv(it, 1_000_000_000L), Math.floorMod(it, 1_000_000_000L)) }.getOrNull() } },
    ),
)

/** 머리에서 [loadedAt]을 쓴 시각 칸 하나를 찾는다(앞뒤가 영숫자가 아닌 자리) — 하나로 정해지지 않으면 실패 */
private fun findTimeField(head: String, loadedAt: Instant): Pair<IntRange, TimeRepr> {
    val hits = TIME_REPRS.flatMap { r ->
        val t = r.format(loadedAt)
        Regex(Regex.escape(t)).findAll(head)
            .filter { m -> (m.range.first == 0 || !head[m.range.first - 1].isLetterOrDigit()) && (m.range.last + 1 >= head.length || !head[m.range.last + 1].isLetterOrDigit()) }
            .map { it.range to r }.toList()
    }
    return hits.distinctBy { it.first }.singleOrNull()
        ?: fail("시험 가정 실패 — 머리 '$head'에서 적재 시각 $loadedAt 을 쓴 시각 칸을 하나로 찾지 못했다(후보 ${hits.map { it.second.name to it.first }})")
}

/** 시각 칸에서 한 글자만 바꿔 적재 시각보다 하루 넘게 미래인 시각이 되는 머리(앞자리부터 찾는다) */
private fun futureTimeHead(head: String, field: IntRange, repr: TimeRepr, loadedAt: Instant): Pair<String, Instant> {
    for (i in field) {
        val c = head[i]
        if (!c.isDigit()) continue
        for (d in (c + 1)..'9') {
            val h = replaceAt(head, i, d)
            val t = repr.parse(h.substring(field)) ?: continue
            if (t.isAfter(loadedAt.plusSeconds(86_400))) return h to t
        }
    }
    fail("시험 가정 실패 — 시각 칸 '${head.substring(field)}'(${repr.name})의 한 글자를 바꿔 미래 시각을 만들지 못했다")
}

/** redis × bytes — 값의 머리 칸 한 글자 손상 · 본문 크기 상한. 시험마다 Redis를 비운다. */
abstract class Adr019BytesRedisHeadIntegrityBase : Adr019BytesBase() {

    @Autowired lateinit var redis: StringRedisTemplate

    @BeforeEach
    fun flushRedisForHead() {
        redis.connectionFactory!!.connection.use { it.serverCommands().flushDb() }
    }

    protected fun readRaw(id: Long = s): ByteArray = redis.connectionFactory!!.connection.use { c ->
        val type = c.keyCommands().type(bytesRedisKey(id))
        assertEquals(DataType.STRING, type, "시험 가정 — seatmap-bytes:$id 값이 문자열(바이트열) 키다(건너뛰지 않고 실패)")
        assertNotNull(c.stringCommands().get(bytesRedisKey(id)), "적재 뒤 seatmap-bytes:$id 값이 있다")
    }

    /** 값만 바꾼다 — Redis 자체 만료가 있었으면 30초 이상으로(실제 시간으로 키가 사라져 '없는 값'을 읽지 않게 · 수명 판정은 앱 Clock) */
    protected fun writeRaw(v: ByteArray, id: Long = s) = redis.connectionFactory!!.connection.use { c ->
        val pttl = c.keyCommands().pTtl(bytesRedisKey(id)) ?: -1L
        c.stringCommands().set(bytesRedisKey(id), v)
        if (pttl > 0) c.keyCommands().pExpire(bytesRedisKey(id), maxOf(pttl, 30_000L))
    }

    private fun deleteKey(id: Long = s) = redis.connectionFactory!!.connection.use { it.keyCommands().del(bytesRedisKey(id)) }

    protected val storedGzip: Boolean get() = storedEncoding == "gzip"

    /** 2KB를 넘는 맵(identity · 압축 켬도 gzip 여부가 정해지게) — 넷 중 하나는 HELD. 반환 = AVAILABLE 좌석(앱 밖 쓰기 대상) */
    protected fun bigMap(n: Int = 40): List<Long> = (1..n).mapNotNull { i -> if (i % 4 == 1) { seat(SeatStatus.HELD); null } else seat() }

    /** 무결성 칸 밖 머리의 영숫자 칸 자리 */
    private fun headFields(codec: BytesValueCodec): List<IntRange> =
        Regex("[0-9A-Za-z]+").findAll(codec.head).map { it.range }
            .filter { r -> r.last < codec.integrityRange.first || r.first > codec.integrityRange.last }.toList()

    /** 값 = 머리 글자열(ISO-8859-1) + 본문 바이트 — 머리만 바꾼 값 */
    private fun withHead(value: ByteArray, oldHead: String, newHead: String): ByteArray {
        assertEquals(oldHead.length, newHead.length, "자기 점검 — 머리 길이는 그대로(한 글자 바꿈)")
        return newHead.toByteArray(Charsets.ISO_8859_1) + value.copyOfRange(oldHead.length, value.size)
    }

    /** 한 GET의 결과 — 기대와 다르면 그 까닭(여럿을 모아 한 번에 보고) */
    private fun checkCorruptGet(gzipReq: Boolean, expected: ByteArray, why: String): String? {
        val get0 = redisFailures("get")
        val db0 = requests("db")
        val c0 = requests("cache")
        val problems = mutableListOf<String>()
        runCatching { assertGet(gzipReq, "$why → DB로 200 · objects와 바이트 같음(§3)", expected = expected) }
            .onFailure { problems += "응답: ${it.message?.take(400)}" }
        if (redisFailures("get") != get0 + 1) problems += "$M19_REDIS_FAILURES{op=get} 기대 +1 · 실제 +${redisFailures("get") - get0}"
        if (requests("db") != db0 + 1) problems += "source=db 기대 +1 · 실제 +${requests("db") - db0}"
        if (requests("cache") != c0) problems += "source=cache 기대 +0 · 실제 +${requests("cache") - c0}"
        return problems.takeIf { it.isNotEmpty() }?.joinToString(" / ")
    }

    /**
     * 머리의 영숫자 칸(무결성 칸 밖)마다: 키 비움 → 두 형태로 적재(source=cache) → 값 형식을 알아냄 → 앱 밖 쓰기로 DB만 바꿈
     * → 그 칸의 끝 글자 하나를 같은 글자 집합의 다른 글자로 바꾼 값(무결성 칸은 그대로)을 넣음
     * → GET(gzip · plain 번갈아): 200 · 지금 DB의 objects 바이트 · failures{op=get} +1 · source=db +1 · cache +0.
     * 칸마다 결과를 모아, 어긋난 칸을 모두 보인 뒤 실패한다.
     */
    @Test
    fun `§3 머리 칸 무결성 — 무결성 칸 밖 머리의 영숫자 칸마다 한 글자를 바꾼 값(무결성 칸 그대로) → 손상 · failures get +1 · DB로 200(objects와 바이트 같음)`() {
        val free = bigMap(4 * 40)
        val probe = run {
            val o = primeBoth(why = "형식 알아내기 · 적재")
            BytesValueCodec.discover(readRaw(), storedGzip, o)
        }
        val fields = headFields(probe)
        assertTrue(fields.isNotEmpty(), "시험 가정 — 무결성 칸 밖 머리에 영숫자 칸이 있다(${probe.description})")
        assertTrue(free.size >= fields.size, "자기 점검 — 칸마다 바꿀 AVAILABLE 좌석이 있다(${free.size} ≥ ${fields.size})")

        val bad = mutableListOf<String>()
        fields.indices.forEach { n ->
            val gzipReq = n % 2 == 0
            deleteKey()
            val o1 = primeBoth(why = "칸 ${n + 1} 적재")
            val v = readRaw()
            val codec = BytesValueCodec.discover(v, storedGzip, o1)
            val now = headFields(codec)
            assertEquals(fields.size, now.size, "자기 점검 — 다시 적재한 값의 머리 칸 수가 같다: '${probe.head}' · '${codec.head}'")
            val field = now[n]
            val i = field.last
            val oldChar = codec.head[i]
            val newHead = replaceAt(codec.head, i, otherChar(oldChar))
            val label = "칸 '${codec.head.substring(field)}' @${field.first}..${field.last} → '${newHead.substring(field)}'"

            jdbcTemplate.update("UPDATE product_seat SET status = 'RESERVED' WHERE id = ?", free[n])
            val o2 = objectsBody(why = "$label · 쓰기 뒤")
            assertFalse(o1.contentEquals(o2), "자기 점검 — 캐시와 DB가 갈렸다")

            val corrupted = withHead(v, codec.head, newHead)
            assertFalse(corrupted.contentEquals(v), "자기 점검 — 값을 바꿨다")
            writeRaw(corrupted)
            checkCorruptGet(gzipReq, o2, "$label · ${if (gzipReq) "gzip" else "plain"} 요청")?.let { bad += "$label: $it" }
            runCatching { assertGet(!gzipReq, "$label · 그 뒤 다른 형태 요청도 지금 DB 바이트", expected = o2) }
                .onFailure { bad += "$label(그 뒤 다른 형태): ${it.message?.take(300)}" }
        }
        if (bad.isNotEmpty()) {
            fail(
                "머리 칸 한 글자가 바뀐 값은 손상이어야 한다(§3 · 2026-11-23 — 무결성 검사는 머리 칸도 덮는다). 값 형식: ${probe.description} · 머리 '${probe.head}'\n" +
                    "어긋난 칸 ${bad.size}/${fields.size}:\n  " + bad.joinToString("\n  "),
            )
        }
    }

    /**
     * 시각 칸을 한 글자 바꿔 미래로 → 좌석을 바꿈 → 시계를 TTL 넘게 진행 → GET: 지금 DB 맵(TTL이 지난 옛 맵이 나가지 않음 — 1단계 S3)
     * · failures{op=get} +1 · source=db. 그 뒤 다른 형태 요청도 지금 DB 바이트.
     */
    @Test
    fun `§3 머리 칸 무결성 — 시각 칸을 한 글자 바꿔 미래로 · 좌석 바꿈 · TTL 넘게 진행 → 옛 맵이 나가지 않음 · 손상 · failures get +1 · DB로 200(gzip · plain)`() {
        val free = bigMap()
        listOf(true, false).forEachIndexed { round, gzipReq ->
            val form = if (gzipReq) "gzip" else "plain"
            deleteKey()
            val loadedAt = clock.instant()
            val o1 = primeBoth(why = "시각 칸 · $form 적재")
            val v = readRaw()
            val codec = BytesValueCodec.discover(v, storedGzip, o1)
            val (field, repr) = findTimeField(codec.head, loadedAt)
            assertTrue(
                field.last < codec.integrityRange.first || field.first > codec.integrityRange.last,
                "시험 가정 — 시각 칸이 무결성 칸 밖이다(${codec.description})",
            )
            val (newHead, future) = futureTimeHead(codec.head, field, repr, loadedAt)
            val label = "시각 칸 '${codec.head.substring(field)}'(${repr.name}) → '${newHead.substring(field)}'($future)"
            writeRaw(withHead(v, codec.head, newHead))

            jdbcTemplate.update("UPDATE product_seat SET status = 'RESERVED' WHERE id = ?", free[2 + round * 4])
            val o2 = objectsBody(why = "$label · 쓰기 뒤")
            assertFalse(o1.contentEquals(o2), "자기 점검 — 캐시와 DB가 갈렸다")
            clock.advance(DEFAULT_SEAT_MAP_TTL.multipliedBy(3)) // 적재(읽기 시작)부터 TTL × 3

            val get0 = redisFailures("get")
            val db0 = requests("db")
            val c0 = requests("cache")
            assertGet(gzipReq, "$label · TTL × 3 뒤 $form 요청 → 지금 DB 맵(TTL이 지난 옛 맵을 내지 않는다 — 1단계 S3 · §3)", expected = o2)
            assertEquals(get0 + 1, redisFailures("get"), "$label · $form — 머리 칸(시각) 한 글자가 바뀐 값은 손상 → $M19_REDIS_FAILURES{op=get} +1(§3 · 2026-11-23)")
            assertEquals(db0 + 1, requests("db"), "$label · $form — DB에서 답했다(source=db)")
            assertEquals(c0, requests("cache"), "$label · $form — 손상 값을 캐시 적중으로 세지 않는다")
            assertGet(!gzipReq, "$label · 그 뒤 다른 형태 요청도 지금 DB 바이트", expected = o2)
        }
    }
}

/** redis × bytes(기본 gzip) × 응답 압축 끔 — Adr019BytesRedisCompressionOffTest와 같은 설정(컨텍스트 공유). */
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        B_SCHED_OFF, B_COMP_SCHED_OFF, PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF, PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT,
        PIN_FLYWAY_BASE, P19_REDIS, F_BYTES, COMPRESSION_OFF,
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class, RedisTestcontainersConfiguration::class)
class Adr019BytesRedisHeadIntegrityGzipTest : Adr019BytesRedisHeadIntegrityBase()

/** redis × bytes × identity를 담음 × 응답 압축 끔 — Adr019BytesRedisIdentityCompressionOffTest와 같은 설정(컨텍스트 공유). */
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        B_SCHED_OFF, B_COMP_SCHED_OFF, PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF, PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT,
        PIN_FLYWAY_BASE, P19_REDIS, F_BYTES, E_IDENTITY, COMPRESSION_OFF,
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class, RedisTestcontainersConfiguration::class)
class Adr019BytesRedisHeadIntegrityIdentityTest : Adr019BytesRedisHeadIntegrityBase()

// ── §3 본문 크기 상한(identity — 담긴 JSON) ────────────────────────────────────────────────────────────

/** 담긴 JSON 크기 — 1만 석 맵(좌석당 70바이트 안팎 · 1MB 안쪽)의 100배 이상, 시험 힙(2g)을 해치지 않게 100MB 이하 */
private const val HUGE_IDENTITY_BYTES: Int = 96 * 1024 * 1024

/** objects 응답과 같은 꼴의 좌석 원소 하나(필드 5개 · 빈칸 없음) — 꼴이 같은지는 [hugeSeatJson]이 실제 objects 응답으로 먼저 본다 */
private fun seatElement(seatId: Long, section: String, rowNo: Int, seatNo: Int, available: Boolean): String =
    """{"seatId":$seatId,"section":"$section","rowNo":$rowNo,"seatNo":$seatNo,"available":$available}"""

/**
 * [minBytes] 이상인 정상 모양 좌석 JSON 배열(seatId 1부터 오름차순 · 중복 없음).
 * 먼저 [sample](실제 objects 응답)의 원소를 [seatElement]로 다시 써서 바이트 그대로 같은지 본다(꼴이 같다는 자기 점검).
 */
private fun hugeSeatJson(sample: ByteArray, om: com.fasterxml.jackson.databind.ObjectMapper, minBytes: Int): ByteArray {
    val tree = om.readTree(sample) as ArrayNode
    val again = tree.joinToString(",", "[", "]") {
        seatElement(it["seatId"].asLong(), it["section"].asText(), it["rowNo"].asInt(), it["seatNo"].asInt(), it["available"].asBoolean())
    }.toByteArray(Charsets.UTF_8)
    assertTrue(again.contentEquals(sample), "자기 점검 — 이 시험의 좌석 원소 꼴이 objects 응답과 같은 바이트를 만든다")

    val out = ByteArrayOutputStream(minBytes + (1 shl 16))
    out.write('['.code)
    var id = 1L
    while (out.size() < minBytes) {
        if (id > 1) out.write(','.code)
        out.write(seatElement(id, "A", 1 + (id / 1000).toInt(), (id % 1000).toInt() + 1, id % 3 != 0L).toByteArray(Charsets.UTF_8))
        id++
    }
    out.write(']'.code)
    return out.toByteArray()
}

/**
 * redis × bytes × identity — 담긴 JSON이 크기 상한(1만 석 맵의 수십 배)을 넘는 값.
 * Redis에서 큰 값을 받는 데 걸리는 시간이 명령 제한 시간(기본 200ms)에 걸려 '제한 시간 실패'로 손상과 같은 결과가 나오지 않게
 * 이 컨텍스트만 명령 제한 시간을 30초로 둔다(그래야 failures +1이 크기 판정에서 온 것으로 읽힌다).
 */
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        B_SCHED_OFF, B_COMP_SCHED_OFF, PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF, PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT,
        PIN_FLYWAY_BASE, P19_REDIS, F_BYTES, E_IDENTITY, COMPRESSION_OFF, "seat.seat-map.redis-timeout=30s",
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class, RedisTestcontainersConfiguration::class)
class Adr019BytesRedisIdentitySizeLimitTest : Adr019BytesBase() {

    @Autowired lateinit var redis: StringRedisTemplate

    @BeforeEach
    fun flushRedisForSize() {
        redis.connectionFactory!!.connection.use { it.serverCommands().flushDb() }
    }

    private fun readRaw(): ByteArray = redis.connectionFactory!!.connection.use { c ->
        assertEquals(DataType.STRING, c.keyCommands().type(bytesRedisKey(s)), "시험 가정 — seatmap-bytes:$s 값이 문자열(바이트열) 키다")
        assertNotNull(c.stringCommands().get(bytesRedisKey(s)), "적재 뒤 seatmap-bytes:$s 값이 있다")
    }

    private fun writeRaw(v: ByteArray) = redis.connectionFactory!!.connection.use { c ->
        val pttl = c.keyCommands().pTtl(bytesRedisKey(s)) ?: -1L
        c.stringCommands().set(bytesRedisKey(s), v)
        if (pttl > 0) c.keyCommands().pExpire(bytesRedisKey(s), maxOf(pttl, 30_000L))
    }

    @Test
    fun `§3 본문 크기 상한(identity) — 1만 석 맵의 수십 배를 넘는 정상 모양 좌석 JSON(길이 · 무결성 칸 맞춤) → 손상 · failures get +1 · DB로 200(objects와 바이트 같음)`() {
        assertEquals("identity", storedEncoding, "자기 점검 — identity를 담는 컨텍스트")
        val ids = (1..40).map { i -> if (i % 4 == 1) seat(SeatStatus.HELD) else seat() }
        val o1 = primeBoth(why = "적재")
        val v = readRaw()
        val codec = BytesValueCodec.discover(v, false, o1)

        // 정상 크기 값은 이 컨텍스트(제한 시간 30초)에서도 적중한다 — 아래 실패가 설정 차이에서 오지 않았음을 먼저 본다
        val c0 = requests("cache")
        assertGet(false, "정상 값 적중(plain)", expected = o1)
        assertEquals(c0 + 1, requests("cache"), "정상 크기 값은 적중(source=cache)")

        jdbcTemplate.update("UPDATE product_seat SET status = 'RESERVED' WHERE id = ?", ids[2])
        val o2 = objectsBody(why = "쓰기 뒤")
        assertFalse(o1.contentEquals(o2), "자기 점검 — 캐시와 DB가 갈렸다")

        val hugeSize = run {
            val huge = hugeSeatJson(o1, objectMapper, HUGE_IDENTITY_BYTES)
            assertTrue(huge.size >= o1.size * 100, "자기 점검 — 담을 JSON(${huge.size}B)이 1만 석 맵의 수십 배를 넘는다")
            val bad = codec.encode(huge, huge)
                ?: fail("시험 가정 실패 — 큰 JSON의 길이 · 무결성 칸을 하나로 정해 다시 계산하지 못했다(${codec.description})")
            writeRaw(bad)
            huge.size
        } // 큰 배열은 여기서 놓는다(GET 동안 시험 쪽이 들고 있지 않게)
        assertTrue(
            redis.connectionFactory!!.connection.use { it.stringCommands().strLen(bytesRedisKey(s)) }!! > hugeSize,
            "자기 점검 — 큰 값을 Redis에 넣었다(머리 + 본문 ${hugeSize}B)",
        )

        val get0 = redisFailures("get")
        val db0 = requests("db")
        val c1 = requests("cache")
        assertGet(false, "큰 JSON 값(${hugeSize}B · 길이 · 무결성 맞음) · plain 요청 → DB로 200 · objects와 바이트 같음(§3 크기 상한)", expected = o2)
        assertEquals(get0 + 1, redisFailures("get"), "본문(identity = 담긴 JSON)이 크기 상한을 넘는 값은 손상 → $M19_REDIS_FAILURES{op=get} +1(§3 · 명세 M9)")
        assertEquals(db0 + 1, requests("db"), "DB에서 답했다(source=db)")
        assertEquals(c1, requests("cache"), "크기 상한을 넘는 값을 캐시 적중으로 세지 않는다")
        assertGet(true, "그 뒤 gzip 요청도 지금 DB 바이트", expected = o2)
    }
}
