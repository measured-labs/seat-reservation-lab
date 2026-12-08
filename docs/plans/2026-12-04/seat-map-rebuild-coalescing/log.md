# log — 좌석 맵 재생성 합치기 · 쓰기 속도 (새 ADR)

> 명세: `requirement-spec.md`(합의 2026-12-04) · 브랜치: 착수 때 main b476c2b84에서

| 시각(KST) | 사건 | 결과 |
|-----------|------|------|
| 12-04 | 사용자 "정리하고 다음 ADR 진행하자" → 정리: 재현 worktree wt-d1 `git worktree remove --force`(남은 6파일 = a7bfc4d4f와 diff 0 확인 뒤) · stash 2개(rv2 · rv3 pre-checkout — 이 세션이 만든 것) drop · 병합된 로컬 브랜치 2개 `git branch -d` · main b476c2b84 | 정리 끝 |
| 12-04 | 새 ADR 착수(NEXT N00g ② — 사용자 결정 2026-12-03) · 사전 확인(메인 — 실파일): `SeatMapView.kt:121-125` invalidate = 세대 올림 + 항목 삭제 · `:152-162` local = 미스면 각 요청이 DB 읽기 · 직렬화 · gzip(동시 미스 합치기 없음) · `SeatMapChanges.kt:54-57` 커밋 뒤 회차 무효화 · ADR-019 결과-5(event c(T) 4코어 = TTL bytes 2코어의 두 배 · 원인 미확인) · ADR 번호: 마지막 ADR-022(020 · 021 · 022는 가설 · 보류 문서) | 인터뷰 |
| 12-04 | 관측(ADR-019 캠페인 20261129-adr019-8747dcba · `summary19.json` app_metrics `seat.seatmap.requests` source): event-bytes-gzip 4코어 · 10코어 6회차 DB 재생성 5,313~5,523 · 캐시 31,684~31,894 · 앱 CPU 0.59~0.67 ↔ ttl1-bytes-gzip 2 · 10코어 628~651 · 0.15~0.21 ↔ none-gzip 37,205~37,207 · 3.88~3.95 · 선점 시도 1,200~1,201(성공 · 해제 수 미확인) → 재생성이 쓰기 수보다 수 배 많음(직접 계산 5,400 ÷ 1,200 ≈ 4.5 — 시도 수 기준 · 가설: 무효화 직후 동시 미스가 각자 재생성) | 인터뷰 입력 |
| 12-04 | 인터뷰 2회 7문항(번호 = ADR-020에 끼우고 밈 · 닫힌 ADR 참조 + 이동 메모 · 후보 넷 · 두 축 · W 안은 옛 맵 · 설계 + 1단계 · 높음 · auto · PR까지) · 외부 검색(single-flight · stale-while-revalidate · XFetch는 TTL용이라 제외) · 명세 작성 · 합의("합의, auto로 진행") · SPEC=1 · auto · 브랜치 feat/adr-020-seat-map-rebuild(main b476c2b84) | task 00 착수 — 번호 이동 워커 ∥ 메인 ADR 초안 |
| 12-04 | 번호 이동 워커(Opus · 본 작업 트리 · 커밋 안 함) 실행 · 메인 ADR-020 초안 `docs/adr/ADR-020-seat-map-rebuild.md`(문제 · 가설 · 설계-1~5 · 측정 계획 방향 · 결정 미정) · 설계 선검증 codex high(미러 OUT=/tmp/claude-1000/-home-jun-project-lab-backend-labs-commerce/0961cd42-5c49-4146-8c52-81561cdbcc92/scratchpad/adr020/dv1 · main-app/src/main · reconcile-core · ADR-019 · ADR-020 초안 · 1단계 계약 · spec · 보안 스캔 0 — 경쟁 순서 반례 요청) | 워커 · codex 실행 중 |
| 12-04 | 번호 이동 워커 회수(Opus · 110,286 토큰 · ~3분): git mv 3(022→023 · 021→022 · 020→021) · python 한 번 매핑(`ADR-02([0-2])(?!\d)` +1 · 메모 줄 · 과거 사실 줄 제외) · 닫힌 ADR 8 + 옮긴 3 + README · NEXT · 링크 34 존재 · 실행물 참조 0 · 남긴 것(과거 사실 · 애매): ADR-021:3 · ADR-023:11 · NEXT:7 · NEXT:51 · ADR-009:465(10-17 기록 행 — 11차 때도 안 고침) · 메인 확인: 닫힌 ADR 글자 diff = 숫자 0→1 2 · 1→2 18 · 2→3 19 + 12차 메모뿐 · ADR-019 diff = ADR-021 링크 1줄 + 메모 · 메인: README ADR 표 020 행 · Q5 행 `ADR-019, 020, 021` · NEXT ② 머리 정리 · docs 커밋 ba781de11 | 선검증 대기 |
| 12-04 | 설계 선검증 회수(codex high · rc 0 · results/codex.md 7,497B): 반례 6(D1~D6 — ledger) · 메인 판정: 6 모두 채택 · D2 · D3(R5 '같은 순간 전체 읽기와 같다'는 afterCommit 전 · 목록 가져간 뒤 신호로 깨짐)은 불변식 변경이라 사용자 확인 → '신호 기준 동등 + 안정 뒤 일치'(재합의 8) · D1 · D4 · D5 · D6은 설계 정정(재생성 직렬화 · (epoch, 세대) 합류 · 원자적 전이 · 상한 정정 · 실패 때 목록 되돌림) → spec R2 · R3 · R4 · R5 · §5-6 · ADR 설계-2 · 3 · 4 반영 | post-fix 재점검 ∥ blind 워커 |
| 12-04 | docs 커밋 686981127(ADR-020 초안 · 명세 · 기록) · 진행 중 결정: 인터페이스 고정(spec §10 — 설정 값 표기 · 지표 이름 5 · afterDbRead는 모든 재생성 DB 읽기 직후) · docs 커밋 fc48f21dd · post-fix 재점검 codex high(OUT=…/scratchpad/adr020/dv2) ∥ blind 워커(Opus · sparse worktree scratchpad/wt-blind20 · 기준 fc48f21dd · 구현 diff 없음) · 디스크 여유 11G | 재점검 · blind 실행 중 |
| 12-04 | post-fix 재점검 회수(codex high · results/codex.md): '재점검 이상 없음' — 반례 유형 (1)~(6) 모두 막힘 · 추가 요청 4경우(끝없는 대기 · 되돌림과 새 신호 겹침 · background 역순 적재 · patch 기준 맵과 되돌린 목록) 새 반례 없음 → 설계 선검증 마감 | 구현 워커 T01 |
| 12-04 | blind 워커 회수(Opus · 178,941 토큰 · ~14분 · wt-blind20 · 기준 fc48f21dd): adr020/ 6파일 29건 · 구현 전 실행 실패 25 · 통과 4(R1 2 · R1 yml · R6 허용 조합 — 지금은 모르는 키 무시) · 건너뜀 0 · 실패 25 모두 계약 원인(DB 읽기 6 expected 1 · 키 바인딩 없음 · 지표 없음 · 조회가 재생성을 기다림 등) · 메인 XML 재계산 29 · 25 · 0 일치 · 해석 8곳(기본 조합 새 지표 단언 안 함 · joined = N−1 · 실패 주입 = afterDbRead 예외 · background 실패 재예약은 다음 무효화 · 신호 실패 = 푸시 예외 · R6 메시지는 키 이름만 · W 기간 넓게 · 비움 뒤 무효화는 예약 안 함) · 남김: 통과 4건 고장 내기는 구현 뒤 메인이 | 구현 회수 뒤 본 트리 복사 |
| 12-04 | 구현 워커 T01 회수(Opus · 222,824 토큰 · 11:40~12:13 · 커밋 안 함): SeatMapProperties rebuild(timing · minInterval · build · enum key 표기) · yml 같은 값 · SeatMapStartupCheck.checkRebuild(checkConfig 끝 — Flyway 앞 관문 · @PostConstruct 공통 · 기본값이면 바로 반환 · 거부 순서 W<0 → mode≠event → patch + per-request → W>0 + background 아님 · expiryHint 무변경) · SeatMapView: generations → states(RebuildState — @Synchronized signal · startOrJoin · finish · 세대 0이면 retire) · coalesced(atOrAfter (epoch, 세대) 합류 · 옛 재생성 뒤 다시 봄 · finally 완료) · 지표 event에서만(rebuilds build=full · duration · joined · failures(404 제외) · stale 이름만) · 합류 응답은 requests source=db · background = 지금 single-flight와 같음 · patch = 지금 full과 같음 · 새 시험 adr020impl 6클래스 13 · 워커 실행 adr020impl + adr019* 500 · 0 · 건너뜀 6 · 고장 내기 5건 · **가정 1 실증: 같은 부하 무효화 140번 → 재생성 per-request 1,130 · single-flight 141(합류 987)** · 메인 회수: diff 범위 main 5파일(동작 = SeatMapView · SeatMapStartupCheck) + adr020impl · blind 6파일 본 트리 복사(diff -r 같음) · adr020impl 13 · 0 · 0 · blind 29 중 실패 17 = background 4 · patch 13(T02 · T03 범위 — SingleFlight · Startup · Default 통과) · 메인 고장 내기(python — atOrAfter epoch 비교 제거 · grep 1) → Adr020SingleFlightTest epoch 시험 · SeatMapSingleFlightTest epoch 시험 2 실패 → 백업 복구 cmp 같음 · 판단: 합류 응답 source=db 수용(요청 총수 유지 · DB 읽기 수는 rebuilds) · failures 404 제외 수용 · Duration 표기 PT 꼴 수용 · code 커밋 e7a97554d(T01) · 708c7f9f1(blind 시험) | T02 · T03 |
| 12-04 | 구현 워커 T02(Opus · 본 트리 · 기준 708c7f9f1 · background + W · blind 시험 수정 금지) 실행 | T02 실행 중 |
| 12-04 | 구현 워커 T02 회수(Opus · 213,952 토큰 · 12:18~13:04): SeatMapView만(+175 −35) — background면 무효화가 맵을 지우지 않고 세대 올림 + 예약(RebuildState.signal → scheduleIfStale · 잠금 하나) · 조회는 이 epoch 맵이 있으면 즉시(낡았으면 stale +1 · 예약 없으면 ensureScheduled) · 없으면 single-flight · startBackground(예약 풀고 진행 중 없음 · 낡음일 때만) · finish(성공이면 다시 낡았을 때 재예약 · 실패는 다음 무효화 · 낡은 조회가 재예약) · store: background는 epoch 같고 담긴 맵보다 오래되지 않을 때 담음 · 단일 스레드 ScheduledExecutor(데몬 seatmap-rebuild · background일 때만 · 거부 = failures · `단순화:` 주석) · @PreDestroy shutdownNow · lastStart는 System.nanoTime · 새 시험 SeatMapBackgroundTest 9 · 워커 실행 538 · 실패 13(blind patch — T03) · 고장 내기 4 · 반복 3회 14/14 · 메인 회수: adr020impl 22 · 0 · 0 · blind 29 중 실패 13 = patch만(SingleFlightPatch 4 · ObjectsPatch 5 · BackgroundPatch 4) · 메인 고장 내기(python — W delay → 0L · grep 1) → Adr020BackgroundTest W 상한 · SeatMapBackgroundTest 예약 합치기 2 실패 → 백업 복구 cmp 같음 · 리뷰 후보 메모: background 스레드가 Error(OOM 등)도 잡아 warn만 남김 · 무효화가 맵을 지우지 않아 조회된 회차 맵이 비움 전까지 남음 · code 커밋 d7b8b4cce | T03 |
| 12-04 | 구현 워커 T03 회수(Opus · 205,797 토큰 · 13:08~13:39): SeatMapView RebuildState에 patch 상태(base 좌석 목록 · epoch · 신호 실패 표시 · pending · fullNeeded) — signal(seatIds) 세대 + 좌석 같은 잠금 · start가 (epoch, 세대) + 목록 + base 함께 가져감(그 자리에서 비움) · finish(kept): 담았으면 새 base · 아니면 목록 · fullNeeded 되돌림 · full로 돌아감: base 없음 · epoch 다름 · 신호 실패 표시 바뀜 · 좌석 모르는 무효화 · 맵에 없는 좌석(이분 탐색) · 다시 안 읽힌 좌석은 뺌 · patch 지표는 patch 구성에서만 · SeatMapChanges deliver → invalidate(s, seatIds) · guarded catch → view.signalFailed() · 쓰기 경로 호출부 무변경 · 새 시험 SeatMapPatchTest 12 · **가정 2 실증: 조합 3 × 30회 무작위(쓰기 3 × 20 · 조회 2 · 재생성 도중 쓰기) 안정 맵 = 전체 읽기 바이트 30/30 × 3** · 워커 실행 550 · 실패 2(blind Adr020BackgroundPatchTest '맵에 없는 좌석' · '전체 비움 뒤' 전제 단언) · 메인 판정: 시험 순서 결함 확인(Adr020PatchTest.kt:89-90 · :106-107 — `hold` 뒤 p0 읽음 · background W 0은 무효화 때 곧바로 재생성해 응답 전 셀 수 있음) → blind 시험 2곳 순서만 고침(p0를 쓰기 전에 · 단언 무변경 — 시험 오류 정정) · 메인 실행 adr020impl 34 · 0 · 0 · adr020 29 · 0 · 0 · 메인 고장 내기(python — finish의 pending.addAll(t.seats) 주석 처리 · grep 1) → 5 실패(blind SingleFlightPatch R5 일치 · 되돌림 2 · 가정 2 둘) → 백업 복구 cmp 같음 · MUT 0 · 후보 메모: 신호 실패 표시가 회차를 가리지 않음(실패 한 번 → 모든 회차 다음이 full) · 빈 목록 patch도 seatsIn 한 번 · code 커밋 721cb27ff · 시험 정정 커밋 f9ac730e5 | T05 |
| 12-04 | docs 커밋 5f20dd6dd · 전체 `cleanTest test --rerun` 백그라운드(scratchpad/t05-full.log) ∥ 리뷰 루프 1 packet(OUT=/tmp/claude-1000/-home-jun-project-lab-backend-labs-commerce/0961cd42-5c49-4146-8c52-81561cdbcc92/scratchpad/adr020/rv1 · base fc48f21dd · **리뷰한 SHA 5f20dd6dd** · diff 2,477줄 19파일 · 미러 = main-app · reconcile-core · docs/adr · ADR-019 계약 2 · spec · gradle — ledger · NEXT · measurement-log · k6 제외 · 보안 스캔: 키 패턴 오탐 1(disk-measurement) · 내부 IP 2곳 가림 · 홈 경로 0 · password 류 오탐 2(시험 변수 이름)) → codex high ∥ Opus 리뷰어 | 리뷰 1 · 전체 시험 실행 중 |
| 12-04 | 전체 `cleanTest test --rerun`(5f20dd6dd 코드) BUILD SUCCESSFUL 46분 53초 · main-app XML 372 · 1975(= 1912 + 63) · 실패 0 · 건너뜀 30 · mock-pg 24 · 0 · reconciler 6 · 0 · 리뷰 루프 1 회수: codex high 지적 3 ∥ Opus(188,411 토큰) 지적 4(R2~R5 깨지는 순서 못 찾음) → ledger E1~E7 · 사용자 결정 3(합류 source=cache · 멈춤은 다음 ADR · R1 = 기존 지표 불변 + 새 지표 허용 — 재합의 9~11) · 수정 워커(Opus · 본 트리 · A1 · A2 · A3 · A6) · 메인 문서: ADR 설계-2 '같거나 그 뒤' · 합류 source · 멈춤 한계 문단 · 명세 R1 · R8 · 재합의 9~11 | 수정 워커 실행 중 |
| 12-04 | 수정 워커 회수(Opus · 148,763 토큰 · 16:05~16:26): 시험 훅 3(beforeRebuild · afterMiss · afterSignal — 운영 null) · **G1 재현(기준 코드 실패: `마지막 재생성 시작 + W가 이미 지났다 — 곧바로 재생성한다(999ms · W 1000ms)`) → lastStart를 fly() 첫 줄 readStarted()로(DB를 읽으러 간 재생성만)** · **G2 재현(`PER_REQUEST: … 같은 상태로 다시 읽지 않는다 expected 2 but was 3` · single-flight도) → invalidate가 지금 stamp와 같은 항목은 두고 오래된 것만 지움(computeIfPresent · background는 지우지 않음 유지)** · G3 시작 간격(beforeRebuild) ≥ W − 10ms · 쓰기 중 재생성 ≥ 1 · 시간 상한 단언 제거(출력만) · G4 다른 회차 재생성으로 스케줄러를 잡아 결정적 · G5 pr > sf · 워커 실행 555 · 0 · 건너뜀 6 · adr020impl 3회 39 · 0 · 가정 1: sf = 무효화 + 1(244→245 등) · 고장 내기 3 · 메인: adr020impl 39 · 0 · 0 · adr020 29 · 0 · 0 · 메인 고장 내기(python — G2 수정을 remove로 되돌림 · MUT 2) → SeatMapRebuildCountTest G2 시험 실패 → 복구 cmp 같음 · code 커밋 98b38834f | 리뷰 루프 3 |
| 12-04 | 리뷰 루프 3(마지막 · OUT=…/scratchpad/adr020/rv3 · **리뷰한 SHA 066d5f32a**) 회수: codex high 지적 3 ∥ Opus(207,372 토큰 · R2~R5 깨지는 순서 없음) 지적 5 → ledger K1~K8 · 채택 3(K1 per-request 무효화 동작 변경 — R1 · K2 · K3 시험 실행 지연 의존 — 루프 2 수정이 만든 것) · 후보 3 · 기각 2 · 루프 3 새 채택 3 → 규칙상 review unresolved → 사용자 결정 '고친 곳만 재점검 후 닫음'(user override) · 돌던 전체 시험(066d5f32a 코드)은 코드가 바뀌므로 중단(TaskStop — 데몬 유휴 확인) · 수정 워커(Opus · 본 트리) | 수정 워커 실행 중 |
| 12-04 | 수정 워커 회수(Opus · 128,951 토큰 · 14:38~15:12): A1 합류 응답 fromCache(SeatMapView.kt:305) · KDoc · 새 source 시험 2 · A2 W 반영 주기 시험(W 300ms · 50ms 간격 1.5초 — 실측 재생성 5 · 반영 309~312ms) · A3 `pr >= 2 * sf`(실측 약 8배) · A6 `단순화:` 주석 2 · 워커 실행 553 · 0 · 건너뜀 6 · 고장 내기 3(A1 · 진짜 debounce · per-request를 single-flight로) · 메인: KDoc '끝없이 기다리는 요청이 없다' → 전제 명시(주석 한 줄 — 메인) · 실행 adr020impl 37 중 **실패 1(SeatMapPatchTest 가정 2 background — :127)** · adr020 29 · 0 · 메인 고장 내기(합류 → fromDb · MUT 1) → SeatMapSingleFlightTest source 시험 실패 → 복구 cmp 같음 · SeatMapPatchTest 4회 반복: 1회 실패(`round 25 — 다시 읽어도 같다 — Array sizes differ 4578 vs 4579`) → **간헐 실패 — 시험 경쟁(훅 쓰기가 writing=false 뒤 도착) 또는 구현 결함 미판별** → 진단 워커(Opus · 실행으로 가림 · 10회 반복) | 진단 중 |
| 12-04 | 진단 워커 회수(Opus · 110,890 토큰 · 15:22~15:51): **시험 쪽 경쟁 — 구현 결함 아님** · 근거: 실패 뒤 3초 기다리면 맵 = 전체 읽기(match=true · 영구 불일치 없음) · writing=false 뒤 훅 쓰기 실측(run 4 라운드 25에 1건 · 훅 80ms 지연 시 60 중 20) · 늦은 훅 쓰기 0인 실패도 있어 둘째 원인 = 바이트는 같은데 재생성 예약 · 진행 중(통과 순간 stale +1 관측 6/150) → 시험이 '바이트 같음'을 '안정'으로 봄 · 수정: SeatMapPatchTest만(inHook 수 0까지 기다림 · awaitSettled = stale 안 오름 + 바이트 같음 · 단언 약화 없음) · 워커 10회 반복 12/12 × 10 · adr020 전체 66 · 0 · 메인: SeatMapView = 백업 cmp 같음 · DIAG 0 · adr020impl 3회 반복 37 · 0 × 3 · code 커밋 425151f63(A1 · A2 · A3 · A6 · KDoc 전제 · 시험 경쟁 정정) | 리뷰 루프 2 |
| 12-04 | 리뷰 루프 2 packet(OUT=/tmp/claude-1000/-home-jun-project-lab-backend-labs-commerce/0961cd42-5c49-4146-8c52-81561cdbcc92/scratchpad/adr020/rv2 · base fc48f21dd · **리뷰한 SHA 4ecd87cad** · 누적 diff 2,674줄 + 루프 1 수정분 340줄 · 보안 스캔 0(IP 가림)) → codex high ∥ Opus · 그동안 **로컬 스모크**(bootJar 4ecd87cad 코드 · postgres:16 임시 컨테이너 seatlab-smoke-adr020 127.0.0.1:25441 · loadtest 프로필 · 보상 none · 조합마다 /internal/reset 1만 석 · 조회 8스레드 gzip + 쓰기 4스레드 선점(앞 300석) · 해제 50% · 15초 → 쓰기 멈춘 뒤 맵 = DB 좌석 상태(available ⇔ AVAILABLE)): default 조회 3,308 · 선점 571 · 재생성 full 1,062 · source db 1,062 · 일치 / sf-full 3,100 · 576 · full 156 · 합류 792 · db 156 · 일치 / sf-patch 3,127 · 575 · full 1 · patch 182 · 합류 991 · db 183 · 일치 / bg-full-100ms 8,543 · 541 · full 140 · stale 7,875 · db 1 · 일치 / bg-patch-0 8,997 · 551 · full 1 · patch 231 · stale 8,116 · 일치 · 모두 오류 0 · 비gzip 응답 정상 · 실패 지표 0 · 정합성 위반 0 · 거부 조합(patch + per-request) exit 1 · 메시지에 `seat.seat-map.rebuild.build` · single-flight 안내 · 컨테이너 제거 | 스모크 통과 · 리뷰 2 대기 |
| 12-04 | 리뷰 루프 2 회수: codex high 지적 2(F1 R4 위반 · T1 시험 공백) ∥ Opus(179,239 토큰 · R1~R8 깨는 정확성 결함 없음) 지적 4(F2 = 루프 1 E7 재지적 · T1 · T2 · T3 시험 환경 의존) → ledger G1~G5 · 메인 판정: F1 채택(재현 먼저) · F2 E7 후보 → 다시 판정해 채택(새 근거: SeatMapRebuildCountTest `sf <= 무효화 + 1` 확률적 실패 · 2단계 재생성 지표 부풀림 · 재현 먼저) · 시험 3 채택 · 루프 2 새 채택 있음 → 루프 3 필요 · 수정 워커(Opus · 본 트리) | 수정 워커 실행 중 |
| 12-04 | 루프 3 수정 워커 회수(Opus · 121,703 토큰 · 16:50~17:15): H1 per-request는 무조건 지움(기준 코드) · 조건부 지우기는 single-flight만 · H2 · H3 시험 훅 beforeRebuild → readStarted(scheduleId, nanos — W 기준 기록과 같은 잠금 안 같은 값) · W 반영 주기 간격 ≥ W(허용폭 제거) · W 기준 시험 상한 = 늦은 시도 푼 시각 + W · 워커 555 · 0 · 건너뜀 6 · adr020impl 3회 39 · 0 · 고장 내기 3 · 메인: adr020impl 39 · 0 · 0 · adr020 29 · 0 · 0 · 메인 고장 내기(python — `if (!coalesces)` 블록 제거 · MUT 1) → SeatMapRebuildCountTest '무효화의 지우기' 실패 → 복구 cmp 같음 · code 커밋 3143e8a68 · **표적 재점검 codex high(OUT=…/scratchpad/adr020/rv3p · fix diff 066d5f32a..3143e8a68 165줄)** ∥ 최종 전체 시험(scratchpad/t05-full3.log) | 재점검 · 전체 시험 실행 중 |
| 12-04 | 표적 재점검 회수(codex high · rv3p): **'재점검 이상 없음'** — H1 SeatMapView.kt:172-182 · RebuildCountTest:79-104 · H2 :463-466 · BackgroundTest:254-275 · H3 BackgroundTest:299-310 → 리뷰 마감(루프 3 새 채택 3 — 사용자 결정 '고친 곳만 재점검 후 닫음' · user override · 재점검 이상 없음) | 전체 시험 대기 |
| 12-04 | 최종 전체 시험(3143e8a68 코드 · t05-full3.log)이 세션 종료로 중단(main-app 시험 단계 · 결과 XML 0 · 남은 프로세스 · 컨테이너 0 확인) → 세션 재개 뒤 다시 실행(scratchpad/t05-full4.log) · 문서(README ADR-020 행 · 진행 상황 · ADR-020 상태 줄 · NEXT N00i) 작성 — 커밋 전 | 전체 시험 실행 중 |
| 12-04 | 최종 전체 `cleanTest test --rerun`(3143e8a68 코드 · t05-full4.log) BUILD SUCCESSFUL 56분 44초 · rc 0 · 메인 XML 재계산: main-app 1,980(= 1,912 + 68) · 실패 0 · 오류 0 · 건너뜀 30 · mock-pg 24 · 0 · reconciler-app 6 · 0 | 완료 요약 · 문서 커밋 |
| 12-04 | 완료 요약 워커 회수(Opus · 128,221 토큰 · 스니펫 git show에서 잘라 붙임) · 짚은 것: 스모크가 4ecd87cad 코드였음 → **최종 코드 3143e8a68로 스모크 다시**(bootJar · postgres:16 임시 컨테이너 · scratchpad/smoke20b): default full 980 · db 980 / sf-full 145 · 합류 798 / sf-patch full 1 · patch 175 · 합류 950 / bg-full-100ms 140 · stale 8,108 · db 1 / bg-patch-0 full 1 · patch 229 · stale 8,419 · 5조합 맵 = DB · 오류 0 · 실패 지표 0 · 정합성 위반 0 · 거부 exit 1 + 키 안내 · 컨테이너 제거 확인 · CS 이슈 0건 | 문서 커밋 · 결과 보고 |
| 12-08 | 사용자 '진행하자'(결과 보고 뒤) → push origin feat/adr-020-seat-map-rebuild(047312c55) · PR #25 생성(base main · 본문 파일 · AI 표기 · 검증 출처 없음) | 병합 확인 대기 |
| 12-08 | 사용자 '진행하고 21가면 되겠네' → PR #25 병합(merge 커밋 5f142f93a) · 다음 작업 = ADR-021(사용자 지정 — ADR-020 2단계 측정보다 먼저) | 끝 |

