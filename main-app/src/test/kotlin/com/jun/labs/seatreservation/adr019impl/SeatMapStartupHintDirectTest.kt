package com.jun.labs.seatreservation.adr019impl

import com.jun.labs.seatreservation.service.CompensationMode
import com.jun.labs.seatreservation.service.CompensationProperties
import com.jun.labs.seatreservation.service.ConfirmMode
import com.jun.labs.seatreservation.service.ExpiryMode
import com.jun.labs.seatreservation.service.HoldGroupProperties
import com.jun.labs.seatreservation.service.PaymentProperties
import com.jun.labs.seatreservation.service.SeatConfirmProperties
import com.jun.labs.seatreservation.service.SeatHoldProperties
import com.jun.labs.seatreservation.service.SeatHoldProperties.CleanupMode
import com.jun.labs.seatreservation.service.SeatMapMode
import com.jun.labs.seatreservation.service.SeatMapProperties
import com.jun.labs.seatreservation.service.impl.holdgroup.HoldGroupStartupCheck
import com.jun.labs.seatreservation.service.impl.payment.CompensationScheduling
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapStartupCheck
import org.junit.jupiter.api.Test
import java.time.Duration
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertTrue

/*
 * ADR-019 기본값 교체(명세 E4 — 구현 시험) — 기동 순서에 기대지 않는 직접 호출 시험.
 * Flyway를 끈 기동은 @PostConstruct 검사 순서가 정해지지 않아 SeatMapDefaultStartupHintTest ②만으로는 각 검사 메시지의 안내를 결정적으로 확인하지 못한다 —
 * 여기서 각 기동 검사의 companion checkConfig를 직접 불러 거부 메시지마다 본다.
 * ① 묶음 검사 확정 분기 · 보상 분기: sweep 아닌 만료 방식이면 seat.seat-map.mode=none 안내가 있고, sweep이면 없다.
 * ② 보상 검사 두 메시지(PG 주소 없음 · 결제 시작 없는 확정 모드): 같은 기준.
 * ③ 좌석 맵 검사 keepExpiryHint: 지금 설정 기준으로 아직 맞지 않는 키만 안내한다(확정 current 아님 · 묶음 켬 · 보상 작업 만듦 · lazy인데 정리 schedule 아님).
 */
class SeatMapStartupHintDirectTest {

    private val none = "seat.seat-map.mode=none"

    private fun hold(expiry: ExpiryMode, cleanup: CleanupMode = CleanupMode.SCHEDULE) =
        SeatHoldProperties(ttl = Duration.ofMinutes(5), maxPerUser = 2, expiryInterval = Duration.ofSeconds(10), expiryMode = expiry)
            .let { it.copy(counterDrift = it.counterDrift.copy(cleanup = SeatHoldProperties.Cleanup(mode = cleanup))) }

    private fun reject(block: () -> Unit): String = assertFailsWith<IllegalStateException> { block() }.message.orEmpty()

    private fun assertHint(m: String, expiry: ExpiryMode, why: String) {
        val expected = expiry != ExpiryMode.SWEEP
        assertEquals(expected, none in m, "$why · $expiry — 좌석 맵 none 안내 ${if (expected) "있어야" else "없어야"} 한다: $m")
        if (expected) assertTrue(SeatMapStartupCheck.NONE_HINT in m, "$why · $expiry — NONE_HINT 전문이 있어야 한다: $m")
    }

    @Test
    fun `① 묶음 검사 확정 분기 · 보상 분기 — sweep 아닌 만료 방식이면 좌석 맵 none 안내 · sweep이면 없음`() {
        val enabled = HoldGroupProperties(enabled = true)
        for (expiry in ExpiryMode.entries) {
            // 확정 분기: conditional-extend 밖(current · 보상 none — 보상 분기 앞에서 거부)
            for (comp in listOf(CompensationMode.NONE, CompensationMode.REFUND)) {
                val m = reject {
                    HoldGroupStartupCheck.checkConfig(enabled, SeatConfirmProperties(mode = ConfirmMode.CURRENT), CompensationProperties(mode = comp), hold(expiry))
                }
                assertTrue("seat.confirm.mode=conditional-extend에서만" in m, "확정 분기 거부여야 한다: $m")
                assertHint(m, expiry, "묶음 확정 분기(current · 보상 $comp)")
            }
            // 보상 분기: 확정 conditional-extend(통과) + 보상 auth-capture · substitute
            for (comp in listOf(CompensationMode.AUTH_CAPTURE, CompensationMode.SUBSTITUTE)) {
                val m = reject {
                    HoldGroupStartupCheck.checkConfig(enabled, SeatConfirmProperties(mode = ConfirmMode.CONDITIONAL_EXTEND), CompensationProperties(mode = comp), hold(expiry))
                }
                assertTrue("seat.compensation.mode=none · refund에서만" in m, "보상 분기 거부여야 한다: $m")
                assertHint(m, expiry, "묶음 보상 분기($comp)")
            }
        }
    }

