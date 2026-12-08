package com.jun.labs.seatreservation.service.impl.seatmap

import com.jun.labs.seatreservation.service.CompensationProperties
import com.jun.labs.seatreservation.service.ConfirmMode
import com.jun.labs.seatreservation.service.ExpiryMode
import com.jun.labs.seatreservation.service.HoldGroupProperties
import com.jun.labs.seatreservation.service.RebuildBuild
import com.jun.labs.seatreservation.service.RebuildTiming
import com.jun.labs.seatreservation.service.SeatConfirmProperties
import com.jun.labs.seatreservation.service.SeatHoldProperties
import com.jun.labs.seatreservation.service.SeatHoldProperties.CleanupMode
import com.jun.labs.seatreservation.service.SeatMapMode
import com.jun.labs.seatreservation.service.SeatMapProperties
import com.jun.labs.seatreservation.service.impl.holdgroup.HoldGroupStartupCheck
import jakarta.annotation.PostConstruct
import org.springframework.context.annotation.Profile
import org.springframework.stereotype.Component

/**
 * ADR-019 기동 검사(설계-3 마지막 문단 · 명세 S5). lazy · lazy-sweep · derived 만료 방식은 쓰기 없이 시각만으로 홀드가 풀려 변경 신호로 잡을 수 없다 —
 * event 모드 · 푸시는 sweep에서만 뜬다. 맞지 않으면 자동으로 끄지 않고 거부하며, 거부 메시지에 되돌릴 설정을 적는다(첫 거부에 안내 — ADR-018과 같다).
 * 기본이 event(기본값 교체 2026-12-03)라 sweep 아닌 만료 방식으로 띄우는 기동은 키를 주지 않으면 여기서 거부된다 — sweep 아닌 만료 방식에서 거부하는
 * 기동 검사(이 검사 · 묶음 · 보상 · ADR-015 규칙 1 · lazy 정리) 메시지는 모두 공통 안내 [expiryHint]를 붙인다(어느 검사가 먼저 거부하든 그 안내를 모두 따르면 다시 거부되지 않게 —
 * 보장 범위는 [expiryHint]: 좌석 전략 · 매수 방식 · inject-app이 기본값일 때).
 * 설정만 보므로 Flyway migrate 앞(HoldStrategyMigrationGate 맨 앞)에서 먼저 돌고, Flyway가 꺼진 구성을 위해 [check]가 한 번 더 한다.
 * reconciler 프로필은 업무 요청을 받지 않으므로 보지 않는다.
 * ADR-020: 재생성 방식(`seat.seat-map.rebuild.*`)의 맞지 않는 조합도 같은 자리에서 거부한다([checkRebuild] — 기본값이면 보지 않는다).
 */
