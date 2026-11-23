package com.jun.labs.seatreservation.adr019bytes

import com.fasterxml.jackson.databind.ObjectMapper
import com.fasterxml.jackson.databind.node.ArrayNode
import com.fasterxml.jackson.databind.node.ObjectNode
import com.jun.labs.seatreservation.RedisTestcontainersConfiguration
import com.jun.labs.seatreservation.TestcontainersConfiguration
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
import java.security.MessageDigest
import java.util.Base64
import java.util.zip.Adler32
import java.util.zip.CRC32
import java.util.zip.GZIPOutputStream
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertTrue
import kotlin.test.fail

/*
 * test-contract-bytes §3 첫 줄(2026-11-23) — Redis bytes 값의 '손상'은 칸 형식 · 길이 · 무결성만이 아니라 본문 내용도 본다.
 * 본문(gzip이면 한 번 푼 것)이 §2의 응답 JSON(필드 5개 · seatId 오름차순 · 중복 없음 · objects와 같은 직렬화 바이트)이 아니면
 * 칸 형식 · 길이 · 무결성이 맞아도 캐시 적중으로 쓰지 않고 redis.failures{op=get} +1 · DB로 200 · 본문은 objects 기준 응답과 같다.
 * 같은 검사는 정상 값을 막지 않는다(정상 값의 적중은 계속 적중).
 *
 * 값 형식은 구현 세부라 시험이 정하지 않는다 — 적재된 값을 Redis에서 읽어 [BytesValueCodec]이 본문 · 길이 칸 · 무결성 칸을 찾아내고,
 * 찾아낸 형식으로 원래 값을 바이트 그대로 다시 만들 수 있을 때만(자기 점검) 그 형식으로 '내용만 틀린' 값을 만든다.
 * 형식을 알아내지 못하면 건너뛰지 않고 실패한다(이 시험이 아무것도 보지 못한 채 통과하지 않게).
 */

/** 온전한 gzip — [salt]는 gzip 머리의 OS 칸(풀린 내용과 무관)에 넣어, 같은 내용으로 담은 바이트만 다른 gzip을 만든다 */
private fun gzipOf(b: ByteArray, salt: Int = 0): ByteArray =
    ByteArrayOutputStream().also { o -> GZIPOutputStream(o).use { it.write(b) } }.toByteArray().also { if (salt != 0) it[9] = salt.toByte() }

private fun hex(b: ByteArray): String = b.joinToString("") { "%02x".format(it) }

/** 본문이 값 안에 놓이는 모양 — 원시 바이트 · base64 글자 */
private enum class BodyRepr { RAW, BASE64 }

/** 길이 · 무결성 칸이 무엇에 대한 것인가 — 담은 바이트(gzip이면 gzip 바이트) · 값 안의 본문 표현 · 한 번 푼 JSON */
private enum class Basis { STORED, REPR, JSON }

private class IntegrityKind(val name: String, val compute: (ByteArray) -> String)

private fun crc32(b: ByteArray): Long = CRC32().also { it.update(b) }.value
private fun adler32(b: ByteArray): Long = Adler32().also { it.update(b) }.value
private fun digestHex(alg: String, b: ByteArray): String = hex(MessageDigest.getInstance(alg).digest(b))

private val INTEGRITY_KINDS = listOf(
    IntegrityKind("crc32-hex8") { "%08x".format(crc32(it)) },
    IntegrityKind("crc32-hex") { java.lang.Long.toHexString(crc32(it)) },
    IntegrityKind("crc32-dec") { crc32(it).toString() },
    IntegrityKind("adler32-hex8") { "%08x".format(adler32(it)) },
    IntegrityKind("adler32-dec") { adler32(it).toString() },
    IntegrityKind("md5-hex") { digestHex("MD5", it) },
    IntegrityKind("sha1-hex") { digestHex("SHA-1", it) },
    IntegrityKind("sha256-hex") { digestHex("SHA-256", it) },
)

/**
 * Redis에서 읽은 bytes 값 하나에서 알아낸 형식 — 머리(본문 앞) · 본문 표현 · 길이 칸 · 무결성 칸.
 * [encode]는 새 '담은 바이트'(gzip이면 gzip 바이트, identity면 JSON 바이트)로 머리의 길이 · 무결성 칸을 다시 계산해 넣은 값을 만든다.
 */
