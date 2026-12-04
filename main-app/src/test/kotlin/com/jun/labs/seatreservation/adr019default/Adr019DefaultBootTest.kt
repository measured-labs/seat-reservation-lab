package com.jun.labs.seatreservation.adr019default

import com.jun.labs.seatreservation.adr019.SEAT_MAP_MODE_KEY
import com.jun.labs.seatreservation.expiry.EXPIRY_MODE
import com.jun.labs.seatreservation.expiry.LAZY_CLEANUP_KEY
import com.jun.labs.seatreservation.incremental.BootTestBase
import com.jun.labs.seatreservation.incremental.assertStartupFailure
import com.jun.labs.seatreservation.service.SeatMapMode
import com.jun.labs.seatreservation.service.SeatMapProperties
import com.jun.labs.seatreservation.support.causesOf
import org.junit.jupiter.api.Test
import org.springframework.jdbc.core.JdbcTemplate
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue
import kotlin.test.fail

/*
 * ADR-019 좌석 맵 기본값 교체(기본 event · bytes) 실제 기동 계약(blind — 명세만 보고 씀 · 구현 diff 미열람 · 기준 01924e40e).
 * 명세: docs/plans/2026-12-03/adr-019-default-switch/requirement-spec.md(§2 E3 · E4 · §5 4 · 5 · 7).
 *
 * 'test' 프로필(config/application.properties가 모든 테스트 기동에 include → application-test.yml)에는 명세 E5로 `seat.seat-map.mode: none`이 들어간다.
 * '키 없음 = 새 기본값' 시나리오가 그 값을 타지 않게, Adr017DefaultModeBootTest · Adr018DefaultBootTest처럼 spring.config.location을
 * main의 application.yml 하나로 바꿔 test 프로필을 뺀다(config/application.properties의 include도 함께 빠진다). 그래서 이 파일은
 * `seat.seat-map.*`를 5번(none 명시) · 7번 말고는 주지 않는다.
 * test 프로필이 주던 보상 none · 묶음 끔도 함께 빠진다 — sweep 아닌 만료 방식은 확정 current가 있어야 뜨고(ADR-015), current는 보상 none(ADR-017) ·
 * 묶음 끔(ADR-018)을 함께 명시해야 뜬다. lazy는 정리 ①(cleanup.mode=schedule)이 있어야 뜬다(CR14-1). 그래서 아래 구성은 좌석 맵 말고 다른 기동 검사를
 * 모두 통과한다 — 거부 이유가 좌석 맵 하나뿐이게(명세 E4 '좌석 맵 때문에 거부될 때의 첫 거부'). 5번(none 명시)이 그 구성이 실제로 뜬다는 대조다.
 * 기동 = BootTestBase(실제 SpringApplication · 부팅마다 새 DB · 옛 동작 고정 키 OLD_DEFAULTS — 좌석 맵 키는 없다).
 * 거부 단언은 원인 사슬의 기동 검사 메시지에 `seat.seat-map.mode=none` 문자열이 있는지만 본다(E4 안내 — 다른 문구에 기대지 않는다).
 */
class Adr019DefaultBootTest : BootTestBase() {

    /** 'test' 프로필을 빼고 main application.yml만 읽는다 */
    private val prodConfig = "spring.config.location" to "classpath:/application.yml"
    private val sched = "seat.compensation.scheduler-enabled" to "false"
    private val optOut = "seat.seat-map.mode=none"

    private val lazyModes = listOf("lazy", "lazy-sweep", "derived")

    /** 좌석 맵 말고 다른 기동 검사를 모두 통과하는 sweep 아닌 만료 방식 구성(좌석 맵 키 없음) */
    private fun lazyConfig(mode: String): Map<String, String?> = mapOf(
        prodConfig, sched,
        "seat.confirm.mode" to "current",
        "seat.compensation.mode" to "none",
        "seat.hold-group.enabled" to "false",
        EXPIRY_MODE to mode,
    ) + (if (mode == "lazy") mapOf<String, String?>(LAZY_CLEANUP_KEY to "schedule") else emptyMap())

    private fun publicTables(jdbc: JdbcTemplate): List<String> =
        jdbc.queryForList("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename", String::class.java)

