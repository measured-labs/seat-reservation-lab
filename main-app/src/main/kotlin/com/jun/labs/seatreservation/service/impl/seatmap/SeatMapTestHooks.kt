package com.jun.labs.seatreservation.service.impl.seatmap

/**
 * 시험 전용 접점(순서 경합 · 검사 횟수) — 운영에서는 모두 null이다(부르는 비용 = volatile 읽기 한 번). 시험은 끝날 때 null로 되돌린다.
 * - [afterDbRead]: 좌석 맵 GET이 DB를 읽은 직후 · 캐시에 넣기 전(세대 번호 경합). ttl · event는 재생성 한 번마다 그 재생성을 하는 스레드에서 직렬화 · 적재 전에 한 번(ADR-020 —
 *   single-flight면 합류한 요청에서는 불리지 않는다)
 * - [afterSnapshotRead]: SSE 연결이 첫 맵을 DB에서 읽은 직후 · `snapshot`을 보내기 전(구독 먼저 · 첫 맵 · 쌓인 변경 순서)
 * - [beforeContentCheck]: Redis에서 꺼낸 bytes 값(형태 무관)의 본문 내용을 검사하기 직전(값마다 처음 한 번만 검사하는지 — SeatMapView.bytesInRedis)
 * - [readStarted]: single-flight · background 재생성이 W 기준(마지막 재생성 시작)을 기록할 때 — 회차 상태의 잠금 안에서 기록한 그 값(System.nanoTime)을 넘긴다(ADR-020 재생성 시작 간격 · W)
 * - [afterMiss]: ttl · event 앱 메모리 조회가 캐시 미스로 판정한 직후 · 재생성을 시작하거나 합류하기 전(ADR-020 — 미스와 재생성 시작 사이 경합)
 * - [afterSignal]: event 무효화가 세대를 올린 직후 · 항목을 지우기 전(per-request · single-flight — ADR-020 신호와 지우기 사이 경합)
 */
object SeatMapTestHooks {
    @Volatile var afterDbRead: ((scheduleId: Long) -> Unit)? = null
    @Volatile var afterSnapshotRead: ((scheduleId: Long) -> Unit)? = null
    @Volatile var beforeContentCheck: ((scheduleId: Long) -> Unit)? = null
    @Volatile var readStarted: ((scheduleId: Long, nanos: Long) -> Unit)? = null
    @Volatile var afterMiss: ((scheduleId: Long) -> Unit)? = null
    @Volatile var afterSignal: ((scheduleId: Long) -> Unit)? = null
}