## 요구 대조

<!-- req-check:v1 -->
| task | 원문 위치 | 요구 | 만든 곳 / 넘긴 곳 | 상태 |
|---|---|---|---|---|
| T00 | spec §0 Q/A 1 · §10 | 번호 이동 12차: 옛 020 → 021 · 021 → 022 · 022 → 023(파일 이름 · 제목 · 이동 메모 한 줄) | ba781de11(git mv 3 · 제목 · 12차 메모 11줄) | 닫음 |
| T00 | spec §0 Q/A 2 · §4 | 닫힌 ADR 000 · 001 · 002 · 010 · 011 · 012 · 013 · 019 — 참조 번호 + 이동 메모만(메모의 옛 번호 · 본문 다른 내용 무변경) | ba781de11 · 글자 diff 숫자 39건 + 메모 8줄뿐(log 위 행) | 닫음 |
| T00 | spec §4 · §10 | 과거 작업 폴더 · measurement-log 과거 행 · k6 결과는 그대로 · README · NEXT 현재 참조는 새 번호 | ba781de11(README 표 · Q5 · NEXT — 과거 폴더 · measurement-log · k6 diff 0) | 닫음 |
| T00 | spec §9 00 | ADR-020 설계 초안(문제 · 가설 · 후보 4 · 불변식 R2~R5 · 측정 계획 개요) | docs/adr/ADR-020-seat-map-rebuild.md(다음 docs 커밋) | 닫음 |
| T00 | spec §5 · §6 | 설계 선검증(codex — 경쟁 순서 반례) · 지적 반영 | ledger D1~D6 fixed · 재점검 이상 없음(scratchpad/adr020/dv2) · 686981127 | 닫음 |
| T01 | spec §1 · §10 | 설정 `seat.seat-map.rebuild.timing` · `min-interval` · `build`(기본 per-request · 0 · full) · 코드 기본값 = yml | SeatMapProperties.kt Rebuild · application.yml seat-map.rebuild · e7a97554d · Adr019DefaultContractTest 무변경 통과 | 닫음 |
| T01 | spec §2 R6 | 기동 거부 4조합(비기본 rebuild + mode≠event · patch + per-request · W>0 + background 아님 · W<0) · 되돌릴 키 안내 · 기본값이면 검사 없음 | SeatMapStartupCheck.checkRebuild · e7a97554d · SeatMapRebuildStartup(Direct)Test · Adr020StartupTest | 닫음 |
| T01 | spec §2 R2 · R3 | single-flight: 회차당 재생성 1 · (epoch, 세대) 합류 · 옛 재생성 뒤 다음 재생성 하나 · 실패는 기다린 요청도 실패 | SeatMapView.coalesced · RebuildState · e7a97554d · SeatMapSingleFlightTest · Adr020SingleFlightTest | 닫음 |
| T01 | spec §2 R8 · §10 | 지표 5종 · afterDbRead 위치 | RebuildMeters · rebuild() · e7a97554d(stale 세기 → T02 · patch 태그 → T03) | 닫음 |
| T01 | spec §2 R1 · R7 | 기본 불변 · 응답 계약 불변(기존 시험 단언 무변경) | per-request 경로 그대로 · adr019* 무변경 통과 · 전체 시험은 T05에서 · e7a97554d | 닫음 |
| T01 | spec §8 가정 1 | 동시 미스 → 재생성 수 per-request 대비 감소 실증 | SeatMapRebuildCountTest · per-request 1,130 vs single-flight 141(무효화 140) · e7a97554d | 닫음 |
| T02 | spec §2 R4 | background: 맵 있으면 옛 맵 즉시 · 무효화 때 예약 max(지금, 마지막 시작 + W) · 회차당 예약 하나 · 재생성 중 무효화 → 담고 재예약 · 맵 없으면 single-flight · 실패 → 옛 맵 유지 + 지표 + 재예약 · stale 지표 | SeatMapView RebuildState.signal · scheduleIfStale · startBackground · finish · store · Background · d7b8b4cce · SeatMapBackgroundTest 9 · Adr020BackgroundTest 5 통과 | 닫음 |
| T03 | spec §2 R5 | patch: 담긴 맵 + 신호 좌석 seatsIn · 신호 원자 전이(세대 + 좌석) · 목록 가져가기 원자 · 미적재 · 실패 때 되돌림 · 맵 없음 · 신호 실패 · 비움 · 맵에 없는 좌석 → full · rebuilds build=patch | SeatMapView RebuildState(signal · start · finish) · patched() · SeatMapChanges deliver · guarded · 721cb27ff · SeatMapPatchTest 12 · Adr020*PatchTest 13 통과 | 닫음 |
| T03 | spec §8 가정 2 | patch 안정 맵 = 전체 읽기 바이트 일치 실증 | SeatMapPatchTest 가정 2 — 3조합 × 30회 바이트 일치 · 721cb27ff | 닫음 |
| T05 | spec §5 | 전체 테스트 cleanTest test --rerun(main-app · mock-pg · reconciler 실패 0) | 3143e8a68 코드 · t05-full4.log · main-app 1,980 · 0 · 건너뜀 30 · mock-pg 24 · 0 · reconciler 6 · 0(log 12-04 최종 전체 시험 행) | 닫음 |
| T05 | spec §5 | 스모크(로컬 jar · 허용 조합 · 1만 석 · 선점 · 해제 섞은 동시 조회 · 안정 맵 = 전체 읽기 · 거부 조합 1) | log 12-04 스모크 행(5조합 일치 · 거부 1) · 스크립트 scratchpad/smoke20/smoke.py | 닫음 |
| T05 | spec §5 | 듀얼 리뷰 루프(≤ 3) · 반증 1회 · diff self-review | 루프 1~3(ledger E1~E7 · G1~G5 · K1~K8) · 표적 재점검 이상 없음 · 마감 user override · 반증 = 스모크(다른 경로 · 동시 쓰기 · 거부 조합) + 재현 시험 G1 · G2 | 닫음 |
| T05 | spec §9 05 · §10 | README · NEXT · 측정 로그 · ADR-020 상태 · push · PR(결과 보고 뒤) | README ADR-020 행 · NEXT N00i · measurement-log 12-04 행 · ADR-020 상태 줄(docs 커밋) · push · PR은 결과 보고 뒤(허가 범위 — spec §7) | 닫음 |
| T04 | spec §5 1~8 | blind 계약 테스트 8종(adr020/) | adr020/ 6파일 29건 · 708c7f9f1 | 닫음 |
| T04 | spec §9 04 | 기준 SHA(fc48f21dd)에서 새 기능 시험 실패 확인(계약 원인) | fc48f21dd에서 29 중 실패 25 · 모두 계약 원인 · 통과 4 = 회귀 방지(log 위 행) | 닫음 |

