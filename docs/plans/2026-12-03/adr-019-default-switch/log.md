# log — ADR-019 기본값 교체 (좌석 맵 조회 event-bytes-gzip)

> 명세: `requirement-spec.md`(합의 2026-12-03 · SPEC=1 · auto) · 브랜치 `feat/adr-019-default-switch`(main 89e1b6847에서 · 로컬)

| 시각(KST) | 사건 | 결과 |
|-----------|------|------|
| 12-03 | 사용자 "기본값 교체 작업 시작하자" → main 89e1b6847(PR #21 · #22 병합 뒤)에서 브랜치 · 작업 폴더 생성 · 입력: ADR-019 결정 절 후속(바꿀 것 `seat.seat-map.mode` event · `cache-form` bytes · 응답 압축 · `bytes-encoding`은 기본 gzip) · NEXT N00g ① · 선례 `docs/plans/2026-11-21/adr-018-default-switch/` | 사전 탐색 · 인터뷰 |
| 12-03 | 사전 확인(메인 — 실파일 · spec §0) · 인터뷰 1회 4문항(좌석 맵만 압축 · 거부 + 안내 · 테스트 프로필 none · 높음 · auto · 병합까지) → 명세 작성 · 합의("합의, auto로 진행") · SPEC=1 · auto · 설계 선검증 생략(새 동작 불변식 없음 — E1~E3 기존 강제 위치 `SeatMapStartupCheck.checkConfig` · `HoldStrategyStartupCheck.kt:72` 관문 · bytes 경로 계약 · E4 메시지 문구는 blind 7번) | task 01 ∥ task 02 착수 |
| 12-03 | docs 커밋 01924e40e(명세 · log · 요구 대조 표) → 구현 워커(Opus · 본 작업 트리 · 커밋 안 함 · 전체 시험 로그 scratchpad/t01-full.log) ∥ blind 워커(Opus · worktree · 기준 01924e40e · 구현 diff 미열람 · 로그 scratchpad/t02-blind.log) | 워커 2 실행 중 |
| 12-03 21:0x | blind 워커 회수(Opus · 176,879 토큰 · 20:45~20:55 · worktree agent-a9ba8eb33072b0e11 · 기준 01924e40e): adr019default 3파일 11건(Contract 4 · Boot 4 · Http 3 — test 프로필은 `spring.config.location=classpath:/application.yml`로 넘음 · Adr017 · 018 선례) · 구현 전 실행 exit 1 · 통과 4 · 실패 7 · 건너뜀 0 — 실패 7 모두 계약 원인(`expected: <EVENT> but was: <NONE>` · lazy 계열 '떴다' · gzip 요청 Content-Encoding=null · 교차 안내 없음) · 구현 전 통과 4 = 회귀 방지 · 대조(5-2 압축 꺼짐 · 5-6 비압축 · 5-6 대조 · 5-5 none + lazy) · 해석: §5 6 대상 = 404 오류 JSON(업무 API 성공 응답은 모두 2KB 미만) · §5 7 메시지는 lazy 정리 검사 하나뿐 · 위험 보고: `Adr019BytesDefaultObjectsTest`가 'ttl + 기본 objects'를 단언(P19_TTL 명시라 test 프로필 none이 막지 못함 — E5 충돌 가능 · 전체 시험에서 확인) · 명세 §3 test-contract-bytes 경로 정정 | 구현 회수 대기(복사는 구현 회수 뒤) |
| 12-03 21:5x | 구현 워커 회수(Opus · 208,230 토큰 · 20:44~21:48 · 커밋 안 함): 기본값 EVENT · BYTES(코드 · yml) · 앱 한 대 전제 · 서버 압축 안 켬 주석 · 테스트 프로필 none + **cache-form objects(진행 중 결정 — 명세 E5 '한 줄'과 다름: mode만 주는 1단계 시험 · `Adr019BytesDefaultObjectsTest` 단언을 지금 구성으로 지키려면 필요 · 단언 무변경 · 메인 수용)** · E4: 좌석 맵 거부 메시지에 확정 current · 묶음 끄기 조건부 안내(`Adr018ContractGapTest` ⑦ 단언 유지 — ADR-018 8f4acf614 선례 · SeatConfirmProperties 주입 · 판정식 무변경) · lazy 정리 검사 메시지 + `NONE_HINT` · 보상 메시지 2곳 + `NONE_HINT`(Flyway 끔에서 보상 @PostConstruct가 먼저 거부 — 실측) · 새 시험 SeatMapDefaultStartupHintTest 3(수정 전 3/3 실패 — `[seat.seat-map.mode=event 는 … sweep에서만 쓴다 …]` 등) · 고장 내기 2줄 → 2건 실패 · 관련 85 · 0 · 전체 `--rerun` exit 0 · 1891 · 실패 0 · 건너뜀 30 · 남긴 것: `SeatMapChanges.kt:17` 주석(금지 파일) · 시험 이름 · README:171 · `ops/expiry-mode-cutover/README.md:39`(T03 문서) | 회수 확인 |
| 12-03 22:0x | 메인 회수: diff 범위 확인(main 4파일 · yml 2 · 시험 주석 4 · 새 시험 1 — 동작 파일 diff 0 · check 조건식 무변경) · blind 3파일 본 트리 복사 → adr019default 11 + 힌트 3 = 14 · 실패 0 · 건너뜀 0(exit 0) · 고장 내기 재실행: `CompensationScheduling` `!= SWEEP` → `== SWEEP` → `Flyway 끔 · lazy · PG 주소 없음 — 첫 거부 메시지에 [seat.seat-map.mode=none]가 모두 있어야 한다` 실패 → 되돌림 확인 · code 커밋 86f397ac4(구현) · 424a42de2(blind 시험) · 합친 트리 `./gradlew cleanTest test --rerun` 백그라운드(scratchpad/t03-full.log) | 리뷰 루프 1 packet |

## 요구 대조

<!-- req-check:v1 -->
| task | 원문 위치 | 요구 | 만든 곳 / 넘긴 곳 | 상태 |
|---|---|---|---|---|
| T01 | spec §2 E1 · §9 01 | 코드 기본값 mode EVENT · cache-form BYTES (`SeatMapProperties.kt`) | SeatMapProperties.kt:14 · :20 · 86f397ac4 | 열림 |
| T01 | spec §2 E1 · §9 01 | `application.yml` mode event · cache-form bytes (코드와 같은 값) | application.yml:72 · :77 · 86f397ac4 | 열림 |
| T01 | spec §2 E2 · §4 | `server.compression` 키를 더하지 않음 | 86f397ac4 diff에 키 추가 0(주석 application.yml:65만) | 열림 |
| T01 | spec §2 E7 · §9 01 | `application.yml` 주석에 앱 한 대 전제(여러 대면 none · redis 명시) | application.yml:63-64 · SeatMapProperties.kt:8-10 · 86f397ac4 | 열림 |
| T01 | spec §2 E5 · §9 01 | `application-test.yml`에 `seat.seat-map.mode: none` 한 줄 | application-test.yml:17-19(+ cache-form objects — 진행 중 결정) · 86f397ac4 | 열림 |
| T01 | spec §2 E4 | 키 없이 좌석 맵 때문에 거부될 때 첫 거부 메시지(Flyway 켬 · 끔)에 `seat.seat-map.mode=none` 안내 | SeatMapStartupCheck.kt:44-46 · CompensationScheduling.kt:92 · :95 · :104 · 86f397ac4 | 열림 |
| T01 | spec §2 E4 | sweep 아닌 만료 방식을 안내하는 다른 기동 검사 메시지에 좌석 맵 안내 함께 | HoldStrategyStartupCheck.kt:288-289 · 86f397ac4 | 열림 |
| T01 | spec §2 E6 · §4 | 좌석 맵 동작 코드 · 판정 조건 무변경 | 86f397ac4 — SeatMapView · Changes · Push · 컨트롤러 · 변환기 diff 0 · check 조건식 diff 0 | 열림 |
| T01 | spec §8 가정 1 | 기본값 + 프로필 줄로 전체 테스트 통과(기존 단언 무변경) | 워커 전체 1891 · 0 · 30(86f397ac4 내용) · 합친 트리 재실행 중 | 열림 |
| T02 | spec §5 1 | blind: 코드 기본값 시험 | Adr019DefaultContractTest `5-1` · 424a42de2 | 열림 |
| T02 | spec §5 2 | blind: yml 바인딩 · server.compression 꺼짐 시험 | Adr019DefaultContractTest `5-2` 둘 · 424a42de2 | 열림 |
| T02 | spec §5 3 | blind: 키 없음 + sweep 기동 · gzip/비gzip 응답 · 무효화 · 캐시 source 시험 | Adr019DefaultHttpTest `5-3` · 424a42de2 | 열림 |
| T02 | spec §5 4 | blind: 키 없음 + lazy · lazy-sweep · derived 거부 · 안내 · 스키마 무변경 시험 | Adr019DefaultBootTest `5-4` 둘(Flyway 켬 · 끔) · 424a42de2 | 열림 |
| T02 | spec §5 5 | blind: mode=none 명시 + lazy 기동 시험 | Adr019DefaultBootTest `5-5` · 424a42de2 | 열림 |
| T02 | spec §5 6 | blind: 좌석 맵 밖 2KB 넘는 JSON 비압축 시험 | Adr019DefaultHttpTest `5-6` · `5-6 대조` · 424a42de2 | 열림 |
| T02 | spec §5 7 | blind: 교차 안내 시험 | Adr019DefaultContractTest `5-7` · Adr019DefaultBootTest `5-7` · 424a42de2 | 열림 |
| T02 | spec §9 02 | 기준 SHA 89e1b6847에서 해당 시험 실패 확인 | 01924e40e(코드 = 89e1b6847)에서 11 중 실패 7 · 모두 계약 원인 · 통과 4 = 회귀 방지 · 대조(log 21:0x) | 열림 |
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
