package com.jun.labs.seatreservation.adr019impl

import com.jun.labs.seatreservation.incremental.BootTestBase
import com.jun.labs.seatreservation.incremental.OLD_DEFAULTS
import com.jun.labs.seatreservation.service.ConfirmMode
import com.jun.labs.seatreservation.service.ExpiryMode
import com.jun.labs.seatreservation.service.SeatConfirmProperties
import com.jun.labs.seatreservation.service.SeatHoldProperties
import com.jun.labs.seatreservation.service.impl.hold.HoldStrategyStartupCheck
import org.junit.jupiter.api.Test
import java.time.Duration
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

/*
 * ADR-019 기본값 교체(명세 E4 — 구현 시험) — 좌석 맵 기본 event는 만료 sweep에서만 뜬다. 키 없이 sweep 아닌 만료 방식으로 띄운 기동은
 * 어느 기동 경로(Flyway 켬 · 끔)든 첫 거부 메시지에 seat.seat-map.mode=none 안내가 있다. 운영 기본값(application.yml 하나 — 'test' 프로필 없음)으로 띄운다.
 * ① Flyway 켬: 관문 맨 앞 좌석 맵 검사 — 같은 메시지에 확정 current · 묶음 끄기 안내도 함께(그 안내만 따르면 ADR-015 규칙 1에 다시 걸리지 않게) · 스키마 무변경.
 * ② Flyway 끔: @PostConstruct 검사 순서는 정해지지 않는다 — PG 주소가 없으면 보상 검사가 먼저 거부할 수 있어 그 메시지에도 안내가 있어야 한다.
 *    묶음 검사(확정 · 보상 분기)도 먼저 거부할 수 있어 그 메시지에도 안내가 있어야 한다.
 * ③ 다른 기동 검사가 sweep 아닌 만료 방식을 안내하면(lazy 정리 검사 — lazy-sweep · derived로 띄워라) 좌석 맵 안내도 함께.
 * ④ 좌석 맵 첫 거부의 안내(지금 설정 기준 — 좌석 맵 none · 확정 current · 묶음 끔 · 보상 none · lazy면 정리 schedule)를 모두 따르면 다시 거부되지 않고 뜬다.
 * ⑤ 좌석 맵을 none으로 명시하면 ADR-015 규칙 1 거부에 닿는다 — 그 메시지에 확정 current · 묶음 끄기 안내(ADR-018 D7 — 좌석 맵 메시지가 같은 키를 내도 규칙 1을 따로 본다).
 */
class SeatMapDefaultStartupHintTest : BootTestBase() {

    private val prod = "spring.config.location" to "classpath:/application.yml"
    private val pg = "seat.payment.pg.base-url" to "http://127.0.0.1:1"
    private val sched = "seat.compensation.scheduler-enabled" to "false"
    private val nonSweep = listOf("lazy", "lazy-sweep", "derived")

    /** 기동 실패의 원인 사슬에서 기동 검사 거부(IllegalStateException) 메시지들 — 기동은 첫 거부에서 멈추므로 모두 그 거부에서 나온다 */
    private fun rejections(err: Throwable?): List<String> {
        val chain = generateSequence(assertNotNull(err, "기동이 거부돼야 한다")) { it.cause }.take(20).toList()
        return chain.filterIsInstance<IllegalStateException>().map { it.message.orEmpty() }.also {
            assertTrue(it.isNotEmpty(), "기동 검사 거부가 아니다: ${chain.map { e -> "${e::class.simpleName}: ${e.message?.take(300)}" }}")
        }
    }

    private fun assertOneHasAll(err: Throwable?, why: String, vararg keys: String) {
        val messages = rejections(err)
        assertTrue(messages.any { m -> keys.all { it in m } }, "$why — 첫 거부 메시지에 ${keys.toList()}가 모두 있어야 한다: ${messages.map { it.take(500) }}")
    }

    @Test
    fun `① Flyway 켬 + 키 없음 + sweep 아닌 만료 — 첫 거부에 좌석 맵 none · 확정 current · 묶음 끄기 안내 · 스키마 무변경`() {
        for (expiry in nonSweep) {
            for (withPg in listOf(true, false)) {
                val url = freshDbUrl()
                val props = mutableMapOf<String, String?>(prod, sched, "seat.hold.expiry-mode" to expiry)
                if (withPg) props += pg
                val why = "$expiry · PG 주소 ${if (withPg) "있음" else "없음"}"
                assertOneHasAll(bootFailure(url, props), why, "seat.seat-map.mode=none", "seat.confirm.mode=current", "seat.hold-group.enabled=false")
                assertEquals(
                    0L, jdbcFor(url).queryForObject("SELECT count(*) FROM pg_tables WHERE schemaname = 'public'", Long::class.java),
                    "$why — 거부된 기동은 스키마를 바꾸지 않는다",
                )
            }
        }
    }