## 리뷰 ledger

| id | task | 루프 | 출처 | 근거 | repro | impact | need | 판정 | status |
|---|---|---|---|---|---|---|---|---|---|
| D1 | T00 | 선검증 | codex | ADR-020 설계-2 '새 재생성을 시작하거나' | 해당 없음 — 설계 문서 | 가용성 | 반드시 필요 | 채택 — 옛 세대 재생성 뒤 다음 재생성 하나를 기다림(R3) | fixed(설계) |
| D2 | T00 | 선검증 | codex | 설계-4 · spec R5 | 해당 없음 — 설계 문서 | 데이터 | 반드시 필요 | 채택 — 사용자 결정 재합의 8(신호 기준 동등 + 안정 뒤 일치) | fixed(설계) |
| D3 | T00 | 선검증 | codex | 설계-4 · SeatMapChanges.kt:31-35 · 63-68 | 해당 없음 — 설계 문서 | 데이터 | 반드시 필요 | 채택 — D2와 같은 결정 | fixed(설계) |
| D4 | T00 | 선검증 | codex | 설계-3 · spec R4 상한 | 해당 없음 — 설계 문서 | 계약 | 반드시 필요 | 채택 — 상한 정정(남은 재생성 + W 잔여 + 한 번 + 스케줄러 대기) | fixed(설계) |
| D5 | T00 | 선검증 | codex | 설계-4 · SeatMapView.kt:120-125 | 해당 없음 — 설계 문서 | 데이터 | 반드시 필요 | 채택 — 신호 · 재생성 시작을 회차 상태 하나의 원자적 전이로 · 실패 때 목록 되돌림 | fixed(설계) |
| D6 | T00 | 선검증 | codex | 설계-2 · SeatMapView.kt:78-82 · 134-160 | 해당 없음 — 설계 문서 | 데이터 | 반드시 필요 | 채택 — 합류 · 적재 · 전달 모두 (epoch, 세대) | fixed(설계) |
| E1 | T01 | 1 | codex 2 | SeatMapView.kt:295-302 · test-contract.md:32 | 코드로만 확인 — ③ 명세 위반(계약 'DB를 읽었으면 db') | 계약 | 반드시 필요 | 채택 — 사용자 결정 재합의 10(합류 = cache) | fixed(425151f63) |
| E2 | T02 | 1 | opus 2 | SeatMapView.kt:468-473 · Adr020BackgroundTest.kt:55-86 · SeatMapBackgroundTest.kt:185-210 | 코드로만 확인 — ② 테스트 공백(debounce 변이를 못 잡음) | 검증 | 반드시 필요 | 채택 — W 반영 주기 시험 | fixed(425151f63) |
| E3 | T01 | 1 | codex 3 | SeatMapRebuildCountTest.kt:67-72 | 코드로만 확인 — ② 테스트 공백(동률 허용) | 검증 | 하면 좋다 | 채택 — pr ≥ 2 × sf 단언 | fixed(425151f63) |
| E4 | T00 | 1 | opus 3 | ADR-020:46 · SeatMapView.kt:122 · spec R2 | 코드로만 확인 — ① 문서 | 문서 | 하면 좋다 | 채택 — '같거나 그 뒤' | fixed(다음 docs 커밋) |
| E5 | T01 | 1 | opus 4 | SeatMapView.kt:114 · spec R1 | 코드로만 확인 — ① 문서(명세 해석) | 계약 | 하면 좋다 | 채택 — 명세 R1 문구(재합의 9) · 코드 무변경 | fixed(다음 docs 커밋) |
| E6 | T01 · T02 | 1 | opus 1 | SeatMapView.kt:289 · :296 · :506 | 미실행 — 사용자 결정으로 다음 ADR | 가용성 | 하면 좋다 | 후보(A) — 다음 ADR(재합의 11) · 이번엔 ADR 한계 문단 · `단순화:` 주석 | user-deferred |
| E7 | T01 | 1 | codex 1 | SeatMapView.kt:167 · :172-173 | 미실행 — 후보 | 가용성 | 있으면 좋다 | 후보(B) — 무효화의 항목 삭제가 잠금 밖이라 막 담긴 새 세대 맵을 지우면 재생성 한 번 더(정확성 무관 · 좁은 틈) → 루프 2에서 G2로 다시 판정 · 채택 | fixed(98b38834f) |
| G1 | T02 | 2 | codex 1 | SeatMapView.kt:459 · :310-313 · :474-475 | 실행 — 4ecd87cad · 재현 시험 · 999ms(W 1000ms) | 데이터 | 반드시 필요 | 채택 — R4 예약 기준은 DB를 읽기 시작한 재생성 | fixed(98b38834f) |
| G2 | T01 | 2 | opus 1 · (루프 1 codex 1 = E7) | SeatMapView.kt:167-174 | 실행 — 4ecd87cad · 재현 시험 · expected 2 but was 3 | 검증 | 하면 좋다 | 채택(E7 후보를 다시 판정 — 시험 확률적 실패 · 측정 부풀림) | fixed(98b38834f) |
| G3 | T02 | 2 | codex 2 · opus 2 | SeatMapBackgroundTest.kt:233-263 | 코드로만 확인 — ② 테스트 공백 | 검증 | 반드시 필요 | 채택 — 시작 간격 관측 · 시간 상한 단언 제거 | fixed(98b38834f) |
| G4 | T02 | 2 | opus 3 | SeatMapBackgroundTest.kt:214-225 | 코드로만 확인 — ② 테스트 공백(환경 의존) | 검증 | 하면 좋다 | 채택 — 결정적 판정 | fixed(98b38834f) |
| G5 | T01 | 2 | opus 4 | SeatMapRebuildCountTest.kt:46-73 | 코드로만 확인 — ② 테스트 공백(환경 의존) | 검증 | 하면 좋다 | 채택 — pr > sf | fixed(98b38834f) |
| K1 | T01 | 3 | opus 5 | SeatMapView.kt:171-176 · packet-loop2-fix.md:37-44 | 코드로만 확인 — ③ 명세 위반(R1 — per-request 경합 구간 지표 분포 변경 · 시험 SeatMapRebuildCountTest가 그 변경을 고정) | 계약 | 반드시 필요 | 채택 — 조건부 지우기는 합치기 timing에만 | fixed(3143e8a68) |
| K2 | T02 | 3 | opus 1 | SeatMapBackgroundTest.kt:254 · :258 · :276-278 | 코드로만 확인 — ② 테스트 공백(실행 지연 의존 · 리뷰어 재현 방법: 첫 훅 sleep 20ms) | 검증 | 하면 좋다 | 채택 | fixed(3143e8a68) |
| K3 | T02 | 3 | opus 2 | SeatMapBackgroundTest.kt:309-313 | 코드로만 확인 — ② 테스트 공백(시간 상한 단언) | 검증 | 하면 좋다 | 채택 | fixed(3143e8a68) |
| K4 | T01 · T03 | 3 | opus 3 | SeatMapView.kt:506-509 · :315-318 | 미실행 — 후보 | 검증 | 있으면 좋다 | 후보(B) — 상태 빼기 경로 · 담긴 맵 내는 분기의 결정적 시험 → NEXT | open |
| K5 | T02 | 3 | codex 1 | SeatMapView.kt:196 · :448 · :483 | 미실행 — 후보(loadtest 초기화 경로만) | 가용성 | 있으면 좋다 | 후보(B) — 전체 비움이 예약을 정리하지 않아 비움 뒤 첫 W 하한 우회 → NEXT | open |
| K6 | T03 | 3 | codex 3 | Adr020Support.kt:119 · SeatMapPatchTest.kt:48 | 미실행 — 후보 | 검증 | 있으면 좋다 | 후보(B) — gzip 바이트 직접 비교(같은 입력 → 같은 바이트라 위험 낮음) → NEXT | open |
| K7 | T01 | 3 | codex 2 | SeatMapView.kt:250 · :257 · SeatMapQuery.kt:32 | 미실행 — 전에 판정 | 계약 | 해당 없음 | 기각 — 404는 재생성 실패가 아니라 대상 없음(T01 회수 때 판정 · log) | — |
| K8 | T04 | 3 | opus 4 | Adr020Support.kt:83-91 | 미실행 — 기각 | 검증 | 해당 없음 | 기각 — 같은 불변식을 구현자 시험 awaitParked(WAITING만)가 엄격히 막음(Adr020ImplSupport.kt:59-65) | — |

