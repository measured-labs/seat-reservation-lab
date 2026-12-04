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
import com.jun.labs.seatreservation.service.impl.hold.HoldStrategyStartupCheck
import com.jun.labs.seatreservation.service.impl.holdgroup.HoldGroupStartupCheck
import com.jun.labs.seatreservation.service.impl.payment.CompensationScheduling
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapStartupCheck
import org.junit.jupiter.api.Test
import org.springframework.mock.env.MockEnvironment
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
 * ③ 좌석 맵 검사: 지금 설정 기준으로 아직 맞지 않는 키만 안내한다(확정 current 아님 · 묶음 켬 · 보상 작업 만듦 · lazy인데 정리 schedule 아님).
 * ④ 공통 안내 SeatMapStartupCheck.expiryHint 조건표: sweep이면 빈 문자열 · 아니면 좌석 맵 none 안내(늘)와 지금 설정에서 아직 맞지 않는 키만 · except로 준 키는 뺀다.
 * ⑤ sweep 아닌 만료 방식에서 거부하는 다섯 검사(좌석 맵 · 묶음 두 분기 · 보상 두 메시지 · ADR-015 규칙 1 · lazy 정리) 메시지가 그 설정에서 다시 거부되지 않으려고 줘야 하는 키를 모두 안내한다
 *    (어느 검사가 먼저 거부하든 — Flyway를 끈 기동은 순서를 정하지 않는다. 기동으로 보는 시험은 SeatMapDefaultStartupHintTest ⑥).
 *    보장 범위: 좌석 전략 · 매수 방식(limit-strategy) · inject-app이 기본값일 때. 그 밖 조합(예: limit-strategy=none · inject-app.enabled=true)은
 *    ADR-015 규칙 2 · 5 등 다른 규칙이 따로 거부하며 이 안내에 들지 않는다.
 * ⑥ reconciler 프로필: 좌석 맵 · 묶음 · 보상 검사가 돌지 않고 lazy 정리 규칙도 걸지 않으므로 규칙 1 · lazy 정리 메시지에 공통 안내를 붙이지 않는다(업무 프로필이면 붙인다 — 대조).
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
                    HoldGroupStartupCheck.checkConfig(enabled, SeatConfirmProperties(mode = ConfirmMode.CURRENT), CompensationProperties(mode = comp), hold(expiry), SeatMapProperties())
                }
                assertTrue("seat.confirm.mode=conditional-extend에서만" in m, "확정 분기 거부여야 한다: $m")
                assertHint(m, expiry, "묶음 확정 분기(current · 보상 $comp)")
            }
            // 보상 분기: 확정 conditional-extend(통과) + 보상 auth-capture · substitute
            for (comp in listOf(CompensationMode.AUTH_CAPTURE, CompensationMode.SUBSTITUTE)) {
                val m = reject {
                    HoldGroupStartupCheck.checkConfig(enabled, SeatConfirmProperties(mode = ConfirmMode.CONDITIONAL_EXTEND), CompensationProperties(mode = comp), hold(expiry), SeatMapProperties())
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
                    CompensationScheduling.checkConfig(CompensationProperties(mode = comp), PaymentProperties(), SeatConfirmProperties(), hold(expiry), SeatMapProperties(), HoldGroupProperties())
                }
                assertTrue("seat.payment.pg.base-url이 있어야" in pgMsg, "PG 주소 없음 거부여야 한다: $pgMsg")
                assertHint(pgMsg, expiry, "보상 PG 메시지($comp)")

                for (confirm in ConfirmMode.entries.filter { !it.paymentStartEnabled }) {
                    val modeMsg = reject {
                        CompensationScheduling.checkConfig(CompensationProperties(mode = comp), withPg, SeatConfirmProperties(mode = confirm), hold(expiry), SeatMapProperties(), HoldGroupProperties())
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

    @Test
    fun `④ 공통 안내 expiryHint 조건표 — sweep이면 없음 · 아니면 좌석 맵 none과 아직 맞지 않는 키만 · except는 뺀다`() {
        val pushHint = "seat.seat-map.push.enabled=false도 함께"
        val confirmHint = "seat.confirm.mode=current도 함께"
        val compHint = "seat.compensation.mode=none도 함께"
        val cleanupHint = "seat.hold.counter-drift.cleanup.mode=schedule도 함께"
        val allKeys = setOf(
            SeatMapStartupCheck.SEAT_MAP_MODE_KEY, SeatMapStartupCheck.SEAT_MAP_PUSH_KEY, SeatMapStartupCheck.CONFIRM_MODE_KEY,
            HoldGroupStartupCheck.ENABLED_KEY, SeatMapStartupCheck.COMPENSATION_MODE_KEY, SeatMapStartupCheck.CLEANUP_MODE_KEY,
        )
        var cases = 0
        for (expiry in ExpiryMode.entries) {
            for (mode in listOf(SeatMapMode.NONE, SeatMapMode.EVENT, SeatMapMode.TTL, SeatMapMode.REDIS)) {
                for (push in listOf(false, true)) {
                    for (confirm in listOf(ConfirmMode.CURRENT, ConfirmMode.CONDITIONAL_EXTEND)) {
                        for (group in listOf(true, false)) {
                            for (comp in listOf(CompensationMode.NONE, CompensationMode.REFUND)) {
                                for (cleanup in listOf(CleanupMode.SCHEDULE, CleanupMode.NONE)) {
                                    val seatMap = SeatMapProperties(mode = mode, push = SeatMapProperties.Push(enabled = push))
                                    fun hint(except: Set<String> = emptySet()) = SeatMapStartupCheck.expiryHint(
                                        seatMap, hold(expiry, cleanup), SeatConfirmProperties(mode = confirm), CompensationProperties(mode = comp), HoldGroupProperties(enabled = group), except,
                                    )
                                    val h = hint()
                                    val why = "$expiry · 좌석 맵 $mode · 푸시 $push · 확정 $confirm · 묶음 $group · 보상 $comp · 정리 $cleanup"
                                    cases++
                                    if (expiry == ExpiryMode.SWEEP) {
                                        assertEquals("", h, "$why — sweep이면 안내 없음")
                                        continue
                                    }
                                    // 좌석 맵 none 안내는 sweep 아니면 늘(이미 none · ttl · redis여도 — 전부터 늘 내던 문구 · Adr019DefaultBootTest 5-7)
                                    assertTrue(SeatMapStartupCheck.NONE_HINT in h, "$why — 좌석 맵 none 안내: $h")
                                    assertEquals(push, pushHint in h, "$why — 푸시 끄기 안내: $h")
                                    assertEquals(confirm != ConfirmMode.CURRENT, confirmHint in h, "$why — 확정 current 안내: $h")
                                    assertEquals(group, HoldGroupStartupCheck.CURRENT_HINT in h, "$why — 묶음 끄기 안내: $h")
                                    assertEquals(comp.createsTasks, compHint in h, "$why — 보상 none 안내: $h")
                                    assertEquals(expiry == ExpiryMode.LAZY && cleanup != CleanupMode.SCHEDULE, cleanupHint in h, "$why — 정리 schedule 안내: $h")
                                    // except로 준 키는 뺀다 — 모든 키를 주면 빈 문자열
                                    assertEquals("", hint(allKeys), "$why — except 전부")
                                }
                            }
                        }
                    }
                }
            }
        }
        assertEquals(4 * 4 * 2 * 2 * 2 * 2 * 2, cases)
    }

    @Test
    fun `⑤ 다섯 검사의 거부 메시지가 그 설정에서 다시 거부되지 않으려고 줘야 하는 키를 모두 안내`() {
        val withPg = PaymentProperties(pg = PaymentProperties.Pg(baseUrl = "http://127.0.0.1:1"))
        // 묶음 보상 분기의 판정 문구 'seat.compensation.mode=none · refund에서만'은 안내가 아니다 — 그 뒤가 ' · refund'인 것은 세지 않는다
        fun hinted(m: String, kv: String) = Regex(Regex.escape(kv) + "(?! · refund)").containsMatchIn(m)
        val seen = mutableMapOf<String, Int>()
        for (expiry in ExpiryMode.entries.filter { it != ExpiryMode.SWEEP }) {
            for (mode in listOf(SeatMapMode.EVENT, SeatMapMode.NONE)) {
                for (push in listOf(false, true)) {
                    for (confirm in listOf(ConfirmMode.CURRENT, ConfirmMode.CONDITIONAL, ConfirmMode.CONDITIONAL_EXTEND)) {
                        for (group in listOf(true, false)) {
                            for (comp in listOf(CompensationMode.NONE, CompensationMode.REFUND, CompensationMode.AUTH_CAPTURE)) {
                                for (cleanup in listOf(CleanupMode.SCHEDULE, CleanupMode.NONE)) {
                                    val seatMap = SeatMapProperties(mode = mode, push = SeatMapProperties.Push(enabled = push))
                                    val h = hold(expiry, cleanup)
                                    val c = SeatConfirmProperties(mode = confirm)
                                    val cp = CompensationProperties(mode = comp)
                                    val g = HoldGroupProperties(enabled = group)
                                    // 지금 설정에서 아직 맞지 않는 키(공통 안내와 따로 — 각 검사 판정에서 옮김)
                                    val needed = listOfNotNull(
                                        "seat.seat-map.mode=none".takeIf { mode == SeatMapMode.EVENT },
                                        "seat.seat-map.push.enabled=false".takeIf { push },
                                        "seat.confirm.mode=current".takeIf { confirm != ConfirmMode.CURRENT },
                                        "seat.hold-group.enabled=false".takeIf { group },
                                        "seat.compensation.mode=none".takeIf { comp != CompensationMode.NONE },
                                        "seat.hold.counter-drift.cleanup.mode=schedule".takeIf { expiry == ExpiryMode.LAZY && cleanup != CleanupMode.SCHEDULE },
                                    )
                                    val why = "$expiry · 좌석 맵 $mode · 푸시 $push · 확정 $confirm · 묶음 $group · 보상 $comp · 정리 $cleanup"
                                    val checks = mapOf(
                                        "좌석 맵" to { SeatMapStartupCheck.checkConfig(seatMap, h, c, cp, g) },
                                        "묶음" to { HoldGroupStartupCheck.checkConfig(g, c, cp, h, seatMap) },
                                        "보상(PG 없음)" to { CompensationScheduling.checkConfig(cp, PaymentProperties(), c, h, seatMap, g) },
                                        "보상(PG 있음)" to { CompensationScheduling.checkConfig(cp, withPg, c, h, seatMap, g) },
                                        // 같은 설정 검사에서 규칙 1(sweep 아닌 만료 + current 아님) · lazy 정리 거부만 본다(다른 거부는 이 시험 밖)
                                        "규칙 1" to { HoldStrategyStartupCheck.checkConfig(h, null, c, seatMap, cp, g) },
                                        "lazy 정리" to { HoldStrategyStartupCheck.checkConfig(h, null, c, seatMap, cp, g) },
                                    )
                                    for ((name, check) in checks) {
                                        val m = runCatching(check).exceptionOrNull()?.takeIf { it is IllegalStateException }?.message ?: continue
                                        if (name == "규칙 1" && "seat.hold.expiry-mode=sweep(A)에서만 쓴다" !in m) continue
                                        if (name == "lazy 정리" && "정리 ①만 지운다" !in m) continue
                                        // 보상(PG 있음)은 결제 시작 없는 확정 모드 거부만(워커 리스 등 다른 거부는 만료 방식과 상관없다)
                                        if (name == "보상(PG 있음)" && "결제 시작이 있는 확정 모드" !in m) continue
                                        seen.merge(name, 1, Int::plus)
                                        val missing = needed.filter { !hinted(m, it) }
                                        assertTrue(missing.isEmpty(), "$name 검사 · $why — 안내 $missing 가 없다: $m")
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
        // 각 검사의 거부를 실제로 봤다(빈 시험이 아니다)
        for (name in listOf("좌석 맵", "묶음", "보상(PG 없음)", "보상(PG 있음)", "규칙 1", "lazy 정리")) assertTrue((seen[name] ?: 0) > 0, "$name 거부를 하나도 보지 못했다: $seen")
    }

    @Test
    fun `⑥ reconciler 프로필 — 규칙 1 거부 메시지에 공통 안내가 없다 · 업무 프로필이면 있다`() {
        val cleanupHint = "seat.hold.counter-drift.cleanup.mode=schedule도 함께"
        fun rule1(env: MockEnvironment) = reject {
            // lazy + 정리 none + 기본 확정(conditional-extend) — 규칙 1이 먼저 거부한다
            HoldStrategyStartupCheck.checkConfig(hold(ExpiryMode.LAZY, CleanupMode.NONE), env)
        }.also { assertTrue("seat.hold.expiry-mode=sweep(A)에서만 쓴다" in it, "규칙 1 거부여야 한다: $it") }

        val reconciler = rule1(MockEnvironment().apply { setActiveProfiles("reconciler") })
        assertTrue(none !in reconciler, "reconciler — 좌석 맵 none 안내가 없어야 한다: $reconciler")
        assertTrue(cleanupHint !in reconciler, "reconciler — 정리 schedule 안내가 없어야 한다: $reconciler")

        val business = rule1(MockEnvironment())
        assertTrue(none in business, "업무 프로필 — 좌석 맵 none 안내가 있어야 한다: $business")
        assertTrue(cleanupHint in business, "업무 프로필 — 정리 schedule 안내가 있어야 한다: $business")
    }
}
