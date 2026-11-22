# log — ADR-019 2단계 측정 (좌석 맵 조회 방식 비교)

> 명세: `requirement-spec.md`(합의 2026-11-22 · SPEC=1 · auto) · 브랜치 `feat/adr-019-measurement`(main aacacc572에서 · 로컬)

| 시각(KST) | 사건 | 결과 |
|-----------|------|------|
| 11-22 | 사용자 "merge 커밋으로 병합하고 2단계 측정 명세 시작하자" → PR #20 merge 커밋 병합(aacacc572) · 브랜치 생성 · 1단계에서 넘어온 입력: 명세 Q/A 6~8(지표 4 · 벽 찾기 + 공통 고정 부하 · SSE 축소 측정) · NEXT N00f(화면 나이를 클라이언트 쪽으로 잴지 · 동시 미스 합치기 · 1만 석 snapshot ≈ 700KB) · 직전 측정 선례 `docs/plans/2026-11-20/adr-018-measurement/` | 작업 폴더 생성 · 인터뷰 |
| 11-22 | 사전 확인: .164 NIC 1Gbps · .9 · .158 100Mbps · 앱 응답 압축 없음 → 1만 석 맵(≈700KB) 압축 없이 1Gbps에서 초당 약 170번이 네트워크 한계 · 인터뷰 3회(12문항 — `decisions.md`): PC k6 · 모든 셀 압축(기동 인자) · 1만 석 · 화면 나이 = 클라이언트 표본 비교 · 보는/고르는 사용자 · TTL 1 · 5초 · SSE 500 · 1,000 · 2,000 · 3회 · 12시간 · 한계 = 조회 p99 · 선점 p99 · 오류율 · 판정 = 헛선점 상한 안 부담 최소 · SSE 별도 판정 · 높음 · auto · 캠페인 시작 확인 → 명세 합의("합의, auto로 진행") · SPEC=1 · auto | task 01 착수 |
| 11-22 | task 01 로컬 스모크(PC · 임시 postgres 25435 · bootJar cc60cf3d8 트리 = main aacacc572 코드 · `--server.compression.enabled=true` · mime application/json · 1만 석 · k6 v2.4.0 constant-arrival 15초 · 스크립트 scratchpad/adr019m/ramp.js): 맵 identity 701,695B · gzip 54,085B(Content-Encoding gzip) · none 50 · 100 · 200 · 400/s → p99 134 · 130ms · 5.49s · 10.42s · 처리 49.8 · 99.5 · 132.6 · 137.0/s · 앱 CPU 430 · 811 · 1247 · 1285%(24스레드 PC) · ttl 5초 100 · 200/s → p99 2.2s · 302ms · 앱 CPU 880 · 1425% · 캐시 적중 4,436 · 정리(앱 종료 · 컨테이너 제거) · .164 대역은 하네스 스모크에서 | **가정 1 성립**(1Gbps 네트워크 한계 ≈ 2,300/s ≫ 앱 CPU 한계) · 관측: 캐시가 객체를 담아 요청당 CPU 그대로(직렬화 · gzip) → 사용자 결정 "둘 다 셀로 비교" · 재합의 Q/A 13(바이트 캐시 손잡이 · 11방식 · 리뷰 · blind) |
| 11-22 | 명세 재합의 반영(Q/A 13 · §1 · M7 · §4 · task 02a · 분기 표) · test-contract-bytes.md · docs 커밋 db47b8ea3 → task 02a: blind 워커(Opus · worktree · db47b8ea3 — adr019bytes/) ∥ 구현 워커(Opus · 본 작업 트리 · 커밋 안 함 — adr019bytesimpl/ · 로컬 CPU 비교 포함) 착수 | 워커 2 실행 중 |
| 11-22 17:4x | blind 워커 회수(Opus · 148,430+ 토큰 · worktree db47b8ea3 — 받은 HEAD aacacc572를 detach로 맞춤): adr019bytes/ 8파일 · 컨텍스트 10 · 실행 75 · 구현 없이 실패 32(압축 끔 ttl · redis · event의 Content-Encoding 단언 — 예상 원인) · 압축 켬 컨텍스트는 구현 없이도 통과(Tomcat이 응답을 압축 — 바이트 캐시 경로를 못 가려냄 · 이중 압축 방지 역할) · 해석 11(objects 기준 = 같은 DB의 두 번째 앱 · Accept-Encoding 목록 해석 등) · 미시험: redis 모드 초기화 · 잘못된 cache-form 값 · SSE · 묶음 · 대체 배정 경로 · 실패 수 32 ↔ 클래스 합 31(1개 차이 미확인) | 구현 회수 대기(복사는 구현 회수 뒤) |
| 11-22 18:3x | 구현 워커 회수(Opus · 180,949 토큰 · 17:32~18:33): SeatMapProperties cacheForm · SeatMapView(toBody — DB 읽기 · afterDbRead 직후 · 적재 전 JSON + gzip 한 번 · local · redis 제네릭 · Redis 키 seatmap-bytes:{회차} = "세대 시각 gzip-base64") · SeatMapController(bytes면 Content-Type · Vary · gzip 받으면 Content-Encoding gzip — Tomcat 10.1.44 CompressionConfig가 Content-Encoding 있으면 다시 압축 안 함 · 돌연변이로 확인) · application.yml cache-form: objects · adr019bytesimpl 30건 · 로컬 CPU(1만 석 · ttl 5초 · 압축 켬 · 200/s): objects 앱 CPU 1431% · p99 509ms ↔ bytes 99% · 77ms · bytes 1000/s 498% · p99 666ms · 응답 JSON 701,695B 둘 다 cmp 같음 · gzip 54,085 ↔ 54,079B(푼 본문 같음) · 전체 main-app 1548 · 실패 0 · 스킵 24 · 메인 판정: Redis gzip만 = 수용(k6 gzip · ponytail) · Accept text/html만 → bytes 200 ↔ objects 406 = 후보(계약 밖) · blind adr019bytes 복사 → 75/75 통과 · code 커밋 6db2422ff · blind worktree 정리 | 리뷰 1 준비 |
| 11-22 18:4x | task 02a 리뷰 루프 1 packet(OUT=/tmp/claude-1000/-home-jun-project-lab-backend-labs-commerce/0961cd42-5c49-4146-8c52-81561cdbcc92/scratchpad/adr019m/rv1 · base db47b8ea3 · **리뷰한 SHA 6db2422ff** · diff 1,855줄 · spec · 계약 + 1단계 계약 원문 · 미러 = 앱 · ADR-019 · gradle) · 보안 스캔 재스캔 0 → codex high ∥ Opus 리뷰어 | 리뷰 1 실행 중 |
| 11-22 19:0x | task 02a 리뷰 루프 1 회수: codex high 지적 3 + OQ 1 ∥ Opus(128,804 토큰) 낮음 4 + OQ 2 → 묶음 B1~B7(아래 ledger) · B2(Redis gzip만 ↔ Q/A 13) 사용자 질문 2회 → 재합의 2(Q/A 14~17: 전송 형태 축 · 셀 형태 하나만 담음 · 클라이언트 해제 · 파싱 지표 · 시간 상한 없음 — 사용자 "시간보단 … 실험의 신뢰도가 우선") · 명세 · test-contract-bytes 반영 | 재합의 반영 |

