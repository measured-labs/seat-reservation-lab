# 요구사항 명세서 — ADR-019 좌석 맵 조회 기본값 교체(event + bytes)

> 작성일: 2026-12-03 · 작업 폴더: `docs/plans/2026-12-03/adr-019-default-switch/` · 브랜치 `feat/adr-019-default-switch`(main 89e1b6847 — PR #21 · #22 병합 위)

---

## 0. 요구사항 원문 (인터뷰 기록)

- 원문(2026-12-03): "기본값 교체 작업 시작하자" — ADR-019 §결정 후속 "기본값 교체는 별도 작업으로 한다(ADR-018 선례). 바꿀 것은 `seat.seat-map.mode` event · `seat.seat-map.cache-form` bytes · 응답 압축(`server.compression.enabled`, JSON 응답)이다. `seat.seat-map.bytes-encoding`은 기본이 이미 gzip이다." · NEXT N00g 다음 순서 ①.
- 사전 확인(메인 — 실파일):
  - `application.yml:66-77` mode none · cache-form objects · bytes-encoding gzip · push false · `server:`에 compression 없음. 코드 기본값 `SeatMapProperties.kt`도 NONE · OBJECTS · GZIP.
  - 만료 기본 `seat.hold.expiry-mode: sweep`(`application.yml:84`) — event가 기본 구성에서 뜬다.
  - event · 푸시는 sweep에서만 — `SeatMapStartupCheck.checkConfig`가 거부하고 메시지에 `seat.seat-map.mode=none` 안내가 이미 있다. Flyway 앞 관문(`HoldStrategyStartupCheck.kt:72`)에서도 부른다.
  - 테스트 프로필(`application-test.yml`)은 좌석 맵 모드를 정하지 않는다 — 기본값으로 돈다. lazy · lazy-sweep · derived를 쓰는 테스트 7파일(ADR-014 · 015 · 019 기동 시험 등).
  - 다른 기동 검사 메시지가 sweep 아닌 만료 방식을 안내한다(예: `HoldStrategyStartupCheck.kt:288` "expiry-mode=lazy-sweep·derived·sweep으로 띄워라") — 기본이 event면 그 안내대로 띄워도 좌석 맵 검사에 거부된다.
  - bytes + gzip은 서버 응답 압축과 상관없이 gzip을 받는 요청에 gzip 바이트를 그대로 낸다(2단계 리뷰 루프 4 E2 실행 재현 — 압축 끔 + bytes gzip = gzip · 계약 test-contract-bytes §1 · §2).
  - 앱 여러 대 compose(`k6/ADR-003 · 005 · 006 · 007 · 008/compose.two-apps.yml`)는 옛 SHA 이미지로 도는 측정용이다.
- Q/A (2026-12-03 · AskUserQuestion 1회 · 4문항 — `decisions.md`):
  1. 응답 압축 = **좌석 맵만** — 서버 전체 압축(`server.compression`)은 켜지 않는다. 좌석 맵은 바이트 캐시 gzip으로 압축된다. ADR 후속 목록과 다르게 정한 까닭(다른 API 응답이 바뀌지 않게 · 좌석 맵은 이미 gzip)을 README · NEXT에 적는다.
  2. 맞지 않는 구성(sweep 아닌 만료 방식 + 좌석 맵 키 없음) = **거부 + 안내** — 자동으로 none이 되지 않는다(ADR-015 · 017 · 018 기본값 교체와 같은 방식).
  3. 기존 테스트 = **테스트 프로필에서 none** — `application-test.yml`에 `seat.seat-map.mode: none` 한 줄. 새 기본값은 새 계약 테스트가 본다.
  4. stakes · 자율성 · 발행 = **높음 · auto · 병합까지**(결과 보고 뒤 push · PR · 병합).
- 재합의(2026-12-03 · 리뷰 루프 1 — `decisions.md`):
  5. 테스트 프로필 = **두 줄 유지**(`seat-map.mode: none` · `cache-form: objects`) — E5 안의 '한 줄'과 '기존 단언 무변경 · 지금과 같은 구성'이 충돌(cache-form 기본이 bytes가 되면 mode만 주는 1단계 시험이 bytes로 돌고 `Adr019BytesDefaultObjectsTest` '기본 objects' 단언이 깨짐) → 둘째를 지키는 쪽. '기본 objects' 이름의 시험이 프로필 값을 본다는 점은 시험 주석으로 밝힌다. Q/A 3 · E5 · 가정 1의 '한 줄'을 이것으로 읽는다.
- 재합의(2026-12-03 · 리뷰 루프 2 — `decisions.md`):
  6. 안내 사슬 = **공통 안내 하나로**: sweep 아닌 만료 방식일 때 붙는 안내를 함수 하나(`SeatMapStartupCheck.expiryHint`)로 만들고 좌석 맵 · 묶음 · 보상 · lazy 정리 · ADR-015 규칙 1 메시지가 같이 쓴다 — 어느 검사가 먼저 거부하든 안내를 모두 따르면 다시 거부되지 않게(E4).
- 재합의(2026-12-04 · 리뷰 루프 3 — `decisions.md`):
  7. E4의 보장 범위 = **좌석 전략 · 매수 방식(limit-strategy) · inject-app이 기본값일 때**. 그 밖 조합(예: limit-strategy=none · inject-app.enabled=true)은 ADR-015 규칙 2 · 5 등 다른 규칙이 따로 거부하며 공통 안내에 들지 않는다 — 코드 주석에 범위를 적고 NEXT 후보로 둔다. reconciler 프로필 메시지에는 공통 안내를 붙이지 않는다(E7).

---

## 1. 목표·대상 (필수)

seat-reservation-lab `main-app`에서 좌석 맵 조회의 기본값이 캐시 없음(`none` · `objects`)에서 변경 시 갱신 + 바이트 캐시(`event` · `bytes` · 담는 형태 `gzip`)로 바뀐다. 코드 기본값(`SeatMapProperties`)과 `application.yml`이 같은 값이고, 키를 주지 않은 앱은 좌석 맵을 앱 메모리 바이트 캐시에서 내며 gzip을 받는 요청에는 gzip으로 답한다. 서버 전체 응답 압축은 켜지 않는다. 맞지 않는 구성(sweep 아닌 만료 방식)을 키 없이 띄우면 `seat.seat-map.mode=none` 명시를 안내하며 거부한다.

## 2. 경계·불변식 (필수)

- E1 코드 기본값 = `application.yml` 값: mode = EVENT · cache-form = BYTES · bytes-encoding = GZIP · push.enabled = false · ttl · redis-timeout은 그대로(1s · 200ms). 한쪽만 바뀌지 않는다(Adr016 · 017 DefaultModeContractTest와 같은 대조).
- E2 서버 응답 압축은 기본으로 켜지지 않는다(`server.compression.enabled` 키를 더하지 않음 — Q/A 1). 키 없는 앱의 좌석 맵 GET은 `Accept-Encoding: gzip`이면 `Content-Encoding: gzip`이고, gzip을 받지 않는 요청에는 압축 없는 JSON이다. 어느 쪽이든 풀었을 때 본문은 같은 맵의 none 응답과 같은 JSON이다(1 · 2단계 계약 그대로).
- E3 명시 강제: 키 없이(기본 event) 만료 방식 lazy · lazy-sweep · derived로 띄우면 기동 거부. 자동으로 none이 되지 않는다(기존 강제 위치 `SeatMapStartupCheck.checkConfig`). 거부는 Flyway migrate 앞에서 일어나 스키마를 바꾸지 않는다(기존 관문 `HoldStrategyStartupCheck.kt:72`).
- E4 첫 거부 안내: 키 없이 띄운 기동이 좌석 맵 때문에 거부될 때, 어느 기동 경로(Flyway 켬 · 끔)든 첫 거부 메시지에 `seat.seat-map.mode=none` 안내가 있다. 다른 기동 검사의 거부 메시지가 sweep 아닌 만료 방식으로 띄우라고 안내하면 `seat.seat-map.mode=none`(또는 ttl · redis)도 함께 안내한다 — 안내대로 띄웠는데 다시 거부되는 일이 없게(ADR-018 기본값 교체 D7 선례). 판정 조건은 바꾸지 않는다.
- E5 기존 테스트의 단언은 바꾸지 않는다 — 테스트 프로필의 `seat-map.mode: none` 한 줄로 지금과 같은 구성에서 돈다. 이미 `seat.seat-map.*`를 명시한 테스트는 그대로(명시 값이 프로필보다 우선). '기본 none'이라 적힌 시험 주석은 사실에 맞게 고칠 수 있다(단언 아님).
- E6 좌석 맵 조회 · 무효화 · 캐시 · 응답 동작 코드는 바꾸지 않는다 — 설정 기본값 · 기동 검사 메시지 · 주석 · 문서만 바뀐다.
- E7 `reconciler` 프로필은 영향 밖(좌석 맵 기동 검사가 보지 않는다). 옛 SHA 이미지로 도는 측정 하네스는 영향 밖. 새 이미지를 앱 여러 대로 띄우면 event는 다른 대의 쓰기를 무효화하지 못한다(ADR-019 설계-4) — 기본값의 '앱 한 대 전제'를 `application.yml` 주석 · README에 적는다(여러 대면 `seat.seat-map.mode=none` 또는 redis를 명시).

## 3. 기준소스 (필수)

- ADR-019 §결정 · 설계-3(event는 sweep 전용) · 설계-4(앱 안 무효화) — `docs/adr/ADR-019-seat-map-query.md`(PR #21로 병합 — 닫힘, 읽기만).
- 계약: 1단계 `docs/plans/2026-11-22/adr-019-seat-map-query/test-contract.md` · 2단계 `docs/plans/2026-11-22/adr-019-measurement/test-contract-bytes.md`(경로 정정 2026-12-03 — blind 워커 보고).
- 선례: ADR-018 기본값 교체 `docs/plans/2026-11-21/adr-018-default-switch/`(테스트 프로필 끔 · 첫 거부 안내 · 다른 검사 메시지 함께 안내) · ADR-017 · 016 DefaultModeContractTest.
- 코드: `SeatMapProperties.kt` · `SeatMapStartupCheck.kt` · `HoldStrategyStartupCheck.kt`(관문 · 거부 메시지) · `application.yml` · `application-test.yml` · `config/application.properties`(키를 더하지 않는다 — Adr012 전제).

## 4. 금지영역 (필수)

- 닫힌 ADR(019 포함) · 마이그레이션 · mock-pg · reconciler-app · k6 하네스(k6/**) · 측정 결과 폴더 · 과거 작업 폴더.
- 좌석 맵 동작 코드(`SeatMapView` · `SeatMapChanges` · `SeatMapPush` · 컨트롤러 · 변환기) — 기본값 · 기동 검사 메시지 · 주석 밖은 바꾸지 않는다. 판정 조건 변경 금지.
- `server.compression` 키 추가 금지(Q/A 1). `config/application.properties`에 키 추가 금지.
- 기존 테스트 단언 변경 금지(필요해지면 멈추고 보고).
- docs 커밋 · code 커밋 분리 · 검증 출처를 커밋에 쓰지 않음 · AI 표기 금지.
- .164 · .9 · .158 상주 컨테이너 · PC NIC · `docker system prune` · sudo · study-note.

## 5. 검증 방법 (필수)

- 새 계약 테스트(blind 워커가 이 명세만 보고 작성 — 구현 diff 미열람):
  1. 코드 기본 mode = EVENT · cache-form = BYTES · bytes-encoding = GZIP · push false
  2. `application.yml` 바인딩이 1과 같음 · `server.compression.enabled`가 켜져 있지 않음
  3. 키 없음 + sweep(기본) → 기동 · 좌석 맵 GET: gzip 요청 → `Content-Encoding: gzip` · 풀면 none 응답과 같은 JSON / gzip 아닌 요청 → 압축 없는 같은 JSON / 앱을 거친 선점 뒤 다음 GET에 바로 보임(무효화) / 응답이 캐시에서 나옴(지표 source)
  4. 키 없음 + 만료 lazy · lazy-sweep · derived → 거부 · 첫 메시지에 `seat.seat-map.mode=none` · Flyway 켠 경로에서 스키마 무변경
  5. `seat.seat-map.mode=none` 명시 + lazy → 기동
  6. 좌석 맵이 아닌 2KB 넘는 JSON 응답이 gzip 요청에도 압축되지 않음(E2 — 다른 API 응답 형태 불변)
  7. E4 교차 안내: sweep 아닌 만료 방식을 안내하는 다른 기동 검사 거부 메시지에 좌석 맵 안내가 함께 있음
- 전체 테스트 `./gradlew cleanTest test`(실행 확인 — up-to-date 무실행 금지): 기존 main-app 1888 · 실패 0 · 건너뜀 30 + 새 테스트 · mock-pg 24 · reconciler 6, 실패 0.
- 스모크(로컬 앱 jar · postgres 컨테이너): ① 키 없이 기동 → 좌석 맵 GET gzip · 선점 뒤 반영 ② 키 없이 `--seat.hold.expiry-mode=lazy`(+ cleanup schedule) → 거부 메시지 확인 ③ ②에 `--seat.seat-map.mode=none` → 기동.
- diff self-review · 듀얼 리뷰 루프(≤ 3) · 반증 1회.

## 6. stakes (필수)

- 판정: **높음**(사용자 지정과 같음) — 공개 API인 좌석 맵 조회의 기본 경로가 캐시로 바뀌고(신선도 · 응답 헤더), 기동 계약(sweep 아닌 만료 방식의 기본 기동 거부)이 바뀐다. 변경 크기는 작다.
- 설계 선검증: 새 동작 불변식 없음 — E1~E3은 기존 강제 위치(`SeatMapStartupCheck.checkConfig` · `HoldStrategyStartupCheck.kt:72` 관문 · bytes 경로 계약)를 기본값으로 타는 것이다. E4 교차 안내는 메시지 문구라 blind 테스트 7번으로 확인한다(log 1행).

---

## 7. 자율성

- [x] auto (사용자 선택 2026-12-03 — '높음 · auto · 병합까지')
- [ ] lazy

**커밋과 push의 허가 범위**

- [ ] 매번 묻기
- [ ] 브랜치의 커밋 · push · PR 생성까지
- [x] 병합까지 — 결과 보고 뒤

## 8. load-bearing 가정

1. **테스트 프로필 한 줄(`seat-map.mode: none`)로 기존 테스트 기동이 모두 지금 구성으로 돈다** — 'test' 프로필은 `config/application.properties`가 모든 테스트 기동에 include한다(ADR-017 · 018에서 실증). 착수 직후 기본값 교체 + 프로필 줄만 넣고 전체 테스트로 실증한다. 깨지는 기동 경로(프로필을 안 타는 기동)가 나오면 멈추고 보고.
2. **키 없는 기본 구성(sweep)에서 bytes gzip 경로가 서버 압축 없이 2단계 계약대로 답한다** — 2단계 시험은 대부분 압축 켬 컨텍스트였다. 계약 테스트 3번과 스모크 ①로 착수 직후 확인한다.

## 9. task 분해

| task | 목표 | 의존 | acceptance |
|------|------|------|-----------|
| 01 | 기본값 교체(코드 · yml · 앱 한 대 전제 주석) · 테스트 프로필 none · 교차 안내 메시지(E4) | 합의 | 컴파일 · 가정 1 전체 테스트 |
| 02 | blind 계약 테스트(§5 1~7) | 합의 | 통과 · 기준 SHA 89e1b6847에서 해당 시험 실패(그린 위장 아님) |
| 03 | 로컬 스모크 3종 · 듀얼 리뷰 루프 · README · NEXT · 측정 로그(docs 커밋 분리) · push · PR · 병합 | 01 · 02 | 미해소 0 |

---

## 승인 상태

- [x] 필수 6칸 전부 기입
- [x] 사용자 합의 → SPEC=1(2026-12-03 — "합의, auto로 진행")
- [x] 자율성 선택 → auto(인터뷰 답)