    @Test
    fun `② 보상 검사 PG 주소 없음 · 결제 시작 없는 확정 모드 — sweep 아닌 만료 방식이면 좌석 맵 none 안내 · sweep이면 없음`() {
        val withPg = PaymentProperties(pg = PaymentProperties.Pg(baseUrl = "http://127.0.0.1:1"))
        for (expiry in ExpiryMode.entries) {
            for (comp in CompensationMode.entries.filter { it.createsTasks }) {
                val pgMsg = reject {
                    CompensationScheduling.checkConfig(CompensationProperties(mode = comp), PaymentProperties(), SeatConfirmProperties(), hold(expiry))
                }
                assertTrue("seat.payment.pg.base-url이 있어야" in pgMsg, "PG 주소 없음 거부여야 한다: $pgMsg")
                assertHint(pgMsg, expiry, "보상 PG 메시지($comp)")

                for (confirm in ConfirmMode.entries.filter { !it.paymentStartEnabled }) {
                    val modeMsg = reject {
                        CompensationScheduling.checkConfig(CompensationProperties(mode = comp), withPg, SeatConfirmProperties(mode = confirm), hold(expiry))
                    }
                    assertTrue("결제 시작이 있는 확정 모드" in modeMsg, "결제 시작 없는 확정 모드 거부여야 한다: $modeMsg")
                    assertHint(modeMsg, expiry, "보상 확정 모드 메시지($comp · $confirm)")
                }
            }
        }
    }

    @Test
    fun `③ 좌석 맵 검사 — 지금 설정 기준으로 아직 맞지 않는 키만 안내`() {
        val confirmHint = "seat.confirm.mode=current도 함께"
        val compHint = "seat.compensation.mode=none도 함께"
        val cleanupHint = "seat.hold.counter-drift.cleanup.mode=schedule도 함께"
        var cases = 0
        for (expiry in ExpiryMode.entries.filter { it != ExpiryMode.SWEEP }) {
            for (confirm in listOf(ConfirmMode.CURRENT, ConfirmMode.CONDITIONAL_EXTEND)) {
                for (group in listOf(true, false)) {
                    for (comp in listOf(CompensationMode.NONE, CompensationMode.REFUND)) {
                        for (cleanup in listOf(CleanupMode.SCHEDULE, CleanupMode.NONE)) {
                            val why = "$expiry · 확정 $confirm · 묶음 $group · 보상 $comp · 정리 $cleanup"
                            val m = reject {
                                SeatMapStartupCheck.checkConfig(
                                    SeatMapProperties(mode = SeatMapMode.EVENT), hold(expiry, cleanup), SeatConfirmProperties(mode = confirm),
                                    CompensationProperties(mode = comp), HoldGroupProperties(enabled = group),
                                )
                            }
                            assertTrue(none in m, "$why — 좌석 맵 none 안내: $m")
                            assertEquals(confirm != ConfirmMode.CURRENT, confirmHint in m, "$why — 확정 current 안내: $m")
                            assertEquals(group, HoldGroupStartupCheck.CURRENT_HINT in m, "$why — 묶음 끄기 안내: $m")
                            assertEquals(comp.createsTasks, compHint in m, "$why — 보상 none 안내: $m")
                            assertEquals(expiry == ExpiryMode.LAZY && cleanup != CleanupMode.SCHEDULE, cleanupHint in m, "$why — 정리 schedule 안내: $m")
                            cases++
                        }
                    }
                }
            }
        }
        assertEquals(48, cases)
        // sweep이면 event로 뜬다(거부 없음 — 안내를 낼 일이 없다)
        SeatMapStartupCheck.checkConfig(
            SeatMapProperties(mode = SeatMapMode.EVENT), hold(ExpiryMode.SWEEP), SeatConfirmProperties(),
            CompensationProperties(), HoldGroupProperties(),
        )
    }
}