private class BytesValueCodec(
    private val head: String,
    private val repr: BodyRepr,
    private val lengthRange: IntRange,
    private val lengthBases: List<Basis>,
    private val integrityRange: IntRange,
    private val integrityRules: List<Pair<Basis, IntegrityKind>>,
    private val upperHex: Boolean,
    val storedGzip: Boolean,
    val json: ByteArray,
    val description: String,
) {
    /**
     * 원래 값에서 같은 칸을 만든 규칙이 여럿이면(예: crc32를 0으로 채운 hex · 채우지 않은 hex) 새 값에서도 모두 같은 칸을 만들 때만 쓴다 —
     * 갈리면 어느 것이 앱의 형식인지 알 수 없어 null(호출 쪽이 내용과 무관한 자리를 바꿔 다시 만든다).
     */
    fun encode(stored: ByteArray, jsonForBasis: ByteArray = json): ByteArray? {
        val reprBytes = when (repr) {
            BodyRepr.RAW -> stored
            BodyRepr.BASE64 -> Base64.getEncoder().encode(stored)
        }
        fun basis(b: Basis) = when (b) { Basis.STORED -> stored; Basis.REPR -> reprBytes; Basis.JSON -> jsonForBasis }
        val len = lengthBases.map { basis(it).size.toString() }.distinct().singleOrNull() ?: return null
        val integrity = integrityRules.map { (b, k) -> k.compute(basis(b)).lowercase() }.distinct().singleOrNull()
            ?.let { if (upperHex) it.uppercase() else it } ?: return null
        // 뒤쪽 칸부터 바꿔 앞 칸의 자리가 밀리지 않게
        val edits = listOf(lengthRange to len, integrityRange to integrity).sortedByDescending { it.first.first }
        val sb = StringBuilder(head)
        edits.forEach { (r, v) -> sb.replace(r.first, r.last + 1, v) }
        return sb.toString().toByteArray(Charsets.ISO_8859_1) + reprBytes
    }

    companion object {
        /** [value] = 적재 직후 Redis 값 · [storedGzip] = 이 컨텍스트가 gzip을 담는가 · [expectedJson] = 그때의 objects 응답 바이트 */
        fun discover(value: ByteArray, storedGzip: Boolean, expectedJson: ByteArray): BytesValueCodec {
            val text = String(value, Charsets.ISO_8859_1)
            fun bad(msg: String): Nothing =
                fail("시험 가정 실패 — bytes 값 형식을 알아내지 못했다($msg). 값(${value.size}B) = ${text.take(200)}… · hex=${hex(value).take(160)}…")

            // 1) 본문 찾기 — 본문은 값의 끝까지라고 본다(자기 점검이 이를 확인한다)
            val candidates = mutableListOf<Triple<Int, BodyRepr, ByteArray>>() // (본문 시작, 표현, 담은 바이트)
            if (storedGzip) {
                (0 until value.size - 1).firstOrNull { value[it] == 0x1f.toByte() && value[it + 1] == 0x8b.toByte() }
                    ?.let { candidates += Triple(it, BodyRepr.RAW, value.copyOfRange(it, value.size)) }
                text.indexOf("H4sI").takeIf { it >= 0 }?.let { i ->
                    runCatching { Base64.getDecoder().decode(text.substring(i)) }.getOrNull()?.let { candidates += Triple(i, BodyRepr.BASE64, it) }
                }
            } else {
                val i = value.indexOfFirst { it == '['.code.toByte() }
                if (i >= 0) candidates += Triple(i, BodyRepr.RAW, value.copyOfRange(i, value.size))
                text.indexOf("W3s").takeIf { it >= 0 }?.let { j ->
                    runCatching { Base64.getDecoder().decode(text.substring(j)) }.getOrNull()?.let { candidates += Triple(j, BodyRepr.BASE64, it) }
                }
            }
            val (start, repr, stored) = candidates.firstOrNull { (_, _, st) ->
                val j = if (storedGzip) runCatching { gunzip(st) }.getOrNull() else st
                j != null && j.contentEquals(expectedJson)
            } ?: bad("본문(gzip이면 한 번 푼 것)이 objects 응답과 같은 자리를 찾지 못함 — 후보 ${candidates.map { it.first to it.second }}")
            val json = if (storedGzip) gunzip(stored) else stored
            val reprBytes = value.copyOfRange(start, value.size)
            val head = text.substring(0, start)

            // 2) 머리의 영숫자 칸 — 길이 칸 · 무결성 칸 후보
            val tokens = Regex("[0-9A-Za-z]+").findAll(head).toList()
            fun basisBytes(b: Basis) = when (b) { Basis.STORED -> stored; Basis.REPR -> reprBytes; Basis.JSON -> json }

            val lengthHits = tokens.flatMap { t -> Basis.entries.filter { t.value == basisBytes(it).size.toString() }.map { t to it } }
            val lengthToken = lengthHits.map { it.first.range }.distinct().singleOrNull()
                ?: bad("길이 칸이 하나로 정해지지 않음 — 일치 ${lengthHits.map { it.first.value to it.second }}")
            val lengthBases = lengthHits.filter { it.first.range == lengthToken }.map { it.second }

            val integrityHits = tokens.filter { it.range != lengthToken }.flatMap { t ->
                Basis.entries.flatMap { b ->
                    INTEGRITY_KINDS.filter { k -> k.compute(basisBytes(b)).equals(t.value, ignoreCase = true) }.map { k -> Triple(t, b, k) }
                }
            }
            val integrityToken = integrityHits.map { it.first.range }.distinct().singleOrNull()
                ?: bad("무결성 칸이 하나로 정해지지 않음 — 일치 ${integrityHits.map { Triple(it.first.value, it.second, it.third.name) }}")
            val iTok = integrityHits.first { it.first.range == integrityToken }.first
            val integrityRules = integrityHits.filter { it.first.range == integrityToken }.map { it.second to it.third }
            val upper = iTok.value.any { it in 'A'..'F' }

            val codec = BytesValueCodec(
                head, repr, lengthToken, lengthBases, integrityToken, integrityRules, upper, storedGzip, json,
                "본문 ${repr.name}(${if (storedGzip) "gzip" else "identity"}) @$start · 길이 칸 '${head.substring(lengthToken)}'(${lengthBases.joinToString("|")})" +
                    " · 무결성 칸 '${iTok.value}'(${integrityRules.joinToString("|") { "${it.second.name}/${it.first.name}" }})",
            )
            // 3) 자기 점검 — 알아낸 형식으로 원래 값을 바이트 그대로 다시 만든다
            val again = codec.encode(stored)
            if (again == null || !again.contentEquals(value)) {
                bad("알아낸 형식(${codec.description})으로 원래 값을 다시 만들지 못함: ${again?.let { String(it, Charsets.ISO_8859_1).take(200) }}")
            }
            return codec
        }
    }
}

