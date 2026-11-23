package com.jun.labs.seatreservation.adr019bytesimpl

import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapView
import org.junit.jupiter.api.Test
import java.io.ByteArrayOutputStream
import java.util.zip.GZIPOutputStream
import kotlin.test.assertContains
import kotlin.test.assertContentEquals
import kotlin.test.assertFailsWith

/**
 * gzip 본문을 풀어 낸 크기 상한(계약 §3) — 작은 상한으로 본다: 꼬리 ISIZE가 상한을 넘으면 풀지 않고 · ISIZE를 작게 위조해도 실제로 푼 바이트가 상한을 넘는 순간 끊는다
 * (꼬리 검사까지 가지 않는다). 상한과 같은 크기는 푼다.
 */
class SeatMapGunzipLimitTest {
    private val limit = 1000
    private fun gz(b: ByteArray) = ByteArrayOutputStream().also { o -> GZIPOutputStream(o).use { it.write(b) } }.toByteArray()
    private fun withIsize(g: ByteArray, isize: Int) = g.copyOf().also { for (i in 0 until 4) it[it.size - 4 + i] = (isize ushr (8 * i)).toByte() }

    @Test
    fun `상한과 같은 크기는 푼다`() {
        val raw = ByteArray(limit) { (it % 7).toByte() }
        assertContentEquals(raw, SeatMapView.gunzipWhole(gz(raw), limit))
    }

    @Test
    fun `ISIZE가 상한을 넘으면 풀지 않고 손상`() {
        val e = assertFailsWith<IllegalArgumentException> { SeatMapView.gunzipWhole(gz(ByteArray(limit + 1)), limit) }
        assertContains(e.message.orEmpty(), "ISIZE")
    }

    @Test
    fun `ISIZE를 작게 위조해도 실제로 푼 바이트가 상한을 넘는 순간 끊는다`() {
        for (size in listOf(limit + 1, 200 * 1024)) { // 푸는 버퍼(64KB) 한 번 안 · 여러 번
            val forged = withIsize(gz(ByteArray(size)), 2)
            val e = assertFailsWith<IllegalArgumentException>("$size") { SeatMapView.gunzipWhole(forged, limit) }
            assertContains(e.message.orEmpty(), "풀어 낸 크기가 상한", message = "$size")
        }
    }
}