## 완료 요약

> 2026-12-04 · 기준: 작업 시작 main b476c2b84 · 코드 마지막 커밋 3143e8a68 · 코드 diff = `git diff b476c2b84..3143e8a68 -- main-app/src/main`(6파일 +532 −16) · 스니펫은 모두 `git show <커밋>:<경로>`에서 줄 범위를 그대로 잘라 붙였다(작업 트리 main-app/src/main = 3143e8a68과 diff 0).

### 무엇이 됐나

- event 좌석 맵 캐시에 재생성 방식 설정 세 키(`seat.seat-map.rebuild.timing` per-request 기본 · single-flight · background / `min-interval` W — background만 / `build` full 기본 · patch)를 더했다. 기본값은 지금 그대로이고, 맞지 않는 4조합은 기동을 거부한다.
- 재생성 지표 5종(`seat.seatmap.rebuilds{build}` · `rebuild.duration` · `rebuild.joined` · `stale` · `rebuild.failures`)을 낸다. 합류한 요청은 `seat.seatmap.requests` source=cache로 센다(재합의 10). docs 쪽은 번호 이동 12차(옛 020 · 021 · 022 → 021 · 022 · 023, 커밋 ba781de11)와 ADR-020 설계 초안이다.

### 검증

| 항목 | 결과 | 근거(log) |
|---|---|---|
| 최종 전체 시험 | 3143e8a68 코드 `cleanTest test --rerun` BUILD SUCCESSFUL 56분 44초 · rc 0 · main-app 1,980(= 1,912 + 68) · 실패 0 · 오류 0 · 건너뜀 30 · mock-pg 24 · 0 · reconciler-app 6 · 0 | log 12-04 최종 전체 시험 행(t05-full4.log · 메인 XML 재계산) |
| blind 계약 시험 | adr020/ 6파일 29건 — 기준 fc48f21dd에서 실패 25(모두 계약 원인) · 통과 4 → 3143e8a68에서 29 · 0 · 0 | log blind 워커 회수 행 · 루프 3 수정 워커 회수 행 |
| 구현자 시험 | adr020impl 39 · 0 · 0(루프 3 수정 뒤 메인 실행) · 진단 뒤 3회 반복 통과 | log 루프 3 수정 워커 회수 행 · 진단 워커 회수 행 |
| 가정 1(동시 미스가 재생성을 부풀림) | 같은 부하 무효화 140번 → 재생성 per-request 1,130 · single-flight 141(합류 987) · 루프 1 수정 뒤 `pr >= 2 * sf`(실측 약 8배) | log T01 회수 행 · 수정 워커 회수(A3) 행 |
| 가정 2(patch 안정 맵 = 전체 읽기) | 3조합 × 30회 바이트 일치 30/30 × 3 | log T03 회수 행 |
| 스모크 | 최종 코드 3143e8a68 bootJar · postgres:16 임시 컨테이너 · 1만 석 · 조회 8스레드 gzip + 선점 4스레드 15초 — 재생성 default full 980 · sf-full 145(합류 798) · sf-patch full 1 + patch 175(합류 950) · bg-full-100ms 140(stale 8,108) · bg-patch-0 full 1 + patch 229(stale 8,419) · 5조합 모두 쓰기 멈춘 뒤 맵 = DB 좌석 상태 · 오류 0 · 실패 지표 0 · 정합성 위반 0 · 거부 조합(patch + per-request) exit 1 + 키 안내 · 컨테이너 제거(앞선 4ecd87cad 스모크도 같은 결과) | log 최종 스모크 행 · 리뷰 루프 2 packet 행 |
| 고장 내기(메인) | T01 epoch 비교 제거 · T02 W delay → 0 · T03 목록 되돌림 주석 처리 · 합류 → fromDb · G2 수정 되돌림 · `if (!coalesces)` 블록 제거 — 매번 해당 시험 실패 → 백업 복구 cmp 같음 | log 각 회수 행 |
| 리뷰 | 설계 선검증(codex high · D1~D6 채택 · 재점검 이상 없음) · 듀얼 리뷰 루프 3회(E1~E7 · G1~G5 · K1~K8) · 루프 3 새 채택 3(K1~K3)으로 규칙상 unresolved → 사용자 결정 '고친 곳만 재점검 후 닫음'(user override) · 표적 재점검 codex high(066d5f32a..3143e8a68) '재점검 이상 없음' | log 리뷰 행 · 리뷰 ledger |

