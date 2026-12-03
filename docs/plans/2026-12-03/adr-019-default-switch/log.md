# log — ADR-019 기본값 교체 (좌석 맵 조회 event-bytes-gzip)

> 명세: `requirement-spec.md`(합의 2026-12-03 · SPEC=1 · auto) · 브랜치 `feat/adr-019-default-switch`(main 89e1b6847에서 · 로컬)

| 시각(KST) | 사건 | 결과 |
|-----------|------|------|
| 12-03 | 사용자 "기본값 교체 작업 시작하자" → main 89e1b6847(PR #21 · #22 병합 뒤)에서 브랜치 · 작업 폴더 생성 · 입력: ADR-019 결정 절 후속(바꿀 것 `seat.seat-map.mode` event · `cache-form` bytes · 응답 압축 · `bytes-encoding`은 기본 gzip) · NEXT N00g ① · 선례 `docs/plans/2026-11-21/adr-018-default-switch/` | 사전 탐색 · 인터뷰 |
| 12-03 | 사전 확인(메인 — 실파일 · spec §0) · 인터뷰 1회 4문항(좌석 맵만 압축 · 거부 + 안내 · 테스트 프로필 none · 높음 · auto · 병합까지) → 명세 작성 · 합의("합의, auto로 진행") · SPEC=1 · auto · 설계 선검증 생략(새 동작 불변식 없음 — E1~E3 기존 강제 위치 `SeatMapStartupCheck.checkConfig` · `HoldStrategyStartupCheck.kt:72` 관문 · bytes 경로 계약 · E4 메시지 문구는 blind 7번) | task 01 ∥ task 02 착수 |

## 요구 대조

<!-- req-check:v1 -->
| task | 원문 위치 | 요구 | 만든 곳 / 넘긴 곳 | 상태 |
|---|---|---|---|---|
| T01 | spec §2 E1 · §9 01 | 코드 기본값 mode EVENT · cache-form BYTES (`SeatMapProperties.kt`) | | 열림 |
| T01 | spec §2 E1 · §9 01 | `application.yml` mode event · cache-form bytes (코드와 같은 값) | | 열림 |
| T01 | spec §2 E2 · §4 | `server.compression` 키를 더하지 않음 | | 열림 |
| T01 | spec §2 E7 · §9 01 | `application.yml` 주석에 앱 한 대 전제(여러 대면 none · redis 명시) | | 열림 |
| T01 | spec §2 E5 · §9 01 | `application-test.yml`에 `seat.seat-map.mode: none` 한 줄 | | 열림 |
| T01 | spec §2 E4 | 키 없이 좌석 맵 때문에 거부될 때 첫 거부 메시지(Flyway 켬 · 끔)에 `seat.seat-map.mode=none` 안내 | | 열림 |
| T01 | spec §2 E4 | sweep 아닌 만료 방식을 안내하는 다른 기동 검사 메시지에 좌석 맵 안내 함께 | | 열림 |
| T01 | spec §2 E6 · §4 | 좌석 맵 동작 코드 · 판정 조건 무변경 | | 열림 |
| T01 | spec §8 가정 1 | 기본값 + 프로필 줄로 전체 테스트 통과(기존 단언 무변경) | | 열림 |
| T02 | spec §5 1 | blind: 코드 기본값 시험 | | 열림 |
| T02 | spec §5 2 | blind: yml 바인딩 · server.compression 꺼짐 시험 | | 열림 |
| T02 | spec §5 3 | blind: 키 없음 + sweep 기동 · gzip/비gzip 응답 · 무효화 · 캐시 source 시험 | | 열림 |
| T02 | spec §5 4 | blind: 키 없음 + lazy · lazy-sweep · derived 거부 · 안내 · 스키마 무변경 시험 | | 열림 |
| T02 | spec §5 5 | blind: mode=none 명시 + lazy 기동 시험 | | 열림 |
| T02 | spec §5 6 | blind: 좌석 맵 밖 2KB 넘는 JSON 비압축 시험 | | 열림 |
| T02 | spec §5 7 | blind: 교차 안내 시험 | | 열림 |
| T02 | spec §9 02 | 기준 SHA 89e1b6847에서 해당 시험 실패 확인 | | 열림 |
| T03 | spec §5 | 로컬 스모크 3종 | | 열림 |
| T03 | spec §5 | 듀얼 리뷰 루프(≤ 3) | | 열림 |
| T03 | spec §2 E7 · §1 Q/A 1 | README(진행 상황 · ADR 표 · 구조 문단 · 앱 한 대 전제 · 서버 압축 안 켠 까닭) | | 열림 |
| T03 | spec §0 Q/A 1 · §9 03 | NEXT 갱신(N00g ① 완료 · 서버 압축 안 켠 까닭) | | 열림 |
| T03 | spec §9 03 | 측정 로그 1행 | | 열림 |
| T03 | spec §7 | push · PR · 병합(결과 보고 뒤) | | 열림 |

## 리뷰 ledger

## CS 이슈

## 생략한 검증

## 완료 요약
