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
 * ⑥ Flyway 끔 · 운영 기본값: 묶음 검사(확정 · 보상 분기) · 보상 검사(PG 주소 없음)가 좌석 맵 검사보다 먼저 거부해도 그 첫 거부의 안내(공통 안내 —
 *    SeatMapStartupCheck.expiryHint)를 모두 따르면 다시 거부되지 않는다. 각 메시지의 안내 조건표는 직접 호출 시험(SeatMapStartupHintDirectTest ④ · ⑤).
 * ⑦ Flyway 켬 · 운영 기본값 + 좌석 맵 none 명시: 규칙 1이 첫 거부여도(PG 주소 유무 상관없이) 그 안내(확정 current · 묶음 끄기 + 공통 안내의 보상 none)를 따르면 뜬다.
 * 보장 범위(④ · ⑥ · ⑦의 '안내를 모두 따르면 다시 거부되지 않는다'): 좌석 전략 · 매수 방식(limit-strategy) · inject-app이 기본값일 때.
 * 그 밖 조합(예: limit-strategy=none · inject-app.enabled=true)은 ADR-015 규칙 2 · 5 등 다른 규칙이 따로 거부하며 이 안내에 들지 않는다.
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

    @Test
    fun `⑥ Flyway 끔 — 묶음 검사 · 보상 검사가 먼저 거부해도 그 안내를 모두 따르면 다시 거부되지 않는다`() {
        // 운영 기본값(application.yml 하나 — OLD_DEFAULTS를 지워 정리 ① schedule · 증분 등 업무 앱 기본값)으로 띄운다
        val defaults = OLD_DEFAULTS.mapValues { null } + mapOf(prod, sched)
        val url = freshDbUrl()
        boot(url, defaults + pg).close() // 기본 구성(sweep)으로 끝까지 적용 — Flyway를 끈 기동이 스키마 검증을 통과하게
        val off = "spring.flyway.enabled" to "false"
        val seatMapNone = "seat.seat-map.mode" to "none"
        val groupOff = "seat.hold-group.enabled" to "false"
        val current = "seat.confirm.mode" to "current"
        val compNone = "seat.compensation.mode" to "none"
        // (조합 · 먼저 거부하는 검사의 고유 문구 · 그 메시지가 안내해야 하는 키) — Flyway를 끈 기동의 @PostConstruct 순서는 정해지지 않으므로
        // 고유 문구로 그 검사가 먼저 거부했는지부터 본다(순서가 바뀌어 이 시험이 다른 검사를 보게 되면 여기서 실패한다)
        val cases = listOf(
            Triple("묶음 보상 분기(auth-capture · PG 있음)", mapOf("seat.compensation.mode" to "auth-capture", pg), "seat.compensation.mode=none · refund에서만") to
                listOf(seatMapNone, groupOff, current, compNone),
            Triple("묶음 확정 분기(current · 보상 none)", mapOf(current, compNone), "seat.confirm.mode=conditional-extend에서만") to
                listOf(seatMapNone, groupOff),
            Triple("보상 PG 주소 없음(기본 refund)", emptyMap<String, String>(), "seat.payment.pg.base-url이 있어야") to
                listOf(seatMapNone, compNone, current, groupOff),
        )
        val problems = mutableListOf<String>() // 조합마다 다 돌고 한꺼번에 보인다
        for ((case, hints) in cases) {
            val (label, extra, marker) = case
            for (expiry in nonSweep) {
                val why = "Flyway 끔 · $expiry · $label"
                val props = defaults + mapOf("seat.hold.expiry-mode" to expiry, off) + extra
                followHints(url, props, marker, hints, why, problems)
            }
        }
        assertTrue(problems.isEmpty(), problems.joinToString("\n"))
    }

    @Test
    fun `⑦ 좌석 맵 none 명시 + 기본 refund — 규칙 1이 첫 거부여도 그 안내를 모두 따르면 다시 거부되지 않는다(Flyway 켬)`() {
        // 운영 기본값(application.yml 하나 — OLD_DEFAULTS를 지움)으로 띄운다. 관문 순서: 좌석 맵(none이라 통과) → 묶음(기본 conditional-extend · refund라 통과) → 규칙 1
        val defaults = OLD_DEFAULTS.mapValues { null } + mapOf(prod, sched, "seat.seat-map.mode" to "none")
        val hints = listOf("seat.confirm.mode" to "current", "seat.hold-group.enabled" to "false", "seat.compensation.mode" to "none")
        val problems = mutableListOf<String>()
        for (expiry in nonSweep) {
            for (withPg in listOf(true, false)) {
                val why = "Flyway 켬 · $expiry · PG 주소 ${if (withPg) "있음" else "없음"}"
                val props = defaults + ("seat.hold.expiry-mode" to expiry) + (if (withPg) mapOf(pg) else emptyMap())
                followHints(freshDbUrl(), props, "seat.hold.expiry-mode=sweep(A)에서만 쓴다", hints, why, problems)
            }
        }
        assertTrue(problems.isEmpty(), problems.joinToString("\n"))
    }

    /**
     * [props]로 띄운 기동의 거부 가운데 [marker] 검사의 메시지가 [hints]를 모두 안내하는지 보고, 그 메시지가 실제로 안내한 키만 따라 다시 띄워 거부되지 않는지 본다.
     * 묶음 보상 분기의 판정 문구 'seat.compensation.mode=none · refund에서만'은 안내가 아니라 세지 않는다. 문제는 [problems]에 모은다.
     */
    private fun followHints(url: String, props: Map<String, String?>, marker: String, hints: List<Pair<String, String>>, why: String, problems: MutableList<String>) {
        val messages = rejections(bootFailure(url, props))
        val first = messages.firstOrNull { marker in it }
        if (first == null) {
            problems += "$why — '$marker' 검사가 먼저 거부해야 한다: ${messages.map { it.take(300) }}"
            return
        }
        val (followed, missing) = hints.partition { (k, v) -> Regex(Regex.escape("$k=$v") + "(?! · refund)").containsMatchIn(first) }
        if (missing.isNotEmpty()) problems += "$why — 첫 거부 메시지에 안내 $missing 가 없다: ${first.take(600)}"
        val err = bootFailure(url, props + followed)
        if (err != null) problems += "$why — 안내 ${followed}대로 고쳤는데 다시 거부: ${generateSequence(err) { it.cause }.take(20).mapNotNull { it.message?.take(300) }.last()}"
    }
}
