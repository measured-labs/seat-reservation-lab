# log — 좌석 맵 재생성 합치기 · 쓰기 속도 (새 ADR)

> 명세: `requirement-spec.md`(작성 전) · 브랜치: 착수 때 main b476c2b84에서

| 시각(KST) | 사건 | 결과 |
|-----------|------|------|
| 12-04 | 사용자 "정리하고 다음 ADR 진행하자" → 정리: 재현 worktree wt-d1 `git worktree remove --force`(남은 6파일 = a7bfc4d4f와 diff 0 확인 뒤) · stash 2개(rv2 · rv3 pre-checkout — 이 세션이 만든 것) drop · 병합된 로컬 브랜치 2개 `git branch -d` · main b476c2b84 | 정리 끝 |
| 12-04 | 새 ADR 착수(NEXT N00g ② — 사용자 결정 2026-12-03) · 사전 확인(메인 — 실파일): `SeatMapView.kt:121-125` invalidate = 세대 올림 + 항목 삭제 · `:152-162` local = 미스면 각 요청이 DB 읽기 · 직렬화 · gzip(동시 미스 합치기 없음) · `SeatMapChanges.kt:54-57` 커밋 뒤 회차 무효화 · ADR-019 결과-5(event c(T) 4코어 = TTL bytes 2코어의 두 배 · 원인 미확인) · ADR 번호: 마지막 ADR-022(020 · 021 · 022는 가설 · 보류 문서) | 인터뷰 |
| 12-04 | 관측(ADR-019 캠페인 20261129-adr019-8747dcba · `summary19.json` app_metrics `seat.seatmap.requests` source): event-bytes-gzip 4코어 · 10코어 6회차 DB 재생성 5,313~5,523 · 캐시 31,684~31,894 · 앱 CPU 0.59~0.67 ↔ ttl1-bytes-gzip 2 · 10코어 628~651 · 0.15~0.21 ↔ none-gzip 37,205~37,207 · 3.88~3.95 · 선점 시도 1,200~1,201(성공 · 해제 수 미확인) → 재생성이 쓰기 수보다 수 배 많음(직접 계산 5,400 ÷ 1,200 ≈ 4.5 — 시도 수 기준 · 가설: 무효화 직후 동시 미스가 각자 재생성) | 인터뷰 입력 |
| 12-04 | 인터뷰 2회 7문항(번호 = ADR-020에 끼우고 밈 · 닫힌 ADR 참조 + 이동 메모 · 후보 넷 · 두 축 · W 안은 옛 맵 · 설계 + 1단계 · 높음 · auto · PR까지) · 외부 검색(single-flight · stale-while-revalidate · XFetch는 TTL용이라 제외) · 명세 작성 · 합의("합의, auto로 진행") · SPEC=1 · auto · 브랜치 feat/adr-020-seat-map-rebuild(main b476c2b84) | task 00 착수 — 번호 이동 워커 ∥ 메인 ADR 초안 |
| 12-04 | 번호 이동 워커(Opus · 본 작업 트리 · 커밋 안 함) 실행 · 메인 ADR-020 초안 `docs/adr/ADR-020-seat-map-rebuild.md`(문제 · 가설 · 설계-1~5 · 측정 계획 방향 · 결정 미정) · 설계 선검증 codex high(미러 OUT=/tmp/claude-1000/-home-jun-project-lab-backend-labs-commerce/0961cd42-5c49-4146-8c52-81561cdbcc92/scratchpad/adr020/dv1 · main-app/src/main · reconcile-core · ADR-019 · ADR-020 초안 · 1단계 계약 · spec · 보안 스캔 0 — 경쟁 순서 반례 요청) | 워커 · codex 실행 중 |
| 12-04 | 번호 이동 워커 회수(Opus · 110,286 토큰 · ~3분): git mv 3(022→023 · 021→022 · 020→021) · python 한 번 매핑(`ADR-02([0-2])(?!\d)` +1 · 메모 줄 · 과거 사실 줄 제외) · 닫힌 ADR 8 + 옮긴 3 + README · NEXT · 링크 34 존재 · 실행물 참조 0 · 남긴 것(과거 사실 · 애매): ADR-021:3 · ADR-023:11 · NEXT:7 · NEXT:51 · ADR-009:465(10-17 기록 행 — 11차 때도 안 고침) · 메인 확인: 닫힌 ADR 글자 diff = 숫자 0→1 2 · 1→2 18 · 2→3 19 + 12차 메모뿐 · ADR-019 diff = ADR-021 링크 1줄 + 메모 · 메인: README ADR 표 020 행 · Q5 행 `ADR-019, 020, 021` · NEXT ② 머리 정리 · docs 커밋 ba781de11 | 선검증 대기 |
| 12-04 | 설계 선검증 회수(codex high · rc 0 · results/codex.md 7,497B): 반례 6(D1~D6 — ledger) · 메인 판정: 6 모두 채택 · D2 · D3(R5 '같은 순간 전체 읽기와 같다'는 afterCommit 전 · 목록 가져간 뒤 신호로 깨짐)은 불변식 변경이라 사용자 확인 → '신호 기준 동등 + 안정 뒤 일치'(재합의 8) · D1 · D4 · D5 · D6은 설계 정정(재생성 직렬화 · (epoch, 세대) 합류 · 원자적 전이 · 상한 정정 · 실패 때 목록 되돌림) → spec R2 · R3 · R4 · R5 · §5-6 · ADR 설계-2 · 3 · 4 반영 | post-fix 재점검 ∥ blind 워커 |

