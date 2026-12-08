package com.jun.labs.seatreservation.service

import org.springframework.boot.context.properties.ConfigurationProperties
import java.time.Duration

/**
 * ADR-019 좌석 맵 조회 방식(`seat.seat-map.*` — 설계-2). 기본 event + bytes(담는 형태 gzip — ADR-019 §결정 · 기본값 교체 2026-12-03):
 * 앱 메모리에 응답 바이트를 담고, 맵을 바꾸는 쓰기의 커밋 뒤 그 회차를 무효화한다. 앱 한 대 전제(설계-4 — 다른 대의 쓰기는 무효화하지 못한다).
 * event · 푸시는 sweep 만료 방식에서만 뜬다(기동 검사 [com.jun.labs.seatreservation.service.impl.seatmap.SeatMapStartupCheck] — 설계-3 마지막 문단 · 자동으로 none이 되지 않고 거부).
 * 되돌림: `seat.seat-map.mode=none`. sweep 아닌 만료 방식: `seat.seat-map.mode=none`(또는 ttl · redis).
 * 앱 여러 대: `seat.seat-map.mode=none`(또는 redis — 대 사이에 맵 하나를 같이 본다). ttl은 앱 메모리 캐시라 대마다 따로 낡는다(다른 대의 쓰기를 TTL 동안 못 본다).
 */
@ConfigurationProperties("seat.seat-map")
data class SeatMapProperties(
    val mode: SeatMapMode = SeatMapMode.EVENT,
    /** ttl · redis의 캐시 수명 — 맵을 DB에서 읽기 시작한 시각부터 앱 Clock으로 잰다(설계-4) */
    val ttl: Duration = Duration.ofSeconds(1),
    /** redis 모드의 좌석 맵 전용 Redis 명령 · 연결 제한 시간 — 넘으면 실패로 세고 DB로 답한다(S6). 공용 `spring.data.redis.timeout`과 별개 */
    val redisTimeout: Duration = Duration.ofMillis(200),
    /** ttl · redis · event 캐시가 담는 것(ADR-019 2단계 Q/A 13). none에는 담을 캐시가 없어 효과가 없다 */
    val cacheForm: SeatMapCacheForm = SeatMapCacheForm.BYTES,
    /** bytes일 때 앱 메모리 · Redis에 담는 형태 하나(재합의 2 Q/A 15) — 요청이 다른 형태를 바라면 응답 때 바꾼다 */
    val bytesEncoding: SeatMapBytesEncoding = SeatMapBytesEncoding.GZIP,
    val push: Push = Push(),
    /** ADR-020 재생성 방식(설계-1) — mode event에서만 쓴다. 기본값(per-request · full · 0)이 아니면 기동 검사가 맞지 않는 조합을 거부한다(설계-5 — 자동 후퇴 없음) */
    val rebuild: Rebuild = Rebuild(),
) {
    data class Push(
        /** `GET /api/schedules/{id}/seats/stream`(SSE) — 끄면 엔드포인트가 없다(404) */
        val enabled: Boolean = false,
    )

    data class Rebuild(
        /** 언제 · 누가 다시 만드나 */
        val timing: RebuildTiming = RebuildTiming.PER_REQUEST,
        /** background의 재생성 간격 하한 W — 0이면 무효화 즉시. background에서만 쓴다(그 밖에서 0보다 크거나 음수면 기동 거부) */
        val minInterval: Duration = Duration.ZERO,
        /** 어떻게 만드나 */
        val build: RebuildBuild = RebuildBuild.FULL,
    )
}

/** ADR-020 `seat.seat-map.rebuild.timing` — 설정 값은 per-request | single-flight | background */
enum class RebuildTiming {
    /** 지금 그대로 — 미스를 만난 요청이 각자 다시 만든다 */
    PER_REQUEST,
    /** 회차마다 재생성 하나만 돈다 — 같은 (epoch, 세대) 이후 상태의 재생성을 기다리는 미스 요청은 그 결과를 함께 받는다(설계-2) */
    SINGLE_FLIGHT,
    /** 맵이 있으면 옛 맵을 바로 내고 재생성 하나가 뒤에서 돈다(설계-3) */
    BACKGROUND,
    ;

    /** 설정 값 표기 */
    val key: String get() = name.lowercase().replace('_', '-')
}

/** ADR-020 `seat.seat-map.rebuild.build` — 설정 값은 full | patch */
enum class RebuildBuild {
    /** DB에서 회차 전체를 읽는다 */
    FULL,
    /** 마지막 맵에서 신호된 좌석만 다시 읽어 고친다(설계-4) */
    PATCH,
    ;

    /** 설정 값 표기 · 지표 태그 값 */
    val key: String get() = name.lowercase()
}

enum class SeatMapMode {
    /** 캐시 없음(베이스라인) */
    NONE,
    /** 앱 메모리에 회차별 맵을 TTL 동안 둔다 */
    TTL,
    /** Redis에 둔 맵 하나를 앱 여러 대가 같이 본다 — TTL로만 낡음을 막는다(쓰기 무효화 없음) */
    REDIS,
    /** 앱 메모리 캐시 + 맵을 바꾸는 쓰기의 커밋 뒤 그 회차를 무효화한다(sweep 전용) */
    EVENT,
    ;

    /** 지표 태그 값 */
    val tag: String get() = name.lowercase()
}

enum class SeatMapCacheForm {
    /** 좌석 목록을 담고 응답마다 JSON으로 직렬화한다(응답 압축은 서버 설정대로) */
    OBJECTS,
    /** 맵을 DB에서 읽은 그 순간 만든 응답 바이트([SeatMapBytesEncoding] 형태 하나)를 담고 그대로 낸다 */
    BYTES,
}

enum class SeatMapBytesEncoding {
    /** gzip 바이트를 담는다 — gzip을 받는 요청엔 그대로(Content-Encoding: gzip) · 받지 않는 요청엔 풀어서 */
    GZIP,
    /** JSON 바이트를 담는다 — 압축은 서버 응답 압축 설정을 따른다(켜져 있으면 Tomcat이 · 꺼져 있으면 JSON 그대로) */
    IDENTITY,
}
