package com.jun.labs.seatreservation.adr020

import com.jun.labs.seatreservation.incremental.BootTestBase
import org.junit.jupiter.api.Test
import org.springframework.boot.context.properties.bind.Binder
import org.springframework.boot.context.properties.source.ConfigurationPropertySources
import org.springframework.boot.env.YamlPropertySourceLoader
import org.springframework.core.io.ClassPathResource
import java.time.Duration
import kotlin.test.assertEquals
import kotlin.test.assertTrue
import kotlin.test.fail

/**
 * §5 1 · 7 — R1 기본 키 · R6 명시 강제(기동 거부 — 자동 후퇴 없음). 실제 SpringApplication 기동(BootTestBase — 부팅마다 새 DB).
 * 거부 단언은 원인 사슬의 메시지에 되돌릴 키 이름이 있는지만 본다(정확한 문구에 기대지 않는다).
 * BootTestBase 기동은 'test' 프로필(좌석 맵 none · objects)을 타므로 event가 필요한 구성은 `seat.seat-map.mode=event`를 준다.
 */
class Adr020StartupTest : BootTestBase() {

    private fun messages(t: Throwable): String = generateSequence(t) { it.cause.takeIf { c -> c !== it } }.joinToString(" | ") { "${it::class.simpleName}: ${it.message.orEmpty()}" }

    private val event = "seat.seat-map.mode" to "event"

    @Test
    fun `R1 (5-1) application_yml은 rebuild 키를 기본값(per-request · full · 0) 밖으로 두지 않는다`() {
        val src = ConfigurationPropertySources.from(YamlPropertySourceLoader().load("application.yml", ClassPathResource("application.yml")))
        val binder = Binder(src)
        assertTrue(binder.bind(TIMING, String::class.java).orElse("per-request") == "per-request", "timing 기본 per-request")
        assertTrue(binder.bind(BUILD, String::class.java).orElse("full") == "full", "build 기본 full")
        assertEquals(Duration.ZERO, binder.bind(MIN_INTERVAL, Duration::class.java).orElse(Duration.ZERO), "min-interval 기본 0")
    }

    @Test
    fun `R1 (5-1) 값 표기 — 정한 값 밖의 timing · build · min-interval은 키 이름을 담아 기동이 실패한다(바인딩)`() {
        val failures = mutableListOf<String>()
        for ((k, v) in listOf(TIMING to "sometimes", BUILD to "partial", MIN_INTERVAL to "soon")) {
            val err = bootFailure(freshDbUrl(), mapOf(event, k to v))
            if (err == null) { failures += "$k=$v — 떴다(키가 바인딩되지 않는다)"; continue }
            if (k !in messages(err)) failures += "$k=$v — 메시지에 키 이름이 없다: ${messages(err).take(600)}"
        }
        if (failures.isNotEmpty()) fail("${failures.size}건:\n" + failures.joinToString("\n"))
    }

    @Test
    fun `R6 (5-7) 거부 4조합 — 기동을 거부하고 되돌릴 키를 안내한다`() {
        // 조합 → (설정, 메시지에 있어야 할 키 후보 — 하나라도)
        val cases = listOf(
            "기본값 아닌 timing + mode none" to (mapOf(TIMING to "single-flight") to listOf(TIMING)),
            "기본값 아닌 build + mode ttl" to (mapOf("seat.seat-map.mode" to "ttl", TIMING to "single-flight", BUILD to "patch") to listOf(BUILD, TIMING)),
            "기본값 아닌 W + mode none" to (mapOf(TIMING to "background", MIN_INTERVAL to "500ms") to listOf(TIMING, MIN_INTERVAL)),
            "patch + per-request" to (mapOf(event, BUILD to "patch") to listOf(BUILD, TIMING)),
            "patch + per-request(명시)" to (mapOf(event, TIMING to "per-request", BUILD to "patch") to listOf(BUILD, TIMING)),
            "W > 0 + single-flight" to (mapOf(event, TIMING to "single-flight", MIN_INTERVAL to "50ms") to listOf(MIN_INTERVAL)),
            "W > 0 + per-request" to (mapOf(event, MIN_INTERVAL to "1s") to listOf(MIN_INTERVAL)),
            "W < 0 + background" to (mapOf(event, TIMING to "background", MIN_INTERVAL to "-1s") to listOf(MIN_INTERVAL)),
        )
        val failures = mutableListOf<String>()
        for ((why, c) in cases) {
            val (props, keys) = c
            val err = bootFailure(freshDbUrl(), props)
            if (err == null) { failures += "$why $props — 떴다(거부해야 한다)"; continue }
            val m = messages(err)
            if (keys.none { it in m }) failures += "$why — 메시지에 되돌릴 키($keys 중 하나)가 없다: ${m.take(600)}"
        }
        if (failures.isNotEmpty()) fail("${failures.size}건:\n" + failures.joinToString("\n"))
    }

    @Test
    fun `R6 (5-7) 기본값과 허용 조합은 기동한다`() {
        val ok = listOf(
            "기본값 명시 + mode none(기본값이면 검사하지 않는다)" to mapOf(TIMING to "per-request", BUILD to "full", MIN_INTERVAL to "0"),
            "기본값 명시 + event" to mapOf(event, TIMING to "per-request", BUILD to "full", MIN_INTERVAL to "0"),
            "event × single-flight × full" to mapOf(event, TIMING to "single-flight", BUILD to "full"),
            "event × single-flight × patch" to mapOf(event, TIMING to "single-flight", BUILD to "patch"),
            "event × background × patch · W 0" to mapOf(event, TIMING to "background", BUILD to "patch", MIN_INTERVAL to "0"),
            "event × background × full · W 1s" to mapOf(event, TIMING to "background", BUILD to "full", MIN_INTERVAL to "1s"),
        )
        val failures = mutableListOf<String>()
        for ((why, props) in ok) {
            runCatching { boot(freshDbUrl(), props).close() }.exceptionOrNull()?.let { failures += "$why — 뜨지 않았다: ${messages(it).take(400)}" }
        }
        if (failures.isNotEmpty()) fail("${failures.size}건:\n" + failures.joinToString("\n"))
    }
}