## 리뷰 ledger

| id | loop | source | 근거 | repro | impact | disposition | status |
|----|------|--------|------|-------|--------|-------------|--------|
| B1 | 1 | codex F1 · opus L-2 | SeatMapView.kt:213 · :33 · SeatMapController.kt:39 | 미정(수정 전 실패 시험으로 확인) | 가용성 | 채택 예정 — (3) 이번 변경 · (4) S6 · M7 | open |
| B2 | 1 | codex F2 | SeatMapView.kt:206 · :215 | 해당 없음 — 계약 ↔ 구현 차이(재합의 2로 계약을 바꿈) | 계약 | 재합의 2(Q/A 15) — 셀 형태 하나만 담음 · 구현을 새 계약에 맞춤 | open |
| B3 | 1 | codex F3 · opus OQ1 | SeatMapController.kt:47 | 해당 없음 — 기각 | 해당 없음 | 기각 — 모든 gzip 셀이 압축 켬이고 Tomcat도 q를 보지 않아 objects와 같음 · 계약 §2 'gzip이 있으면' | 정리 |
| B4 | 1 | opus L-1 | SeatMapView.kt:74 · :89 · :135-139 | 미정(수정 전 실패 시험으로 확인) | 가용성 | 채택 예정 — 잠재 · (3) 이번 변경 · (4) M7 같은 경로 | open |
| B5 | 1 | opus L-3 | SeatMapController.kt:36 | 미정(수정 전 실패 시험으로 확인) | 계약 | 채택 예정 — (4) M7(objects와 같음 — 406) | open |
| B6 | 1 | opus L-4 | SeatMapView.kt:143-145 · :171-179 | 코드로만 확인 — 문서(비교 지표 주의) | 검증 | 채택 — 명세 M8(서버 age는 형태 사이 비교에 안 씀) | fixed(문서) |
| B7 | 1 | codex OQ · opus OQ2 | SeatMapView.kt:206 · test-contract-phase1 §1 | 코드로만 확인 — 문서 | 문서 | 채택 — test-contract-bytes §3 Redis 키 · 값 | fixed(문서) |
| B-후 | 1 | 메인(앞 판정) | SeatMapController.kt:36 | — | — | 앞서 '후보'로 적은 Accept text/html 차이는 B5로 채택(판정 정정) | 정리 |

## 생략한 검증

## 완료 요약