### 핵심 diff before/after

**1. 무효화 — per-request는 그대로 지우고, single-flight는 오래된 항목만 지우고, background는 지우지 않는다(R1 · K1)**

before — `b476c2b84:main-app/src/main/kotlin/com/jun/labs/seatreservation/service/impl/seatmap/SeatMapView.kt:120-125`

```kotlin
    /** event 무효화(커밋 뒤 — SeatMapChanges) — 세대를 먼저 올리고 항목을 지운다 */
    fun invalidate(scheduleId: Long) {
        generations.merge(scheduleId, 1L, Long::plus)
        localSeats.remove(scheduleId)
        localBodies.remove(scheduleId)
    }
```

after — `3143e8a68:main-app/src/main/kotlin/com/jun/labs/seatreservation/service/impl/seatmap/SeatMapView.kt:162-183`

```kotlin
    /**
     * event 무효화(커밋 뒤 — SeatMapChanges) — 세대를 먼저 올리고(회차 상태의 잠금 아래) 항목을 지운다. per-request(기본)는 기준 코드 그대로 무조건 지운다(R1).
     * single-flight는 지금 상태보다 오래된 항목만 지운다(신호와 지우기 사이에 지금 상태로 담긴 맵은 둔다).
     * background는 항목을 지우지 않는다 — 세대가 오른 것으로 낡음이 표시되고, 같은 잠금 아래 재생성을 예약한다([RebuildState.signal]).
     * [seatIds] = 이 쓰기가 바꾼 좌석 — patch면 같은 잠금 아래 고칠 목록에 더한다. null(좌석을 모름)이면 patch의 다음 재생성은 전체 읽기다.
     */
    fun invalidate(scheduleId: Long, seatIds: Collection<Long>? = null) {
        while (!newState(scheduleId).signal(seatIds)) {
            // 방금 뺀 상태를 잡았다 — 표에서 새 상태를 다시 얻는다
        }
        if (background != null) return
        SeatMapTestHooks.afterSignal?.invoke(scheduleId)
        if (!coalesces) {
            localSeats.remove(scheduleId)
            localBodies.remove(scheduleId)
            return
        }
        // single-flight — 지금 상태보다 오래된 항목만 지운다. 신호와 지우기 사이에 지금 상태로 담긴 맵(그 사이 재생성)을 지우면 같은 상태로 DB를 다시 읽는다(명세 §8 재생성 수)
        val now = stamp(scheduleId)
        localSeats.computeIfPresent(scheduleId) { _, c -> c.takeIf { it.stamp == now } }
        localBodies.computeIfPresent(scheduleId) { _, c -> c.takeIf { it.stamp == now } }
    }
```