    @Test
    fun `② Flyway 끔 + 키 없음 + sweep 아닌 만료 — PG 주소 유무와 상관없이 첫 거부에 좌석 맵 none 안내`() {
        val url = freshDbUrl()
        boot(url, OLD_DEFAULTS.mapValues { null } + mapOf(prod, pg, sched)).close() // 기본 구성(sweep)으로 끝까지 적용 — Flyway를 끈 기동이 스키마 검증을 통과하게
        for (expiry in nonSweep) {
            for (withPg in listOf(true, false)) {
                val props = mutableMapOf<String, String?>(prod, sched, "seat.hold.expiry-mode" to expiry, "spring.flyway.enabled" to "false")
                if (withPg) props += pg
                assertOneHasAll(bootFailure(url, props), "Flyway 끔 · $expiry · PG 주소 ${if (withPg) "있음" else "없음"}", "seat.seat-map.mode=none")
            }
        }
        // 묶음 검사(묶음 키 없음 = 켬)가 먼저 거부하는 조합 — 확정 분기(current · 보상 none) · 보상 분기(기본 conditional-extend · auth-capture)
        // 단, Flyway를 끈 기동은 @PostConstruct 순서를 보장하지 않는다(지금 실행에서는 묶음 검사가 먼저 거부한다 — 묶음 메시지의 안내를 지우면 실패).
        // 각 거부 메시지의 안내를 결정적으로 확인하는 것은 직접 호출 시험(SeatMapStartupHintDirectTest)이다.
        val groupFirst = mapOf(
            "묶음 확정 분기(current · 보상 none)" to mapOf("seat.confirm.mode" to "current", "seat.compensation.mode" to "none"),
            "묶음 보상 분기(auth-capture)" to mapOf("seat.compensation.mode" to "auth-capture", pg),
        )
        for ((why, extra) in groupFirst) {
            for (expiry in nonSweep) {
                val props = mapOf(prod, sched, "seat.hold.expiry-mode" to expiry, "spring.flyway.enabled" to "false") + extra
                assertOneHasAll(bootFailure(url, props), "Flyway 끔 · $expiry · $why", "seat.seat-map.mode=none")
            }
        }
    }

    @Test
    fun `③ lazy 정리 검사가 lazy-sweep · derived를 안내하면 좌석 맵 none도 함께`() {
        val lazyNoCleanup = SeatHoldProperties(ttl = Duration.ofMinutes(5), maxPerUser = 2, expiryInterval = Duration.ofSeconds(10), expiryMode = ExpiryMode.LAZY)
            .let { it.copy(counterDrift = it.counterDrift.copy(cleanup = SeatHoldProperties.Cleanup(mode = SeatHoldProperties.CleanupMode.NONE))) }
        val e = assertFailsWith<IllegalStateException> {
            HoldStrategyStartupCheck.checkConfig(lazyNoCleanup, null, SeatConfirmProperties(mode = ConfirmMode.CURRENT))
        }
        val m = e.message.orEmpty()
        assertTrue("lazy-sweep" in m && "seat.seat-map.mode=none" in m, "정리 검사 메시지: $m")
    }

    @Test
    fun `④ 좌석 맵 첫 거부의 안내를 모두 따르면 다시 거부되지 않는다(Flyway 켬 · PG 주소 있음)`() {
        // 만료 방식 → 첫 거부가 더 안내해야 하는 키(지금 설정 기준). 운영 기본값은 확정 conditional-extend · 묶음 켬 · 보상 refund —
        // 정리는 boot()의 옛 동작 고정(OLD_DEFAULTS — cleanup.mode=none)이라 lazy는 정리 schedule 안내도 있어야 한다
        val cases = mapOf(
            "lazy-sweep" to emptyList(),
            "derived" to emptyList(),
            "lazy" to listOf("seat.hold.counter-drift.cleanup.mode" to "schedule"),
        )
        val always = listOf(
            "seat.seat-map.mode" to "none", "seat.confirm.mode" to "current", "seat.hold-group.enabled" to "false", "seat.compensation.mode" to "none",
        )
        for ((expiry, more) in cases) {
            val url = freshDbUrl()
            val base = mapOf(prod, pg, sched, "seat.hold.expiry-mode" to expiry)
            val hints = always + more
            val why = expiry
            assertOneHasAll(bootFailure(url, base), why, *hints.map { (k, v) -> "$k=$v" }.toTypedArray())
            val err = bootFailure(url, base + hints)
            assertTrue(err == null, "$why — 안내 ${hints}대로 고쳤는데 다시 거부: ${err?.let { e -> generateSequence(e) { it.cause }.take(20).map { it.message?.take(500) }.toList() }}")
        }
    }

    @Test
    fun `⑤ 좌석 맵 none 명시 + 키 없음 + expiry lazy — ADR-015 규칙 1 거부에 확정 current · 묶음 끄기 안내`() {
        val err = bootFailure(freshDbUrl(), mapOf(prod, pg, sched, "seat.hold.expiry-mode" to "lazy", "seat.seat-map.mode" to "none"))
        // 'sweep(A)에서만 쓴다'는 규칙 1 문구에만 있다 — 좌석 맵 · 묶음 메시지와 가른다
        assertOneHasAll(err, "규칙 1 거부", "seat.hold.expiry-mode=sweep(A)에서만 쓴다", "규칙 1", "seat.confirm.mode=current", "seat.hold-group.enabled=false")
    }
}
