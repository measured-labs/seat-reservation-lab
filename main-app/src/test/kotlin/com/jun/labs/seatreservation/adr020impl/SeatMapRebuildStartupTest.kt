package com.jun.labs.seatreservation.adr020impl

import com.jun.labs.seatreservation.incremental.BootTestBase
import com.jun.labs.seatreservation.service.CompensationProperties
import com.jun.labs.seatreservation.service.ExpiryMode
import com.jun.labs.seatreservation.service.HoldGroupProperties
import com.jun.labs.seatreservation.service.RebuildBuild
import com.jun.labs.seatreservation.service.RebuildTiming
import com.jun.labs.seatreservation.service.SeatConfirmProperties
import com.jun.labs.seatreservation.service.SeatHoldProperties
import com.jun.labs.seatreservation.service.SeatMapMode
import com.jun.labs.seatreservation.service.SeatMapProperties
import com.jun.labs.seatreservation.service.SeatMapProperties.Rebuild
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapStartupCheck
import org.junit.jupiter.api.Test
import java.time.Duration
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** ADR-020 R6 — 맞지 않는 rebuild 조합은 기동을 거부하고 되돌릴 키를 안내한다(자동 후퇴 없음) · 기본값이면 검사하지 않는다 · 허용 조합은 뜬다 */
class SeatMapRebuildStartupDirectTest {
    private val sweep = SeatHoldProperties(ttl = Duration.ofMinutes(5), maxPerUser = 2, expiryInterval = Duration.ofSeconds(10), expiryMode = ExpiryMode.SWEEP)

    private fun check(p: SeatMapProperties) = SeatMapStartupCheck.checkConfig(p, sweep, SeatConfirmProperties(), CompensationProperties(), HoldGroupProperties())
    private fun reject(p: SeatMapProperties): String = assertFailsWith<IllegalStateException> { check(p) }.message.orEmpty()

    @Test
    fun `R6 거부 4조합 — 메시지에 키 이름과 되돌릴 값`() {
        // ① 기본값이 아닌 rebuild 키 + mode가 event 아님(none · ttl · redis)
        for (mode in listOf(SeatMapMode.NONE, SeatMapMode.TTL, SeatMapMode.REDIS)) {
            val m = reject(SeatMapProperties(mode = mode, rebuild = Rebuild(timing = RebuildTiming.SINGLE_FLIGHT)))
            assertTrue("seat.seat-map.rebuild.timing=single-flight" in m && "seat.seat-map.mode=event" in m && "per-request" in m, "① $mode: $m")
        }
        // ② patch + per-request
        val patch = reject(SeatMapProperties(rebuild = Rebuild(build = RebuildBuild.PATCH)))
        assertTrue("seat.seat-map.rebuild.build=patch" in patch && "seat.seat-map.rebuild.build=full" in patch && "single-flight" in patch, "②: $patch")
        // ③ W > 0 + background 아님
        for (timing in listOf(RebuildTiming.PER_REQUEST, RebuildTiming.SINGLE_FLIGHT)) {
            val m = reject(SeatMapProperties(rebuild = Rebuild(timing = timing, minInterval = Duration.ofMillis(50))))
            assertTrue("seat.seat-map.rebuild.min-interval" in m && "background" in m && "=0" in m, "③ $timing: $m")
        }
        // ④ W < 0(background여도)
        val negative = reject(SeatMapProperties(rebuild = Rebuild(timing = RebuildTiming.BACKGROUND, minInterval = Duration.ofMillis(-1))))
        assertTrue("seat.seat-map.rebuild.min-interval" in negative && "0 이상" in negative, "④: $negative")
    }

    @Test
    fun `R6 — 기본값이면 mode와 무관하게 검사하지 않는다 · event의 허용 조합은 통과한다`() {
        for (mode in SeatMapMode.entries) check(SeatMapProperties(mode = mode))
        check(SeatMapProperties(mode = SeatMapMode.NONE, rebuild = Rebuild(timing = RebuildTiming.PER_REQUEST, minInterval = Duration.ZERO, build = RebuildBuild.FULL)))
        for (timing in listOf(RebuildTiming.SINGLE_FLIGHT, RebuildTiming.BACKGROUND)) {
            for (build in RebuildBuild.entries) check(SeatMapProperties(rebuild = Rebuild(timing = timing, build = build)))
        }
        check(SeatMapProperties(rebuild = Rebuild(timing = RebuildTiming.BACKGROUND, minInterval = Duration.ofMillis(50), build = RebuildBuild.PATCH)))
    }

    @Test
    fun `R6 — 공통 안내 expiryHint는 rebuild 키와 무관하다(사슬에 들지 않음)`() {
        val lazy = sweep.copy(expiryMode = ExpiryMode.LAZY_SWEEP)
        val args = { p: SeatMapProperties -> SeatMapStartupCheck.expiryHint(p, lazy, SeatConfirmProperties(), CompensationProperties(), HoldGroupProperties()) }
        assertEquals(args(SeatMapProperties()), args(SeatMapProperties(rebuild = Rebuild(timing = RebuildTiming.BACKGROUND, minInterval = Duration.ofMillis(50), build = RebuildBuild.PATCH))))
    }
}

/** 실제 기동 — 설정 값 표기(per-request · single-flight · background · full · patch · Duration)가 바인딩되고, 거부는 migrate 앞에서 한다 */
class SeatMapRebuildStartupTest : BootTestBase() {
    // BootTestBase의 옛 기본 키가 좌석 맵을 none으로 둘 수 있어 event를 직접 준다(①만 none으로 본다)
    private val EVENT = "seat.seat-map.mode" to "event"
    private fun messages(t: Throwable): String = generateSequence(t) { it.cause }.joinToString(" | ") { it.message.orEmpty() }

    @Test
    fun `R6 거부 4조합 — migrate 앞 · 키 안내`() {
        val cases = listOf(
            mapOf("seat.seat-map.mode" to "none", "seat.seat-map.rebuild.timing" to "single-flight") to "seat.seat-map.rebuild.timing=single-flight",
            mapOf(EVENT, "seat.seat-map.rebuild.build" to "patch") to "seat.seat-map.rebuild.build=full",
            mapOf(EVENT, "seat.seat-map.rebuild.timing" to "single-flight", "seat.seat-map.rebuild.min-interval" to "50ms") to "seat.seat-map.rebuild.min-interval",
            mapOf(EVENT, "seat.seat-map.rebuild.timing" to "background", "seat.seat-map.rebuild.min-interval" to "-1ms") to "seat.seat-map.rebuild.min-interval",
        )
        for ((props, key) in cases) {
            val url = freshDbUrl()
            val failure = assertNotNull(bootFailure(url, props), "$props — 기동이 실패해야 한다")
            val m = messages(failure)
            assertTrue(key in m, "$props — 키 안내: $m")
            assertEquals(false, jdbcFor(url).queryForObject("SELECT to_regclass('flyway_schema_history') IS NOT NULL", Boolean::class.java), "$props — migrate 앞에서 거부")
        }
    }

    @Test
    fun `허용 조합은 뜬다 — single-flight + patch · background + W 50ms`() {
        assertNull(bootFailure(freshDbUrl(), mapOf(EVENT, "seat.seat-map.rebuild.timing" to "single-flight", "seat.seat-map.rebuild.build" to "patch")))
        assertNull(bootFailure(freshDbUrl(), mapOf(EVENT, "seat.seat-map.rebuild.timing" to "background", "seat.seat-map.rebuild.min-interval" to "50ms")))
    }
}
