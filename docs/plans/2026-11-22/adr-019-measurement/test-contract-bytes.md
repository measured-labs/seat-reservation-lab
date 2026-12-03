# 테스트 계약 — ADR-019 바이트 캐시 손잡이 (task 02a · 구현 워커 · blind 워커 공통)

> 정본: 이 작업의 `requirement-spec.md` Q/A 13 · M7, 그리고 1단계 계약(`docs/plans/2026-11-22/adr-019-seat-map-query/requirement-spec.md` §2 S1~S9 · S4′ · `test-contract.md`). 여기서는 바이트 캐시가 더하는 시험 접점만 정한다. 1단계 계약의 설정 · HTTP · 지표 · 시험용 훅 · 무효화 경로는 그대로다.

## 1. 설정 옵션

| 키 | 값 | 기본 |
|---|---|---|
| `seat.seat-map.cache-form` | `objects` · `bytes` | `objects` |
| `seat.seat-map.bytes-encoding` | `gzip` · `identity` (bytes일 때 담는 형태 — 재합의 2 Q/A 15) | `gzip` |

- `objects` = 1단계 그대로(캐시가 좌석 목록을 담고 응답마다 직렬화).
- `bytes` = 캐시가 맵을 DB에서 읽은 그 순간 만든 응답 바이트를 **`bytes-encoding` 형태 하나만** 담는다(gzip이면 gzip 바이트, identity면 JSON 바이트 — 앱 메모리 · Redis 모두). 요청이 다른 형태를 바라면 그때 변환한다(gzip을 담았는데 gzip을 받지 않는 요청 = 풀어서 · identity를 담았는데 gzip을 받는 요청 = 응답 압축 설정을 따른다). ttl · redis · event 세 모드에 적용된다. `none`에서는 담을 캐시가 없어 효과가 없다(응답 · 지표가 objects와 같다 — 기동은 된다).

## 2. HTTP (`GET /api/schedules/{scheduleId}/seats`)

- 응답 JSON의 모양 · 순서 · 값은 1단계 계약 §2 그대로다(필드 5개 · `seatId` 오름차순). `bytes`의 응답 본문(gzip이면 푼 것)은 같은 시점 `objects` 응답과 **바이트 단위로 같다**.
- 요청에 `Accept-Encoding: gzip`이 있으면 `Content-Encoding: gzip`으로 답하고, 본문을 한 번 풀면 위 JSON이다(두 번 압축되지 않는다). 없으면 압축 없는 JSON이다. `Content-Type`은 `application/json`이다.
- 위 두 줄은 `server.compression.enabled`가 켜져 있을 때와 꺼져 있을 때 모두 성립한다. 단 `bytes` + `bytes-encoding: identity`에서 gzip을 받는 요청은 §1대로 응답 압축 설정을 따른다(재합의 2 Q/A 15 — 2026-11-22 정정): 압축 끔이면 압축 없는 JSON · 압축 켬이면 Tomcat 규칙(`server.compression.min-response-size` 기본 2KB 미만 본문은 압축 없음 · 이상은 `Content-Encoding: gzip` 한 겹). 어느 쪽이든 두 번 압축되지 않고 `Content-Encoding`과 본문이 일치한다.
- 404(회차 없음 · 본문 `code` = `SEAT_NOT_FOUND`) · 0석 회차 `[]`는 1단계와 같다.

## 3. 캐시 동작

