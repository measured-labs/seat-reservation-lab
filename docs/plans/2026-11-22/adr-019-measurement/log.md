# log — ADR-019 2단계 측정 (좌석 맵 조회 방식 비교)

> 명세: `requirement-spec.md`(합의 2026-11-22 · SPEC=1 · auto) · 브랜치 `feat/adr-019-measurement`(main aacacc572에서 · 로컬)

| 시각(KST) | 사건 | 결과 |
|-----------|------|------|
| 11-22 | 사용자 "merge 커밋으로 병합하고 2단계 측정 명세 시작하자" → PR #20 merge 커밋 병합(aacacc572) · 브랜치 생성 · 1단계에서 넘어온 입력: 명세 Q/A 6~8(지표 4 · 벽 찾기 + 공통 고정 부하 · SSE 축소 측정) · NEXT N00f(화면 나이를 클라이언트 쪽으로 잴지 · 동시 미스 합치기 · 1만 석 snapshot ≈ 700KB) · 직전 측정 선례 `docs/plans/2026-11-20/adr-018-measurement/` | 작업 폴더 생성 · 인터뷰 |
| 11-22 | 사전 확인: .164 NIC 1Gbps · .9 · .158 100Mbps · 앱 응답 압축 없음 → 1만 석 맵(≈700KB) 압축 없이 1Gbps에서 초당 약 170번이 네트워크 한계 · 인터뷰 3회(12문항 — `decisions.md`): PC k6 · 모든 셀 압축(기동 인자) · 1만 석 · 화면 나이 = 클라이언트 표본 비교 · 보는/고르는 사용자 · TTL 1 · 5초 · SSE 500 · 1,000 · 2,000 · 3회 · 12시간 · 한계 = 조회 p99 · 선점 p99 · 오류율 · 판정 = 헛선점 상한 안 부담 최소 · SSE 별도 판정 · 높음 · auto · 캠페인 시작 확인 → 명세 합의("합의, auto로 진행") · SPEC=1 · auto | task 01 착수 |
| 11-22 | task 01 로컬 스모크(PC · 임시 postgres 25435 · bootJar cc60cf3d8 트리 = main aacacc572 코드 · `--server.compression.enabled=true` · mime application/json · 1만 석 · k6 v2.4.0 constant-arrival 15초 · 스크립트 scratchpad/adr019m/ramp.js): 맵 identity 701,695B · gzip 54,085B(Content-Encoding gzip) · none 50 · 100 · 200 · 400/s → p99 134 · 130ms · 5.49s · 10.42s · 처리 49.8 · 99.5 · 132.6 · 137.0/s · 앱 CPU 430 · 811 · 1247 · 1285%(24스레드 PC) · ttl 5초 100 · 200/s → p99 2.2s · 302ms · 앱 CPU 880 · 1425% · 캐시 적중 4,436 · 정리(앱 종료 · 컨테이너 제거) · .164 대역은 하네스 스모크에서 | **가정 1 성립**(1Gbps 네트워크 한계 ≈ 2,300/s ≫ 앱 CPU 한계) · 관측: 캐시가 객체를 담아 요청당 CPU 그대로(직렬화 · gzip) → 사용자 결정 "둘 다 셀로 비교" · 재합의 Q/A 13(바이트 캐시 손잡이 · 11방식 · 리뷰 · blind) |

## 리뷰 ledger

| id | loop | source | 근거 | repro | impact | disposition | status |
|----|------|--------|------|-------|--------|-------------|--------|

## 생략한 검증

## 완료 요약