/**
 * 내용만 틀린 본문 하나 — [make](json = 담긴 JSON(그때의 objects 응답), gzip = gzip을 담는가, salt) → (담을 바이트, 길이 · 무결성이 볼 JSON).
 * [salt]는 같은 종류의 손상을 다른 바이트로 만들 때 쓴다(내용이 틀린 방식은 그대로 — 원소 자리 · 쓰레기 글자 · gzip 머리 OS 칸).
 */
internal class ContentCorruption(val name: String, val make: (json: ByteArray, gzip: Boolean, om: ObjectMapper, salt: Int) -> Pair<ByteArray, ByteArray>)

/** JSON 바이트를 바꾸고 담는 형태로 싼다(gzip이면 온전한 gzip으로) */
private fun jsonEdit(name: String, edit: (ByteArray, ObjectMapper, Int) -> ByteArray) =
    ContentCorruption(name) { j, gz, om, salt -> val e = edit(j, om, salt); (if (gz) gzipOf(e, salt) else e) to e }

/** 트리로 고친 뒤 objects와 같은 꼴(빈칸 없는 직렬화)로 다시 쓴다 — 고치지 않은 트리가 원래 바이트와 같은지 먼저 본다 */
private fun treeEdit(name: String, edit: (ArrayNode, Int) -> Unit) = jsonEdit(name) { j, om, salt ->
    val tree = om.readTree(j) as ArrayNode
    assertTrue(om.writeValueAsBytes(tree).contentEquals(j), "자기 점검 — 이 시험의 직렬화가 objects 응답과 같은 바이트를 만든다")
    assertTrue(tree.size() > salt + 1, "자기 점검 — 맵에 원소가 충분하다")
    edit(tree, salt)
    om.writeValueAsBytes(tree)
}