**2. 조회 미스 경로 — background는 이 epoch의 맵이 있으면 기다리지 않고, single-flight는 `coalesced`로 간다(R2 · R3 · R4)**

before — `b476c2b84:.../seatmap/SeatMapView.kt:151-162`

```kotlin
    /** [make] = DB에서 읽은 맵 → 캐시에 담을 형태(objects는 그대로 · bytes는 [toBody]) */
    private fun <T : Any> local(scheduleId: Long, cache: ConcurrentHashMap<Long, Cached<T>>, make: (List<SeatMapSeat>) -> T): T {
        val before = stamp(scheduleId)
        val now = clock.instant()
        cache[scheduleId]?.takeIf { it.stamp == before && fresh(it.readAt, now) }?.let { return respond(it.value, it.readAt, fromCache) }
        val readAt = clock.instant()
        val seats = readDb(scheduleId)
        SeatMapTestHooks.afterDbRead?.invoke(scheduleId)
        val value = make(seats)
        if (stamp(scheduleId) == before) cache[scheduleId] = Cached(value, readAt, before)
        return respond(value, readAt, fromDb)
    }
```

after — `3143e8a68:.../seatmap/SeatMapView.kt:219-239`

```kotlin
    /** [make] = DB에서 읽은 맵 → 캐시에 담을 형태(objects는 그대로 · bytes는 [toBody]) */
    private fun <T : Any> local(scheduleId: Long, cache: ConcurrentHashMap<Long, Cached<T>>, make: (List<SeatMapSeat>) -> T): T {
        val before = stamp(scheduleId)
        val now = clock.instant()
        val cached = cache[scheduleId]
        cached?.takeIf { it.stamp == before && fresh(it.readAt, now) }?.let { return respond(it.value, it.readAt, fromCache) }
        if (background != null && cached != null && cached.stamp.epoch == before.epoch) {
            // background — 이 epoch의 맵이 있으면 기다리지 않는다. 낡았으면 세고, 예약이 없으면(재생성 실패 · 스케줄러 거부 뒤) 다시 예약한다
            if (!cached.stamp.atOrAfter(before)) {
                rebuildMeters?.stale?.increment()
                states[scheduleId]?.ensureScheduled()
            }
            return respond(cached.value, cached.readAt, fromCache)
        }
        SeatMapTestHooks.afterMiss?.invoke(scheduleId)
        if (coalesces) return coalesced(scheduleId, before, cache, make)
        val readAt = clock.instant()
        val value = rebuild(scheduleId, make).value
        if (stamp(scheduleId) == before) cache[scheduleId] = Cached(value, readAt, before)
        return respond(value, readAt, fromDb)
    }
```

