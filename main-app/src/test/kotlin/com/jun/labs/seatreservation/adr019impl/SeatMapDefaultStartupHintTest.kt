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
 * ③ 다른 기동 검사가 sweep 아닌 만료 방식을 안내하면(lazy 정리 검사 — lazy-sweep · derived로 띄워라) 좌석 맵 안내도 함께.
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
}