## 요구 대조

<!-- req-check:v1 -->
| task | 원문 위치 | 요구 | 만든 곳 / 넘긴 곳 | 상태 |
|---|---|---|---|---|
| T00 | spec §0 Q/A 1 · §10 | 번호 이동 12차: 옛 020 → 021 · 021 → 022 · 022 → 023(파일 이름 · 제목 · 이동 메모 한 줄) | ba781de11(git mv 3 · 제목 · 12차 메모 11줄) | 닫음 |
| T00 | spec §0 Q/A 2 · §4 | 닫힌 ADR 000 · 001 · 002 · 010 · 011 · 012 · 013 · 019 — 참조 번호 + 이동 메모만(메모의 옛 번호 · 본문 다른 내용 무변경) | ba781de11 · 글자 diff 숫자 39건 + 메모 8줄뿐(log 위 행) | 닫음 |
| T00 | spec §4 · §10 | 과거 작업 폴더 · measurement-log 과거 행 · k6 결과는 그대로 · README · NEXT 현재 참조는 새 번호 | ba781de11(README 표 · Q5 · NEXT — 과거 폴더 · measurement-log · k6 diff 0) | 닫음 |
| T00 | spec §9 00 | ADR-020 설계 초안(문제 · 가설 · 후보 4 · 불변식 R2~R5 · 측정 계획 개요) | docs/adr/ADR-020-seat-map-rebuild.md(다음 docs 커밋) | 닫음 |
| T00 | spec §5 · §6 | 설계 선검증(codex — 경쟁 순서 반례) · 지적 반영 | | 열림 |

## 리뷰 ledger

| id | task | 루프 | 출처 | 근거 | repro | impact | need | 판정 | status |
|---|---|---|---|---|---|---|---|---|---|
| D1 | T00 | 선검증 | codex | ADR-020 설계-2 '새 재생성을 시작하거나' | 해당 없음 — 설계 문서 | 가용성 | 반드시 필요 | 채택 — 옛 세대 재생성 뒤 다음 재생성 하나를 기다림(R3) | fixed(설계) |
| D2 | T00 | 선검증 | codex | 설계-4 · spec R5 | 해당 없음 — 설계 문서 | 데이터 | 반드시 필요 | 채택 — 사용자 결정 재합의 8(신호 기준 동등 + 안정 뒤 일치) | fixed(설계) |
| D3 | T00 | 선검증 | codex | 설계-4 · SeatMapChanges.kt:31-35 · 63-68 | 해당 없음 — 설계 문서 | 데이터 | 반드시 필요 | 채택 — D2와 같은 결정 | fixed(설계) |
| D4 | T00 | 선검증 | codex | 설계-3 · spec R4 상한 | 해당 없음 — 설계 문서 | 계약 | 반드시 필요 | 채택 — 상한 정정(남은 재생성 + W 잔여 + 한 번 + 스케줄러 대기) | fixed(설계) |
| D5 | T00 | 선검증 | codex | 설계-4 · SeatMapView.kt:120-125 | 해당 없음 — 설계 문서 | 데이터 | 반드시 필요 | 채택 — 신호 · 재생성 시작을 회차 상태 하나의 원자적 전이로 · 실패 때 목록 되돌림 | fixed(설계) |
| D6 | T00 | 선검증 | codex | 설계-2 · SeatMapView.kt:78-82 · 134-160 | 해당 없음 — 설계 문서 | 데이터 | 반드시 필요 | 채택 — 합류 · 적재 · 전달 모두 (epoch, 세대) | fixed(설계) |