- Redis 키: objects = `seatmap:{회차}`(1단계) · bytes = `seatmap-bytes:{회차}`(값에 초기화 세대 · 읽기 시작 시각 · 담은 형태 · 본문 — 형식은 구현 세부). Redis 값이 손상됐으면(형식 · 길이 · 무결성 검사 실패) 캐시 적중으로 쓰지 않고 `seat.seatmap.redis.failures{op=get}`을 올린 뒤 DB로 200 — 손상된 본문을 그대로 내지 않는다(리뷰 B1). '손상'은 값의 칸 형식 · 길이 · 무결성만이 아니라 **본문 내용**도 본다(2026-11-23 · 사용자 결정): 본문(gzip이면 한 번 푼 것)이 §2의 응답 JSON(필드 5개 · `seatId` 오름차순 · 중복 없음 · objects와 같은 직렬화 바이트)이 아니면 손상이다 — JSON이 아님 · 필드가 틀림 · 순서가 틀림 · gzip이 끝까지 풀리지 않음 · 꼬리 검사 실패 모두. 이 검사는 한 인스턴스가 같은 값을 처음 볼 때 한 번 하고 그 뒤 적중에서는 다시 하지 않는다(내용 검사를 통과한 값만 적중으로 쓴다). 값은 **자기 회차**를 담는다 — 값에 실린 회차가 키의 회차와 다르면 손상이다(2026-11-23). 본문은 **크기에 상한**이 있다(1만 석 맵의 수십 배 — 값은 구현 세부 · identity는 담긴 JSON · gzip은 풀어 낸 크기) — 넘으면 끝까지 풀지 않고 손상이다. 무결성 검사는 본문만이 아니라 **값의 머리 칸(회차 · 세대 · 시각 · 형태 · 길이)도 덮는다** — 머리 칸 한 글자가 바뀐 값도 손상이다(2026-11-23 · 리뷰 루프 7). gzip 머리는 이 앱이 쓰는 형태(FLG 0 — 덧붙인 칸 없음)만 받는다 — 그 밖은 손상이다. 신뢰 경계는 명세 M9(이 앱만 쓴다 · 의도적 조작은 막지 않는다).
- `Accept`가 JSON을 받지 않는 요청(`Accept: text/html` 등)은 objects와 같게 406이다(리뷰 B5).
- `Accept`의 협상 결과(상태 코드 · `Content-Type`)는 어떤 `Accept`에서도 objects와 같다 — JSON 계열 구조 접미사 타입(`application/problem+json` · `application/vnd.x+json` 등)만 받는 요청은 objects처럼 200이고 `Content-Type`은 objects가 고르는 그 타입이다(§2의 `application/json`은 그 밖의 요청 · 리뷰 O1 — 2026-11-23). 이때도 bytes는 자기 형태 하나만 담는다(좌석 목록 캐시를 따로 채우지 않는다).

- 무효화(event — 쓰기 경로 커밋 뒤) · 세대 번호(무효화와 적재의 경합) · TTL(앱 `Clock` 기준 · 읽기 시작 시각부터) · Redis 초기화 세대 · Redis 실패 격리(DB로 200 + `seat.seatmap.redis.failures`) · loadtest 초기화의 전체 비움은 `objects`와 같다. 1단계 시험용 훅 `SeatMapTestHooks.afterDbRead`도 같은 자리(DB 읽기 직후 · 적재 전)에서 불린다.
- 지표 `seat.seatmap.requests`(`mode`, `source`) · `seat.seatmap.age`는 `objects`와 같은 규칙으로 센다.
- SSE 푸시(`/seats/stream`)의 snapshot · change는 캐시 형태와 무관하다.

## 4. 파일 경계

- **구현 워커**: `main-app/src/main/**` · `main-app/src/test/kotlin/com/jun/labs/seatreservation/adr019bytesimpl/**` · 기존 시험은 바꾸지 않는다(바꿔야 하면 멈추고 보고). `adr019bytes/`(blind)는 열지 않는다.
- **blind 워커**: `main-app/src/test/kotlin/com/jun/labs/seatreservation/adr019bytes/**`만 쓴다. `main-app/src/main/**`(단 `src/main/resources/application.yml`은 읽어도 된다) · `adr019bytesimpl/**` · `adr019impl/**`은 열지 않는다. 그 밖의 기존 시험 코드(`adr019/` 포함)와 지원 코드는 읽어도 된다.
