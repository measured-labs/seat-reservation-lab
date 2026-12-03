package com.jun.labs.seatreservation.adr019bytes

import org.junit.jupiter.api.Test
import java.io.ByteArrayOutputStream
import java.util.Base64
import java.util.zip.CRC32
import java.util.zip.GZIPOutputStream
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

/*
 * 시험 도구 [BytesValueCodec]의 자기 시험(앱 없음) — 값 형식은 구현 세부라 무결성 칸이 본문만 덮을 수도, 값의 머리 칸까지 덮을 수도 있다
 * (test-contract-bytes §3 · 2026-11-23). 여러 꼴로 만든 값에서 형식을 알아내고, 새 본문으로 다시 만든 값이 같은 규칙의 무결성 칸을 갖는지 본다.
 */
class Adr019BytesValueCodecTest {

    private val json1 = """[{"seatId":1,"section":"A","rowNo":1,"seatNo":1,"available":true},{"seatId":2,"section":"A","rowNo":1,"seatNo":2,"available":false}]""".toByteArray()
    private val json2 = """[{"seatId":1,"section":"A","rowNo":1,"seatNo":1,"available":false},{"seatId":2,"section":"A","rowNo":1,"seatNo":2,"available":false},{"seatId":3,"section":"A","rowNo":1,"seatNo":3,"available":true}]""".toByteArray()

    private fun gz(b: ByteArray): ByteArray = ByteArrayOutputStream().also { o -> GZIPOutputStream(o).use { it.write(b) } }.toByteArray()
    private fun crcHex(vararg parts: ByteArray): String = "%08x".format(CRC32().also { c -> parts.forEach { c.update(it) } }.value)

    /**
     * 값 하나를 만든다 — 머리 칸(회차 · 세대 · 시각 · 형태 · 길이)을 [sep]로 잇고 무결성 칸을 붙인 뒤 본문.
     * [covered](머리 칸 글자열들, 담은 바이트) → 무결성이 덮는 조각들.
     */
    private fun make(json: ByteArray, gzip: Boolean, base64: Boolean, sep: String, covered: (List<String>, ByteArray) -> List<ByteArray>): ByteArray {
        val stored = if (gzip) gz(json) else json
        val repr = if (base64) Base64.getEncoder().encode(stored) else stored
        val fields = listOf("7", "3", "2026-09-27T10:00:00Z", if (gzip) "gzip" else "identity", stored.size.toString())
        val crc = crcHex(*covered(fields, stored).toTypedArray())
        return (fields.joinToString(sep) + sep + crc + sep).toByteArray(Charsets.ISO_8859_1) + repr
    }

    private fun roundTrip(gzip: Boolean, base64: Boolean, sep: String, coversHead: Boolean, covered: (List<String>, ByteArray) -> List<ByteArray>) {
        val v1 = make(json1, gzip, base64, sep, covered)
        val codec = BytesValueCodec.discover(v1, gzip, json1)
        assertEquals(coversHead, codec.integrityCoversHead, "무결성이 머리를 덮는지 알아냈다(${codec.description})")
        val stored2 = if (gzip) gz(json2) else json2
        val v2 = assertNotNull(codec.encode(stored2, json2), "새 본문으로 다시 만든다(${codec.description})")
        assertTrue(make(json2, gzip, base64, sep, covered).contentEquals(v2), "다시 만든 값 = 같은 규칙으로 만든 값(${codec.description}): ${String(v2, Charsets.ISO_8859_1).take(80)}")
    }

    @Test
    fun `본문만 덮는 무결성(identity · 공백 구분)`() =
        roundTrip(false, false, " ", false) { _, st -> listOf(st) }

    @Test
    fun `머리 칸(무결성 칸 앞 · 끝 구분자 포함) + 본문(identity · 공백 구분)`() =
        roundTrip(false, false, " ", true) { f, st -> listOf((f.joinToString(" ") + " ").toByteArray(), st) }

    @Test
    fun `머리 칸(구분자로 이음 · 끝 구분자 없음) + 본문(gzip base64 · 막대 구분)`() =
        roundTrip(true, true, "|", true) { f, st -> listOf(f.joinToString("|").toByteArray(), st) }

    @Test
    fun `머리 칸을 그냥 이음 + 본문(gzip 원시 · 줄바꿈 구분)`() =
        roundTrip(true, false, "\n", true) { f, st -> listOf(f.joinToString("").toByteArray(), st) }

    @Test
    fun `본문 먼저 + 머리 칸(identity · 쉼표 구분)`() =
        roundTrip(false, false, ",", true) { f, st -> listOf(st, (f.joinToString(",") + ",").toByteArray()) }

    @Test
    fun `머리를 덮는 값의 머리 칸 한 글자를 바꾸면 무결성 칸이 맞지 않는다(이 시험 도구의 가정 점검)`() {
        val covered: (List<String>, ByteArray) -> List<ByteArray> = { f, st -> listOf((f.joinToString(" ") + " ").toByteArray(), st) }
        val v = make(json1, false, false, " ", covered)
        val codec = BytesValueCodec.discover(v, false, json1)
        val head = codec.head
        val i = head.indexOf("2026") + 3
        val flipped = (head.substring(0, i) + '7' + head.substring(i + 1)).toByteArray(Charsets.ISO_8859_1) + v.copyOfRange(head.length, v.size)
        assertFalse(flipped.contentEquals(v))
        val crcInValue = head.substring(codec.integrityRange)
        val fields = String(flipped, Charsets.ISO_8859_1).substring(0, head.length).trim().split(" ").dropLast(1)
        assertFalse(crcInValue == crcHex((fields.joinToString(" ") + " ").toByteArray(), json1), "머리 한 글자가 바뀌면 머리를 덮는 무결성 칸과 어긋난다")
    }
}