**3. single-flight 합류(새 함수) — (epoch, 세대)가 같거나 뒤일 때만 합류 · 합류 응답은 source=cache · 이미 담긴 같은 상태 맵이면 다시 읽지 않음(R2 · R3 · E1 · G2)**

before — 해당 코드 없음(미스마다 각 요청이 `readDb`, 위 2번 before)

after — `3143e8a68:.../seatmap/SeatMapView.kt:292-329`

```kotlin
    private fun <T : Any> coalesced(scheduleId: Long, before: Stamp, cache: ConcurrentHashMap<Long, Cached<T>>, make: (List<SeatMapSeat>) -> T): T {
        while (true) {
            val state = newState(scheduleId)
            val (flight, mine) = state.startOrJoin(epoch, signalFailures) ?: continue
            if (!mine) {
                if (!flight.stamp.atOrAfter(before)) {
                    try {
                        flight.done.get()
                    } catch (e: ExecutionException) {
                        // 옛 재생성의 실패 — 이 요청은 다음 재생성을 받는다
                    }
                    continue
                }
                // 단순화: 합류 기다림에 제한 시간이 없다 — 재생성이 멈추면(DB 응답 없음 · statement timeout 없음) 합류 요청은 제한 없이 기다린다.
                // 고칠 때: 다음 ADR — 기다림 제한 시간 · 진행 중 재생성 경과 시간 지표 · 쿼리 제한 시간
                val built = try {
                    flight.done.get()
                } catch (e: ExecutionException) {
                    throw e.cause ?: e
                }
                rebuildMeters?.joined?.increment()
                // 합류한 요청은 DB를 읽지 않았다 — source=cache(source=db는 DB를 읽은 요청 수)
                @Suppress("UNCHECKED_CAST")
                return respond(built.value as T, built.readAt, fromCache)
            }
            // 앞 재생성이 이 상태(기록한 (epoch, 세대))의 맵을 이미 담고 끝났으면 그것을 낸다 — 앞 재생성은 담은 뒤에 내려오므로(담기 → [RebuildState.finish])
            // 여기서 보이면 이미 담겼다. 그래서 같은 상태로 두 번 읽지 않는다(재생성 수 ≤ 상태가 바뀐 수 + 1). [before] 미스와 시작 사이 · 옛 재생성을 기다린 뒤에 생긴다.
            // 이 재생성은 아무것도 담지 않으므로 patch면 가져간 목록을 되돌린다(kept = null)
            cache[scheduleId]?.takeIf { it.stamp == flight.stamp }?.let { hit ->
                state.finish(flight, states, failed = false, kept = null)
                flight.done.complete(Built(hit.value, hit.readAt))
                return respond(hit.value, hit.readAt, fromCache)
            }
            val built = fly(scheduleId, state, flight, cache, make)
            @Suppress("UNCHECKED_CAST")
            return respond(built.value as T, built.readAt, fromDb)
        }
    }
```

**4. 신호 — 바뀐 좌석 id를 무효화에 넘기고, 신호 전달 실패를 patch에 알린다(R5)**

before — `b476c2b84:.../seatmap/SeatMapChanges.kt:54-57` · `:71-78`

```kotlin
    private fun deliver(scheduleId: Long, seatIds: List<Long>) {
        if (invalidates) view.invalidate(scheduleId)
        if (pushes) push.changed(scheduleId, seatIds)
    }
```

```kotlin
    private fun guarded(block: () -> Unit) {
        try {
            block()
        } catch (e: Exception) {
            meters.counter(SIGNAL_FAILURES_METRIC).increment()
            log.error("좌석 맵 변경 신호 전달 실패 — event 캐시 · 푸시가 이 변경을 놓쳤을 수 있다", e)
        }
    }
```

after — `3143e8a68:.../seatmap/SeatMapChanges.kt:54-57` · `:72-80`

```kotlin
    private fun deliver(scheduleId: Long, seatIds: List<Long>) {
        if (invalidates) view.invalidate(scheduleId, seatIds)
        if (pushes) push.changed(scheduleId, seatIds)
    }
```

```kotlin
    private fun guarded(block: () -> Unit) {
        try {
            block()
        } catch (e: Exception) {
            meters.counter(SIGNAL_FAILURES_METRIC).increment()
            view.signalFailed()
            log.error("좌석 맵 변경 신호 전달 실패 — event 캐시 · 푸시가 이 변경을 놓쳤을 수 있다", e)
        }
    }
```

**5. 설정과 기동 거부 — yml 기본값 = 코드 기본값 · 기본값이면 검사하지 않음(R1 · R6)**

before — `b476c2b84:main-app/src/main/resources/application.yml:80-82`(rebuild 키 없음)

```yaml
    bytes-encoding: gzip
    push:
      enabled: false
```