/** [nth]번째(0부터) [from]을 [to]로 */
private fun replaceNth(j: ByteArray, from: String, to: String, nth: Int): ByteArray {
    val s = String(j, Charsets.UTF_8)
    var at = -1
    repeat(nth + 1) { at = s.indexOf(from, at + 1); assertTrue(at >= 0, "자기 점검 — 본문에 '$from'이 ${nth + 1}번 이상 있다") }
    return (s.substring(0, at) + to + s.substring(at + from.length)).toByteArray(Charsets.UTF_8)
}

/** 두 형태 공통의 '내용만 틀린' 본문(§3 첫 줄 — JSON 아님 · 필드 · 순서 · 중복 · 직렬화 바이트 · 뒤 쓰레기) */
private val COMMON_CORRUPTIONS = listOf(
    jsonEdit("JSON 아님") { _, _, salt -> "this is not a seat map json #$salt".toByteArray() },
    jsonEdit("필드 이름이 틀림(section → sector)") { j, _, salt -> replaceNth(j, "\"section\":", "\"sector\":", salt) },
    treeEdit("필드가 빠짐(rowNo 없음 · 넷)") { a, salt -> (a[salt] as ObjectNode).remove("rowNo") },
    treeEdit("필드가 더 있음(여섯)") { a, salt -> (a[salt] as ObjectNode).put("extra", salt) },
    treeEdit("필드 값의 타입이 틀림(available이 문자열)") { a, salt -> (a[salt] as ObjectNode).put("available", "true") },
    treeEdit("seatId 순서가 틀림(이웃 두 원소 맞바꿈)") { a, salt -> val x = a[salt]; a.set(salt, a[salt + 1]); a.set(salt + 1, x) },
    treeEdit("seatId 중복(한 원소가 두 번)") { a, salt -> a.insert(salt + 1, a[salt].deepCopy()) },
    jsonEdit("직렬화 바이트가 다름(원소 안 공백)") { j, _, salt -> replaceNth(j, "\"seatId\":", "\"seatId\": ", salt) },
    jsonEdit("직렬화 바이트가 다름(끝 줄바꿈)") { j, _, salt -> j + "\n".repeat(salt + 1).toByteArray() },
    jsonEdit("정상 JSON 뒤 쓰레기") { j, _, salt -> j + "garbage$salt".toByteArray() },
)

/** gzip을 담는 형태에만 있는 '내용' 손상 — 담은 gzip 바이트 자체는 길이 · 무결성 칸과 맞게 다시 계산한다 */
private val GZIP_CORRUPTIONS = listOf(
    ContentCorruption("gzip이 끝까지 풀리지 않음(deflate 끝 · 꼬리 없음)") { j, _, _, salt -> val g = gzipOf(j, salt); g.copyOf(g.size - 12) to j },
    ContentCorruption("gzip 꼬리 검사 실패(꼬리 CRC32 바꿈)") { j, _, _, salt ->
        val g = gzipOf(j, salt); val i = g.size - 8; g.copyOf().also { it[i] = (it[i].toInt() xor 0xff).toByte() } to j
    },
    ContentCorruption("gzip 꼬리 검사 실패(꼬리 길이 ISIZE 바꿈)") { j, _, _, salt ->
        val g = gzipOf(j, salt); val i = g.size - 4; g.copyOf().also { it[i] = (it[i].toInt() xor 0x01).toByte() } to j
    },
    ContentCorruption("한 번 풀면 JSON이 아님(gzip 두 겹)") { j, _, _, salt -> gzipOf(gzipOf(j), salt) to j },
)

/** redis × bytes — 본문 내용 손상. 시험마다 Redis를 비운다(1단계 시험과 같게). */
abstract class Adr019BytesRedisContentBase : Adr019BytesBase() {

    @Autowired lateinit var redis: StringRedisTemplate

    @BeforeEach
    fun flushRedisForContent() {
        redis.connectionFactory!!.connection.use { it.serverCommands().flushDb() }
    }

    private fun readRaw(): ByteArray = redis.connectionFactory!!.connection.use { c ->
        val type = c.keyCommands().type(bytesRedisKey(s))
        assertEquals(DataType.STRING, type, "시험 가정 — seatmap-bytes:$s 값이 문자열(바이트열) 키다 — 아니면 이 손상 방식을 쓸 수 없다(건너뛰지 않고 실패)")
        assertNotNull(c.stringCommands().get(bytesRedisKey(s)), "적재 뒤 seatmap-bytes:$s 값이 있다")
    }

