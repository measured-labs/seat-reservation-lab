package com.jun.labs.seatreservation.service.impl.seatmap

import com.jun.labs.seatreservation.service.ConfirmMode
import com.jun.labs.seatreservation.service.ExpiryMode
import com.jun.labs.seatreservation.service.SeatConfirmProperties
import com.jun.labs.seatreservation.service.SeatHoldProperties
import com.jun.labs.seatreservation.service.SeatMapMode
import com.jun.labs.seatreservation.service.SeatMapProperties
import com.jun.labs.seatreservation.service.impl.holdgroup.HoldGroupStartupCheck
import jakarta.annotation.PostConstruct
import org.springframework.context.annotation.Profile
import org.springframework.stereotype.Component

/**
 * ADR-019 기동 검사(설계-3 마지막 문단 · 명세 S5). lazy · lazy-sweep · derived 만료 방식은 쓰기 없이 시각만으로 홀드가 풀려 변경 신호로 잡을 수 없다 —
 * event 모드 · 푸시는 sweep에서만 뜬다. 맞지 않으면 자동으로 끄지 않고 거부하며, 거부 메시지에 되돌릴 설정을 적는다(첫 거부에 안내 — ADR-018과 같다).
 * 기본이 event(기본값 교체 2026-12-03)라 sweep 아닌 만료 방식으로 띄우는 기동은 키를 주지 않으면 여기서 거부된다 — 그 만료 방식을 안내하는 다른 기동 검사 메시지에도 [NONE_HINT]를 붙인다.
 * 설정만 보므로 Flyway migrate 앞(HoldStrategyMigrationGate 맨 앞)에서 먼저 돌고, Flyway가 꺼진 구성을 위해 [check]가 한 번 더 한다.
 * reconciler 프로필은 업무 요청을 받지 않으므로 보지 않는다.
 */
@Component
@Profile("!reconciler")
class SeatMapStartupCheck(
    private val properties: SeatMapProperties,
    private val hold: SeatHoldProperties,
    private val confirm: SeatConfirmProperties,
) {
    @PostConstruct
    fun check() = checkConfig(properties, hold, confirm)

    companion object {
        /** sweep 아닌 만료 방식을 안내하는 다른 기동 검사 메시지에 붙인다 — 좌석 맵 기본 event라 그 방식으로 띄우려면 좌석 맵도 바꿔야 한다(명세 E4) */
        const val NONE_HINT = " · 좌석 맵 조회는 기본 event(sweep 전용)라 lazy · lazy-sweep · derived 만료 방식으로 띄울 때는 seat.seat-map.mode=none(또는 ttl · redis)도 함께 준다(ADR-019 설계-3)"

        fun checkConfig(properties: SeatMapProperties, hold: SeatHoldProperties, confirm: SeatConfirmProperties) {
            val usesSignal = properties.mode == SeatMapMode.EVENT || properties.push.enabled
            check(!usesSignal || hold.expiryMode == ExpiryMode.SWEEP) {
                val asked = listOfNotNull(
                    "seat.seat-map.mode=event".takeIf { properties.mode == SeatMapMode.EVENT },
                    "seat.seat-map.push.enabled=true".takeIf { properties.push.enabled },
                ).joinToString(" · ")
                "$asked 는 seat.hold.expiry-mode=sweep에서만 쓴다 — 현재 ${hold.expiryMode.name.lowercase().replace('_', '-')} " +
                    "(lazy · lazy-sweep · derived는 쓰기 없이 시각만으로 홀드가 풀려 변경 신호로 잡을 수 없다 · ADR-019 설계-3) · " +
                    "되돌리려면 seat.seat-map.mode=none(또는 ttl · redis) · seat.seat-map.push.enabled=false, 또는 seat.hold.expiry-mode=sweep" +
                    // 관문은 이 검사를 맨 앞에서 돈다 — sweep 아닌 만료 방식은 확정 모드 current와만 뜨니(ADR-015 §설계-5 규칙 1) 그 안내도 함께 낸다(좌석 맵만 고쳐 다시 거부되지 않게)
                    if (confirm.mode != ConfirmMode.CURRENT) " · sweep 아닌 만료 방식은 seat.confirm.mode=current도 함께 준다(ADR-015 §설계-5 규칙 1)${HoldGroupStartupCheck.CURRENT_HINT}" else ""
            }
            check(properties.mode !in TTL_MODES || properties.ttl > java.time.Duration.ZERO) {
                "seat.seat-map.ttl은 0보다 커야 한다(seat.seat-map.mode=${properties.mode.tag}) — 현재 ${properties.ttl}"
            }
            // redis-timeout은 redis 모드에서만 쓰므로 그때만 본다(다른 모드에서는 쓰지 않는 값이라 거부하지 않는다). 0 이하면 Lettuce가 제한 시간 없이 기다린다
            check(properties.mode != SeatMapMode.REDIS || properties.redisTimeout > java.time.Duration.ZERO) {
                "seat.seat-map.redis-timeout은 0보다 커야 한다(seat.seat-map.mode=redis — 좌석 맵 전용 Redis 명령 · 연결 제한 시간) — 현재 ${properties.redisTimeout} · 기본 200ms로 두려면 키를 지운다"
            }
        }

        private val TTL_MODES = setOf(SeatMapMode.TTL, SeatMapMode.REDIS)
    }
}