@Component
@Profile("!reconciler")
class SeatMapStartupCheck(
    private val properties: SeatMapProperties,
    private val hold: SeatHoldProperties,
    private val confirm: SeatConfirmProperties,
    private val compensation: CompensationProperties,
    private val holdGroup: HoldGroupProperties,
) {
    @PostConstruct
    fun check() = checkConfig(properties, hold, confirm, compensation, holdGroup)

    companion object {
        /** [expiryHint]의 좌석 맵 안내 — 좌석 맵 기본 event라 sweep 아닌 만료 방식으로 띄우려면 좌석 맵도 바꿔야 한다(명세 E4) */
        const val NONE_HINT = " · 좌석 맵 조회는 기본 event(sweep 전용)라 lazy · lazy-sweep · derived 만료 방식으로 띄울 때는 seat.seat-map.mode=none(또는 ttl · redis)도 함께 준다(ADR-019 설계-3)"

        /** [compensation] · [holdGroup]은 거부 안내에만 쓴다(판정은 좌석 맵 · 만료 방식만 본다) */
        fun checkConfig(
            properties: SeatMapProperties,
            hold: SeatHoldProperties,
            confirm: SeatConfirmProperties,
            compensation: CompensationProperties,
            holdGroup: HoldGroupProperties,
        ) {
            val usesSignal = properties.mode == SeatMapMode.EVENT || properties.push.enabled
            check(!usesSignal || hold.expiryMode == ExpiryMode.SWEEP) {
                val asked = listOfNotNull(
                    "seat.seat-map.mode=event".takeIf { properties.mode == SeatMapMode.EVENT },
                    "seat.seat-map.push.enabled=true".takeIf { properties.push.enabled },
                ).joinToString(" · ")
                "$asked 는 seat.hold.expiry-mode=sweep에서만 쓴다 — 현재 ${hold.expiryMode.name.lowercase().replace('_', '-')} " +
                    "(lazy · lazy-sweep · derived는 쓰기 없이 시각만으로 홀드가 풀려 변경 신호로 잡을 수 없다 · ADR-019 설계-3) · " +
                    "되돌리려면 seat.seat-map.mode=none(또는 ttl · redis) · seat.seat-map.push.enabled=false, 또는 seat.hold.expiry-mode=sweep" +
                    expiryHint(properties, hold, confirm, compensation, holdGroup, except = setOf(SEAT_MAP_MODE_KEY, SEAT_MAP_PUSH_KEY))
            }
            check(properties.mode !in TTL_MODES || properties.ttl > java.time.Duration.ZERO) {
                "seat.seat-map.ttl은 0보다 커야 한다(seat.seat-map.mode=${properties.mode.tag}) — 현재 ${properties.ttl}"
            }
            // redis-timeout은 redis 모드에서만 쓰므로 그때만 본다(다른 모드에서는 쓰지 않는 값이라 거부하지 않는다). 0 이하면 Lettuce가 제한 시간 없이 기다린다
            check(properties.mode != SeatMapMode.REDIS || properties.redisTimeout > java.time.Duration.ZERO) {
                "seat.seat-map.redis-timeout은 0보다 커야 한다(seat.seat-map.mode=redis — 좌석 맵 전용 Redis 명령 · 연결 제한 시간) — 현재 ${properties.redisTimeout} · 기본 200ms로 두려면 키를 지운다"
            }
            checkRebuild(properties)
        }

        const val REBUILD_TIMING_KEY = "seat.seat-map.rebuild.timing"
        const val REBUILD_MIN_INTERVAL_KEY = "seat.seat-map.rebuild.min-interval"
        const val REBUILD_BUILD_KEY = "seat.seat-map.rebuild.build"

        /**
         * ADR-020 재생성 방식 검사(설계-5 · 명세 R6) — 맞지 않는 조합은 기동을 거부하고 되돌릴 키를 안내한다(자동으로 기본값이 되지 않는다).
         * 기본값(per-request · full · 0)이면 보지 않는다 — 그래서 sweep 아닌 만료 방식 공통 안내([expiryHint])의 사슬에 들지 않는다.
         * 뺀 것: [expiryHint]에 rebuild 키 안내 — 기본값이 아닌 rebuild 키로 sweep 아닌 만료 방식을 띄우면 그 안내(mode=none)를 따른 다음 기동이 여기서 다시 거부된다
         * (명세 R6가 사슬 밖으로 정했다 — 이 메시지가 그때 rebuild 키를 지우라고 안내한다).
         */
        private fun checkRebuild(properties: SeatMapProperties) {
            val r = properties.rebuild
            if (r == SeatMapProperties.Rebuild()) return
            val set = listOfNotNull(
                "$REBUILD_TIMING_KEY=${r.timing.key}".takeIf { r.timing != RebuildTiming.PER_REQUEST },
                "$REBUILD_MIN_INTERVAL_KEY=${r.minInterval}".takeIf { !r.minInterval.isZero },
                "$REBUILD_BUILD_KEY=${r.build.key}".takeIf { r.build != RebuildBuild.FULL },
            ).joinToString(" · ")
            check(!r.minInterval.isNegative) {
                "${REBUILD_MIN_INTERVAL_KEY}는 0 이상이어야 한다 — 현재 ${r.minInterval} · 기본 0으로 두려면 키를 지운다(ADR-020 설계-5)"
            }
            check(properties.mode == SeatMapMode.EVENT) {
                "$set 는 seat.seat-map.mode=event에서만 쓴다 — 현재 mode=${properties.mode.tag} · " +
                    "되돌리려면 rebuild 키를 지운다($REBUILD_TIMING_KEY=per-request · $REBUILD_BUILD_KEY=full · $REBUILD_MIN_INTERVAL_KEY=0), 또는 seat.seat-map.mode=event(ADR-020 설계-5)"
            }
            check(!(r.build == RebuildBuild.PATCH && r.timing == RebuildTiming.PER_REQUEST)) {
                "$REBUILD_BUILD_KEY=patch는 회차당 재생성이 하나뿐인 $REBUILD_TIMING_KEY=single-flight · background에서만 쓴다 — 현재 per-request · " +
                    "되돌리려면 $REBUILD_BUILD_KEY=full, 또는 $REBUILD_TIMING_KEY=single-flight(또는 background)(ADR-020 설계-4 · 5)"
            }
            check(r.minInterval.isZero || r.timing == RebuildTiming.BACKGROUND) {
                "$REBUILD_MIN_INTERVAL_KEY(현재 ${r.minInterval})는 $REBUILD_TIMING_KEY=background에서만 쓴다 — 현재 ${r.timing.key} · " +
                    "되돌리려면 $REBUILD_MIN_INTERVAL_KEY=0(키를 지운다), 또는 $REBUILD_TIMING_KEY=background(ADR-020 설계-3 · 5)"
            }
        }

        /** [expiryHint]가 안내하는 키 — 부르는 메시지가 이미 안내한 키를 except로 넘겨 중복을 피한다 */
        const val SEAT_MAP_MODE_KEY = "seat.seat-map.mode"
        const val SEAT_MAP_PUSH_KEY = "seat.seat-map.push.enabled"
        const val CONFIRM_MODE_KEY = "seat.confirm.mode"
        const val COMPENSATION_MODE_KEY = "seat.compensation.mode"
        const val CLEANUP_MODE_KEY = "seat.hold.counter-drift.cleanup.mode"

        /**
         * sweep 아닌 만료 방식으로 띄운 기동을 거부하는 메시지에 붙이는 공통 안내(명세 E4) — 좌석 맵 · 묶음 · 보상 · ADR-015 규칙 1 · lazy 정리 검사가 모두 이것을 쓴다.
         * Flyway를 끈 기동은 @PostConstruct 검사 순서를 정하지 않으므로 어느 검사가 먼저 거부하든 그 안내를 모두 따르면 다시 거부되지 않게,
         * 지금 설정 기준으로 아직 맞지 않는 키만 낸다(판정은 각 검사 그대로 · 좌석 맵 none 안내만은 늘). sweep이면 빈 문자열.
         * 보장 범위: 좌석 전략 · 매수 방식(limit-strategy) · inject-app이 기본값일 때. 그 밖 조합(예: limit-strategy=none · inject-app.enabled=true)은
         * ADR-015 규칙 2 · 5 등 다른 규칙이 따로 거부하며 이 안내에 들지 않는다.
         * - 좌석 맵 event · 푸시는 sweep에서만 뜬다(이 검사 — ADR-019 설계-3)
         * - sweep 아닌 만료 방식은 확정 모드 current와만 뜬다(ADR-015 §설계-5 규칙 1) · 묶음은 conditional-extend에서만(HoldGroupStartupCheck 확정 분기)
         * - current는 결제 시작이 없어 보상 작업을 만드는 모드(none 밖)와 뜨지 않는다(CompensationScheduling.checkConfig — createsTasks · paymentStartEnabled)
         * - lazy는 정리 ①이 켜져 있어야 한다(HoldStrategyStartupCheck lazy 정리 검사 — 업무 프로필 기준. reconciler 프로필은 좌석 맵 · 묶음 · 보상 검사가 돌지 않고
         *   lazy 정리 규칙도 걸지 않으므로 HoldStrategyStartupCheck.checkConfig가 규칙 1 · lazy 정리 메시지에 이 안내를 붙이지 않는다)
         * 뺀 것: ADR-015 규칙 2 · 5 등 다른 확정 모드 규칙 — 지금 기본값(좌석 3b · counter-upsert-precheck · inject-app 끔)이 만족한다(위 보장 범위).
         * @param except 부르는 메시지가 이미 안내한 키(위 *_KEY · [HoldGroupStartupCheck.ENABLED_KEY])
         */
        fun expiryHint(
            seatMap: SeatMapProperties,
            hold: SeatHoldProperties,
            confirm: SeatConfirmProperties,
            compensation: CompensationProperties,
            holdGroup: HoldGroupProperties,
            except: Set<String> = emptySet(),
        ): String {
            if (hold.expiryMode == ExpiryMode.SWEEP) return ""
            return listOf(
                // 좌석 맵 안내는 sweep 아니면 늘 낸다(이미 none · ttl · redis여도 — 그 값은 안내를 따른 것이고, 세 검사 메시지가 전부터 늘 내던 문구다)
                SEAT_MAP_MODE_KEY to NONE_HINT,
                SEAT_MAP_PUSH_KEY to " · 좌석 맵 푸시는 sweep 전용이라 $SEAT_MAP_PUSH_KEY=false도 함께 준다(ADR-019 설계-3)".takeIf { seatMap.push.enabled },
                CONFIRM_MODE_KEY to " · sweep 아닌 만료 방식은 $CONFIRM_MODE_KEY=current도 함께 준다(ADR-015 §설계-5 규칙 1)".takeIf { confirm.mode != ConfirmMode.CURRENT },
                HoldGroupStartupCheck.ENABLED_KEY to HoldGroupStartupCheck.CURRENT_HINT.takeIf { holdGroup.enabled },
                COMPENSATION_MODE_KEY to " · current는 결제 시작이 없어 $COMPENSATION_MODE_KEY=none도 함께 준다(ADR-017 설계-4.2)".takeIf { compensation.mode.createsTasks },
                CLEANUP_MODE_KEY to " · lazy는 $CLEANUP_MODE_KEY=schedule도 함께 준다(ADR-014 코드 리뷰 CR14-1)"
                    .takeIf { hold.expiryMode == ExpiryMode.LAZY && hold.counterDrift.cleanup.mode != CleanupMode.SCHEDULE },
            ).mapNotNull { (key, hint) -> hint?.takeIf { key !in except } }.joinToString("")
        }

        private val TTL_MODES = setOf(SeatMapMode.TTL, SeatMapMode.REDIS)
    }
}