    /** 값만 바꾼다 — Redis 자체 만료가 있었으면 30초 이상으로(실제 시간으로 키가 사라져 '없는 값'을 읽지 않게 · 수명 판정은 앱 Clock) */
    private fun writeRaw(v: ByteArray) = redis.connectionFactory!!.connection.use { c ->
        val pttl = c.keyCommands().pTtl(bytesRedisKey(s)) ?: -1L
        c.stringCommands().set(bytesRedisKey(s), v)
        if (pttl > 0) c.keyCommands().pExpire(bytesRedisKey(s), maxOf(pttl, 30_000L))
    }

    private val storedGzip: Boolean get() = storedEncoding == "gzip"

    /** 2KB를 넘는 맵(identity · 압축 켬도 gzip 여부가 정해지게) — 넷 중 하나는 HELD */
    private fun bigMap(): List<Long> = (1..40).map { i -> if (i % 4 == 1) seat(SeatStatus.HELD) else seat() }

    /**
     * 요청 형태(gzip · plain)마다: 두 형태로 캐시에 올림(source=cache) → 값 형식을 알아냄 → 앱 밖 쓰기로 DB만 바꿈
     * → 본문 내용만 [c]로 틀리고 길이 · 무결성 칸은 맞춘 값을 넣음 → GET: 200 · 지금 DB의 objects 바이트 · failures{op=get} +1 · source=db +1 · cache +0.
     */
    internal fun contentCorruptionGoesToDb(c: ContentCorruption) {
        val ids = bigMap()
        listOf(true, false).forEachIndexed { round, gzipReq ->
            val form = if (gzipReq) "gzip" else "plain"
            val why = "${c.name} · $form 요청"
            val o1 = primeBoth(why = "$why · 적재")
            val codec = BytesValueCodec.discover(readRaw(), storedGzip, o1)

            jdbcTemplate.update("UPDATE product_seat SET status = 'RESERVED' WHERE id = ?", ids[2 + round * 4]) // AVAILABLE 좌석
            val o2 = objectsBody(why = "$why · 쓰기 뒤")
            assertFalse(o1.contentEquals(o2), "자기 점검 — 캐시와 DB가 갈렸다")

            val bad = (0 until 16).firstNotNullOfOrNull { salt ->
                val (stored, jsonBasis) = c.make(o1, storedGzip, objectMapper, salt)
                codec.encode(stored, jsonBasis)
            } ?: fail("시험 가정 실패 — 길이 · 무결성 칸을 하나로 정해 다시 계산하지 못했다(${codec.description})")
            assertFalse(bad.contentEquals(readRaw()), "자기 점검 — 값을 바꿨다")
            writeRaw(bad)

            val get0 = redisFailures("get")
            val db0 = requests("db")
            val c0 = requests("cache")
            assertGet(gzipReq, "$why — 내용이 틀린 값(칸 형식 · 길이 · 무결성은 맞음 — ${codec.description}) → DB로 200 · objects와 바이트 같음(§3)", expected = o2)
            assertEquals(get0 + 1, redisFailures("get"), "$why — 본문 내용이 §2 응답 JSON이 아닌 값은 손상 → $M19_REDIS_FAILURES{op=get} +1(§3 · 2026-11-23)")
            assertEquals(db0 + 1, requests("db"), "$why — DB에서 답했다(source=db)")
            assertEquals(c0, requests("cache"), "$why — 내용이 틀린 값을 캐시 적중으로 세지 않는다(§3)")
            assertGet(!gzipReq, "$why — 그 뒤 다른 형태 요청도 지금 DB 바이트", expected = o2)
        }
    }

    @Test
    fun `§3 내용 손상 — 본문이 JSON이 아님(길이 · 무결성은 맞음) → 캐시로 쓰지 않음 · failures get +1 · DB로 200(gzip · plain)`() =
        contentCorruptionGoesToDb(COMMON_CORRUPTIONS[0])

    @Test
    fun `§3 내용 손상 — 필드 이름이 틀림 → 캐시로 쓰지 않음 · failures get +1 · DB로 200(gzip · plain)`() =
        contentCorruptionGoesToDb(COMMON_CORRUPTIONS[1])