after — `3143e8a68:main-app/src/main/resources/application.yml:80-91`

```yaml
    bytes-encoding: gzip
    push:
      enabled: false
    # 재생성 방식(ADR-020 — mode event에서만). 기본 = per-request · full · 0(지금 그대로 — 기본값 교체는 측정 뒤 별도 작업).
    #   timing = per-request(미스를 만난 요청이 각자 DB를 읽는다) | single-flight(회차마다 재생성 하나 — 같거나 뒤 상태의 재생성을 기다리는 요청이 결과를 함께 받는다) |
    #   background(맵이 있으면 옛 맵을 바로 내고 재생성 하나가 뒤에서 돈다). min-interval = background의 재생성 간격 하한 W(Duration).
    #   build = full(회차 전체를 읽는다) | patch(신호된 좌석만 다시 읽어 고친다 — single-flight · background에서만).
    #   기동 거부(자동 후퇴 없음): 기본값이 아닌 키 + mode가 event 아님 · patch + per-request · min-interval > 0 + background 아님 · min-interval < 0.
    rebuild:
      timing: per-request
      min-interval: 0s
      build: full
```

after — `3143e8a68:.../seatmap/SeatMapStartupCheck.kt:84-107`(새 함수 · before 없음)

```kotlin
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
```

### 배운 것

- 무효화의 항목 지우기가 잠금 밖이면, 신호와 지우기 사이에 막 담긴 지금 상태 맵을 지워 같은 상태로 DB를 한 번 더 읽는다(G2 재현 `expected 2 but was 3`). 루프 1에서 '정확성 무관 · 좁은 틈'으로 후보 처리했다가, 루프 2에서 시험의 확률적 실패와 2단계 지표 부풀림이라는 새 근거로 다시 판정해 고쳤다.
- 그 수정(조건부 지우기)을 기본 per-request에도 적용하자 R1(기존 지표 분포 불변)을 어겼다(K1). 기본 경로에는 기준 코드를 그대로 두고 합치기 timing에만 적용했다.
- W 기준 시각은 '재생성 시작'이 아니라 'DB를 읽으러 간 재생성'이어야 한다 — 이미 담긴 맵을 내고 끝난 시도가 W를 앞당겼다(G1 재현 999ms · W 1000ms).
- patch 가정 2 시험의 간헐 실패(`Array sizes differ 4578 vs 4579`)는 구현 결함이 아니라 시험이 '바이트 같음'을 '안정'으로 본 경쟁이었다(진단 워커 — 3초 뒤 맵 = 전체 읽기 · 늦은 훅 쓰기 실측). 단언을 약화하지 않고 안정 조건(늦은 훅 0 · stale 안 오름)을 기다리게 고쳤다.

### 남은 빚 / 이월

- 긴급 경로가 아니라 빚(DEBT) 없음. 안전선 ② 생략 없음.
- 남은 것: push · PR(결과 보고 뒤 — 허가 범위 spec §7) · 병합은 따로 확인. 문서(README · NEXT · ADR-020 상태 · 측정 로그)는 docs 커밋에 담는다.

### 확인하지 않은 것과 알아야 할 위험

- 리뷰 루프 3은 새 채택 3이 있는 채로 사용자 결정(user override)으로 닫았다 — 고친 곳(H1~H3)만 표적 재점검했고, 루프 3 수정 뒤 전체 diff를 다시 듀얼 리뷰하지 않았다.
- ledger 후보 open 3: K4(회차 상태 빼기 경로 · 담긴 맵을 내는 분기의 결정적 시험 없음) · K5(전체 비움이 background 예약을 정리하지 않아 비움 뒤 첫 W 하한 우회 — loadtest 초기화 경로만) · K6(patch bytes 일치를 gzip 바이트로 직접 비교하지 않음).
- patch: 신호 실패 표시가 회차를 가리지 않는다(실패 한 번 → 모든 회차의 다음 재생성이 full) · 빈 목록 patch도 `seatsIn`을 한 번 부른다(log T03 후보 메모).
- background: 재생성 스레드가 Error(OOM 등)까지 잡아 warn 로그만 남긴다(`SeatMapView.kt:378-382`) · 무효화가 맵을 지우지 않아 조회된 회차의 맵이 전체 비움 전까지 남는다(log T02 후보 메모). patch는 고치기용 좌석 목록을 함께 담는다 — 1만 석 기준 메모리는 재지 않았다(명세 §10 '측정에서 확인').
- 재생성 멈춤(DB 무응답 · statement timeout 없음) 때 합류 요청은 제한 없이 기다리고, background 스레드 하나가 잡히면 모든 회차가 낡은 맵을 낸다(E6 — 사용자 결정 재합의 11로 다음 ADR).
- 성능 효과는 로컬 시험 · 스모크 관측뿐이다. .164 측정(쓰기 속도 계단 · 필요 코어 · 화면 나이)은 2단계 명세 범위다. ADR-019 관측의 선점 성공 · 해제 수도 확인하지 않았다(명세 §0).

### 뺀 것과 다시 더할 조건

- 재생성 멈춤 대응(합류 기다림 제한 시간 · 진행 중 재생성 경과 시간 지표 · 쿼리 제한 시간) — 다음 ADR에서(재합의 11 · ledger E6 user-deferred).
- background 재생성 스레드 여러 개 — 측정에서 스케줄러 대기(`rebuild.duration` × 회차 수)가 보이면(명세 §10 · `SeatMapView.kt:524-525`).
- `expiryHint`의 rebuild 키 안내 — 명세 R6가 기동 검사 사슬 밖으로 정했다. 기본값이 아닌 rebuild 키와 sweep 아닌 만료 방식을 함께 띄우는 구성이 실제로 쓰이면(`SeatMapStartupCheck.kt:81-82`).
- ttl 모드의 만료 동시 미스 합치기 — 이번 범위 밖(명세 §10 · ttl은 후보 밖). ttl이 다시 후보가 되면.
- 기본값 교체 — 2단계 측정 뒤 별도 작업(명세 §4).

### 더 나은 대안

- 캐시 라이브러리(Caffeine `AsyncLoadingCache` · `refreshAfterWrite`)는 동시 미스 합치기와 뒤에서 갱신을 이미 제공한다 — 이번에는 새 의존성 금지(명세 §4)라 표준 라이브러리로 만들었다. 2단계 뒤 기본값을 바꿀 때 직접 만든 RebuildState의 유지 비용이 크면 검토한다. (참고: 캐시 라이브러리 없이 표준 라이브러리로 만든 것은 명세 §0 · §4의 합의 — 새 의존성 금지. XFetch는 TTL용이라 후보에서 뺐다.)

### 이번 변경의 `단순화:` 주석

`git diff b476c2b84..3143e8a68 | grep 단순화`로 찾은 코드 줄(위치는 3143e8a68 기준 · 모두 새 줄). 같은 grep의 나머지 일치는 docs(log · 명세)의 언급이다.

| 위치 | 내용 요지 |
|---|---|
| `main-app/src/main/kotlin/com/jun/labs/seatreservation/service/impl/seatmap/SeatMapView.kt:305-306` | 합류 기다림에 제한 시간이 없다 — 재생성이 멈추면 합류 요청은 제한 없이 기다린다. 고칠 때: 다음 ADR(기다림 제한 시간 · 경과 시간 지표 · 쿼리 제한 시간) |
| `.../seatmap/SeatMapView.kt:524-525` | 재생성 스레드 하나가 모든 회차를 차례로 돌린다 — 대기가 지표로 보이면 측정 뒤 스레드를 늘린다 |
| `.../seatmap/SeatMapView.kt:526-527` | 재생성이 멈추면 스레드 하나가 잡혀 모든 회차가 낡은 맵을 내고, 끝나지 않은 재생성은 실패 지표에 드러나지 않는다. 고칠 때: 다음 ADR |
| (참조) `.../seatmap/SeatMapView.kt:290` | `coalesced` KDoc이 위 305줄 `단순화:`를 가리키는 문장 — 별도 단순화 아님 |

### CS 이슈

- 0건(log에 CS 이슈 후보 기록 없음).