    @Test
    fun `5-4 키 없음 + 만료 lazy · lazy-sweep · derived(Flyway 켬) — 기동 거부 · 첫 메시지에 seat_seat-map_mode=none · 스키마 무변경`() {
        val failures = mutableListOf<String>()
        lazyModes.forEach { mode ->
            val why = "키 없음 + expiry-mode=$mode"
            val url = freshDbUrl()
            val jdbc = jdbcFor(url)
            val tablesBefore = publicTables(jdbc)
            if (tablesBefore.isNotEmpty()) fail("전제: 새 DB는 표가 없다: $tablesBefore")

            val err = bootFailure(url, lazyConfig(mode))
            val outcome = runCatching { assertStartupFailure(err, why, listOf(optOut)) }
            outcome.exceptionOrNull()?.let { failures += "$why: ${it.message?.take(600)}"; return@forEach }

            val history = jdbc.queryForObject("SELECT to_regclass('public.flyway_schema_history')::text", String::class.java)
            if (history != null) {
                val rows = jdbc.queryForObject("SELECT count(*) FROM flyway_schema_history", Long::class.java)
                if (rows != 0L) failures += "$why: Flyway 이력에 행이 ${rows}개 — migrate 앞에서 거부해야 한다(E3)"
            }
            val after = publicTables(jdbc).filter { it != "flyway_schema_history" }
            if (after != tablesBefore) failures += "$why: 거부된 기동이 스키마를 바꿨다(E3): $after"
        }
        if (failures.isNotEmpty()) fail("${failures.size}건:\n" + failures.joinToString("\n"))
    }

    @Test
    fun `5-4 E4 키 없음 + 만료 lazy · lazy-sweep · derived(Flyway 끔 · 이미 마이그레이션된 DB) — 기동 거부 · 첫 메시지에 seat_seat-map_mode=none`() {
        val failures = mutableListOf<String>()
        lazyModes.forEach { mode ->
            val why = "키 없음 + expiry-mode=$mode + Flyway 끔"
            val url = freshDbUrl()
            // 준비: 같은 구성에 none을 명시해 한 번 띄워 스키마를 만든다(Flyway 끈 기동은 마이그레이션된 DB가 있어야 다른 검사 · JPA 검증을 지난다)
            val prep = runCatching { boot(url, lazyConfig(mode) + (SEAT_MAP_MODE_KEY to "none")).close() }
            prep.exceptionOrNull()?.let { failures += "$why: 준비 기동(none 명시) 실패: ${causesOf(it).map { e -> e.message?.take(200) }}"; return@forEach }

            val err = bootFailure(url, lazyConfig(mode) + ("spring.flyway.enabled" to "false"))
            runCatching { assertStartupFailure(err, why, listOf(optOut)) }
                .exceptionOrNull()?.let { failures += "$why: ${it.message?.take(600)}" }
        }
        if (failures.isNotEmpty()) fail("${failures.size}건:\n" + failures.joinToString("\n"))
    }

    @Test
    fun `5-5 seat_seat-map_mode=none 명시 + 만료 lazy · lazy-sweep · derived — 뜬다`() {
        val failures = mutableListOf<String>()
        lazyModes.forEach { mode ->
            val why = "none 명시 + expiry-mode=$mode"
            runCatching {
                boot(freshDbUrl(), lazyConfig(mode) + (SEAT_MAP_MODE_KEY to "none")).use { ctx ->
                    assertFalse("test" in ctx.environment.activeProfiles, "test 프로필이 빠져야 한다: ${ctx.environment.activeProfiles.toList()}")
                    assertEquals(SeatMapMode.NONE, ctx.getBean(SeatMapProperties::class.java).mode, "$why — 명시한 none")
                }
            }.exceptionOrNull()?.let { failures += "$why: ${causesOf(it).map { e -> e.message?.take(250) }}" }
        }
        if (failures.isNotEmpty()) fail("${failures.size}건:\n" + failures.joinToString("\n"))
    }

    @Test
    fun `5-7 교차 안내(실제 기동) — lazy + 정리 끔의 거부 메시지가 lazy-sweep · derived와 함께 seat_seat-map_mode=none을 안내한다`() {
        // 좌석 맵 안내를 따라 none을 명시한 사용자가 lazy 정리 검사에 걸리는 흐름 — 그 메시지가 sweep 아닌 만료 방식(lazy-sweep · derived)을 안내하므로
        // 좌석 맵 안내도 함께 있어야 한다(E4 — 안내대로 띄웠는데 다시 거부되는 일이 없게). 정리 ① 아님(cleanup.mode=none)으로 그 검사를 일으킨다.
        val url = freshDbUrl()
        val props = lazyConfig("lazy") + (LAZY_CLEANUP_KEY to "none") + (SEAT_MAP_MODE_KEY to "none")
        val err = bootFailure(url, props)
        assertStartupFailure(err, "lazy + 정리 끔", listOf("lazy-sweep"))
        val chain = causesOf(err!!)
        assertTrue(
            chain.any { e -> e is IllegalStateException && e.message.orEmpty().let { it.contains("lazy-sweep") && it.contains(optOut) } },
            "sweep 아닌 만료 방식을 안내하는 그 메시지에 $optOut 안내가 함께 있어야 한다(E4): ${chain.map { it.message?.take(400) }}",
        )
        assertEquals(0L, jdbcFor(url).queryForObject("SELECT count(*) FROM pg_tables WHERE schemaname = 'public'", Long::class.java), "거부된 기동은 스키마를 바꾸지 않는다")
    }
}