    @Test
    fun `§3 내용 손상 — 필드가 빠짐(넷) → 캐시로 쓰지 않음 · failures get +1 · DB로 200(gzip · plain)`() =
        contentCorruptionGoesToDb(COMMON_CORRUPTIONS[2])

    @Test
    fun `§3 내용 손상 — 필드가 더 있음(여섯) → 캐시로 쓰지 않음 · failures get +1 · DB로 200(gzip · plain)`() =
        contentCorruptionGoesToDb(COMMON_CORRUPTIONS[3])

    @Test
    fun `§3 내용 손상 — 필드 값 타입이 틀림(available 문자열) → 캐시로 쓰지 않음 · failures get +1 · DB로 200(gzip · plain)`() =
        contentCorruptionGoesToDb(COMMON_CORRUPTIONS[4])

    @Test
    fun `§3 내용 손상 — seatId 순서가 틀림 → 캐시로 쓰지 않음 · failures get +1 · DB로 200(gzip · plain)`() =
        contentCorruptionGoesToDb(COMMON_CORRUPTIONS[5])

    @Test
    fun `§3 내용 손상 — seatId 중복 → 캐시로 쓰지 않음 · failures get +1 · DB로 200(gzip · plain)`() =
        contentCorruptionGoesToDb(COMMON_CORRUPTIONS[6])

    @Test
    fun `§3 내용 손상 — objects와 직렬화 바이트가 다름(원소 안 공백) → 캐시로 쓰지 않음 · failures get +1 · DB로 200(gzip · plain)`() =
        contentCorruptionGoesToDb(COMMON_CORRUPTIONS[7])

    @Test
    fun `§3 내용 손상 — objects와 직렬화 바이트가 다름(끝 줄바꿈) → 캐시로 쓰지 않음 · failures get +1 · DB로 200(gzip · plain)`() =
        contentCorruptionGoesToDb(COMMON_CORRUPTIONS[8])

    @Test
    fun `§3 내용 손상 — 정상 JSON 뒤 쓰레기 → 캐시로 쓰지 않음 · failures get +1 · DB로 200(gzip · plain)`() =
        contentCorruptionGoesToDb(COMMON_CORRUPTIONS[9])

    /**
     * 내용 검사는 정상 값을 막지 않는다 — 알아낸 형식으로 '지금 DB의 objects 응답'을 본문으로 하는 새 정상 값을 넣으면(이 인스턴스가 처음 보는 값)
     * 첫 GET부터 적중이고(source=cache · failures 그대로) 그 뒤 적중도 계속 적중이다. 원래 정상 값도 같다(적재 뒤 반복 적중).
     */
    @Test
    fun `§3 내용 검사는 정상 값을 막지 않는다 — 정상 값의 적중은 계속 적중(처음 보는 정상 값 포함 · gzip · plain · failures 그대로)`() {
        val ids = bigMap()
        val o1 = primeBoth(why = "적재")
        val codec = BytesValueCodec.discover(readRaw(), storedGzip, o1)
        val get0 = redisFailures("get")
        val c0 = requests("cache")
        val db0 = requests("db")
        repeat(3) { i ->
            assertGet(true, "원래 정상 값 적중 gzip ${i + 1}", expected = o1)
            assertGet(false, "원래 정상 값 적중 plain ${i + 1}", expected = o1)
        }
        assertEquals(c0 + 6, requests("cache"), "원래 정상 값의 적중은 계속 적중(source=cache)")

        // 앱 밖 쓰기 — 새 정상 값의 길이 · 무결성 칸이 하나로 정해질 때까지 AVAILABLE 좌석을 하나씩 더 바꾼다(identity는 본문이 곧 JSON이라 salt를 쓸 수 없다)
        var o2 = o1
        var fresh: ByteArray? = null
        for (target in ids.filterIndexed { i, _ -> i % 4 != 0 }) {
            jdbcTemplate.update("UPDATE product_seat SET status = 'RESERVED' WHERE id = ?", target)
            o2 = objectsBody(why = "쓰기 뒤")
            fresh = (0 until 16).firstNotNullOfOrNull { salt -> codec.encode(if (storedGzip) gzipOf(o2, salt) else o2, o2) }
            if (fresh != null) break
        }
        assertFalse(o1.contentEquals(o2), "자기 점검 — DB가 바뀌었다")
        val freshValue = assertNotNull(fresh, "시험 가정 실패 — 새 정상 값의 길이 · 무결성 칸을 하나로 정하지 못했다(${codec.description})")
        assertFalse(freshValue.contentEquals(readRaw()), "자기 점검 — 새 값을 넣는다")
        writeRaw(freshValue)
        repeat(3) { i ->
            assertGet(i % 2 == 0, "새 정상 값(본문 = 지금 objects 응답) 적중 ${i + 1}", expected = o2)
            assertGet(i % 2 != 0, "새 정상 값 적중 다른 형태 ${i + 1}", expected = o2)
        }
        assertEquals(c0 + 12, requests("cache"), "내용이 §2 응답 JSON인 값은 처음 볼 때도 그 뒤에도 적중(source=cache — ${codec.description})")
        assertEquals(db0, requests("db"), "정상 값이면 DB를 읽지 않는다")
        assertEquals(get0, redisFailures("get"), "정상 값은 손상으로 세지 않는다($M19_REDIS_FAILURES{op=get} 그대로)")
    }
}

