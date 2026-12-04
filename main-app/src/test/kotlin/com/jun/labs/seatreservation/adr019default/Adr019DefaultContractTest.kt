package com.jun.labs.seatreservation.adr019default

import com.jun.labs.seatreservation.service.ConfirmMode
import com.jun.labs.seatreservation.service.ExpiryMode
import com.jun.labs.seatreservation.service.SeatConfirmProperties
import com.jun.labs.seatreservation.service.SeatHoldProperties
import com.jun.labs.seatreservation.service.SeatMapBytesEncoding
import com.jun.labs.seatreservation.service.SeatMapCacheForm
import com.jun.labs.seatreservation.service.SeatMapMode
import com.jun.labs.seatreservation.service.SeatMapProperties
import com.jun.labs.seatreservation.service.impl.hold.HoldStrategyStartupCheck
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.assertThrows
import org.springframework.boot.context.properties.bind.Binder
import org.springframework.boot.context.properties.source.ConfigurationPropertySources
import org.springframework.boot.env.YamlPropertySourceLoader
import org.springframework.core.io.ClassPathResource
import java.time.Duration
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/*
 * ADR-019 좌석 맵 기본값 교체(none · objects → event · bytes · gzip) 계약(blind — 명세만 보고 씀 · 구현 diff 미열람 · 기준 01924e40e).
 * 명세: docs/plans/2026-12-03/adr-019-default-switch/requirement-spec.md(§2 E1 · E2 · E4 · §5 1 · 2 · 7).
 *   E1 코드 기본값(SeatMapProperties) = application.yml 값 — 한쪽만 바뀌면 띄우는 방식에 따라 기본이 갈린다(Adr016 · 017 · 018 DefaultModeContractTest와 같은 대조).
 *   E2 서버 응답 압축(`server.compression.enabled`)은 기본으로 켜지지 않는다 — 좌석 맵만 바이트 캐시 gzip으로 압축된다(Q/A 1).
 *   E4 sweep 아닌 만료 방식으로 띄우라고 안내하는 다른 기동 검사 메시지에 `seat.seat-map.mode=none` 안내가 함께 있다.
 * Spring 컨텍스트 없이 본다 — 'test' 프로필(application-test.yml — 명세 E5로 `seat.seat-map.mode: none`이 들어간다)을 타지 않는다:
 * 코드 기본값은 SeatMapProperties()를 직접 만들고, yml은 main의 application.yml 하나만 프로필 없이 바인딩한다.
 * 실제 기동 계약은 Adr019DefaultBootTest(기동 거부 · 기동) · Adr019DefaultHttpTest(응답 · 무효화 · 캐시 · 다른 API 비압축).
 */
class Adr019DefaultContractTest {

    private fun applicationYml() = ConfigurationPropertySources.from(
        YamlPropertySourceLoader().load("application.yml", ClassPathResource("application.yml")),
    )

    @Test
    fun `5-1 코드 기본값 — mode EVENT · cache-form BYTES · bytes-encoding GZIP · push 끔 · ttl 1s · redis-timeout 200ms`() {
        val p = SeatMapProperties()
        assertEquals(SeatMapMode.EVENT, p.mode, "코드 기본 mode")
        assertEquals(SeatMapCacheForm.BYTES, p.cacheForm, "코드 기본 cache-form")
        assertEquals(SeatMapBytesEncoding.GZIP, p.bytesEncoding, "코드 기본 bytes-encoding")
        assertFalse(p.push.enabled, "코드 기본 push.enabled")
        assertEquals(Duration.ofSeconds(1), p.ttl, "ttl은 그대로(E1)")
        assertEquals(Duration.ofMillis(200), p.redisTimeout, "redis-timeout은 그대로(E1)")
    }

    @Test
    fun `5-2 application_yml 바인딩 — 코드 기본값과 같은 값(event · bytes · gzip · push 끔)`() {
        val bound = Binder(applicationYml()).bind("seat.seat-map", SeatMapProperties::class.java).get()
        assertEquals(SeatMapMode.EVENT, bound.mode, "application.yml mode")
        assertEquals(SeatMapCacheForm.BYTES, bound.cacheForm, "application.yml cache-form")
        assertEquals(SeatMapBytesEncoding.GZIP, bound.bytesEncoding, "application.yml bytes-encoding")
        assertFalse(bound.push.enabled, "application.yml push.enabled")
        assertEquals(SeatMapProperties(), bound, "코드 기본값 = application.yml(한쪽만 바뀌지 않는다 — E1)")
    }

    @Test
    fun `5-2 application_yml — 서버 응답 압축(server_compression_enabled)이 켜져 있지 않다`() {
        val enabled = Binder(applicationYml()).bind("server.compression.enabled", Boolean::class.javaObjectType).orElse(false)
        assertFalse(enabled, "server.compression.enabled는 기본으로 켜지 않는다(E2 · Q/A 1 — 좌석 맵만 바이트 캐시 gzip)")
    }

    @Test
    fun `5-7 교차 안내 — lazy-sweep · derived로 띄우라는 정리 검사 거부 메시지에 seat_seat-map_mode=none 안내가 함께 있다`() {
        // 현재 코드에서 sweep 아닌 만료 방식을 안내하는 기동 검사: 만료 방식 lazy + 정리 ① 아님(cleanup.mode=none) →
        // "cleanup.mode=schedule로 두거나 seat.hold.expiry-mode=lazy-sweep·derived·sweep으로 띄워라". 기본(event)으로 그 안내대로 띄우면 좌석 맵 검사에 다시 거부된다(E4).
        // 확정 모드 current — 기본 확정 모드(conditional-extend)는 sweep 밖 만료 방식을 먼저 거부해 이 메시지에 닿지 않는다.
        val hold = SeatHoldProperties(
            ttl = Duration.ofMinutes(5), maxPerUser = 2, expiryInterval = Duration.ofSeconds(10),
            expiryMode = ExpiryMode.LAZY,
            counterDrift = SeatHoldProperties.CounterDrift(cleanup = SeatHoldProperties.Cleanup(mode = SeatHoldProperties.CleanupMode.NONE)),
        )
        val e = assertThrows<IllegalStateException> {
            HoldStrategyStartupCheck.checkConfig(hold, null, SeatConfirmProperties(mode = ConfirmMode.CURRENT))
        }
        val msg = e.message.orEmpty()
        assertTrue(msg.contains("lazy-sweep"), "전제 — sweep 아닌 만료 방식을 안내하는 그 검사의 거부다: $msg")
        assertTrue(msg.contains("seat.seat-map.mode=none"), "그 메시지에 좌석 맵 안내(seat.seat-map.mode=none)가 함께 있어야 한다(E4): $msg")
    }
}