/** gzip을 담는 컨텍스트에만 있는 내용 손상 — gzip 바이트 자체는 길이 · 무결성 칸과 맞다. */
abstract class Adr019BytesRedisGzipContentBase : Adr019BytesRedisContentBase() {

    @BeforeEach
    fun gzipContext() {
        assertEquals("gzip", storedEncoding, "자기 점검 — 이 시험 묶음은 gzip을 담는 컨텍스트에서만 돈다")
    }

    private fun run(i: Int) = contentCorruptionGoesToDb(GZIP_CORRUPTIONS[i])

    @Test
    fun `§3 내용 손상(gzip) — gzip이 끝까지 풀리지 않음 → 캐시로 쓰지 않음 · failures get +1 · DB로 200(gzip · plain)`() = run(0)

    @Test
    fun `§3 내용 손상(gzip) — gzip 꼬리 CRC32 검사 실패 → 캐시로 쓰지 않음 · failures get +1 · DB로 200(gzip · plain)`() = run(1)

    @Test
    fun `§3 내용 손상(gzip) — gzip 꼬리 길이(ISIZE) 검사 실패 → 캐시로 쓰지 않음 · failures get +1 · DB로 200(gzip · plain)`() = run(2)

    @Test
    fun `§3 내용 손상(gzip) — 한 번 풀면 JSON이 아님(gzip 두 겹) → 캐시로 쓰지 않음 · failures get +1 · DB로 200(gzip · plain)`() = run(3)
}

/** redis × bytes(기본 gzip) × 응답 압축 켬 — Adr019BytesRedisCompressionOnTest와 같은 설정(컨텍스트 공유). */
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        B_SCHED_OFF, B_COMP_SCHED_OFF, PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF, PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT,
        PIN_FLYWAY_BASE, P19_REDIS, F_BYTES, COMPRESSION_ON,
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class, RedisTestcontainersConfiguration::class)
class Adr019BytesRedisContentGzipCompressionOnTest : Adr019BytesRedisGzipContentBase()

/** redis × bytes(기본 gzip) × 응답 압축 끔. */
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        B_SCHED_OFF, B_COMP_SCHED_OFF, PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF, PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT,
        PIN_FLYWAY_BASE, P19_REDIS, F_BYTES, COMPRESSION_OFF,
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class, RedisTestcontainersConfiguration::class)
class Adr019BytesRedisContentGzipCompressionOffTest : Adr019BytesRedisGzipContentBase()

/** redis × bytes × identity를 담음 × 응답 압축 켬. */
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        B_SCHED_OFF, B_COMP_SCHED_OFF, PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF, PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT,
        PIN_FLYWAY_BASE, P19_REDIS, F_BYTES, E_IDENTITY, COMPRESSION_ON,
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class, RedisTestcontainersConfiguration::class)
class Adr019BytesRedisContentIdentityCompressionOnTest : Adr019BytesRedisContentBase()

/** redis × bytes × identity를 담음 × 응답 압축 끔. */
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        B_SCHED_OFF, B_COMP_SCHED_OFF, PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF, PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT,
        PIN_FLYWAY_BASE, P19_REDIS, F_BYTES, E_IDENTITY, COMPRESSION_OFF,
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class, RedisTestcontainersConfiguration::class)
class Adr019BytesRedisContentIdentityCompressionOffTest : Adr019BytesRedisContentBase()
