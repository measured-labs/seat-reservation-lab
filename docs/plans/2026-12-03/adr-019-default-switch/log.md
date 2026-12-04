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
| 12-03 22:1x | 리뷰 루프 1 packet(OUT=/tmp/claude-1000/-home-jun-project-lab-backend-labs-commerce/0961cd42-5c49-4146-8c52-81561cdbcc92/scratchpad/adr019d/rv1 · base 01924e40e · **리뷰한 SHA cd2958a98**(코드 = 424a42de2) · diff 765줄 · spec · related-raw 106줄 · 미러 = main-app · reconcile-core · reconciler-app · mock-pg · ops · docs/adr · 1 · 2단계 계약 · ADR-018 기본값 교체 명세 · README · gradle — 모든 log.md · measurement-log · NEXT · k6 결과 제외) · 보안 스캔: 키 패턴 0 · 내부 IP 3곳 가림(ADR-002 · 012 미러) · password 일치는 시험 매개변수 이름 · UUID token(오탐) · 홈 경로 0 → codex high ∥ Opus 리뷰어 | 리뷰 1 실행 중 |
| 12-03 22:3x | 리뷰 루프 1 회수: codex high 지적 2(중간 2) ∥ Opus(167,467 토큰) 지적 5(중간 3 · 낮음 2) → A1~A5(ledger) · 사고: 재현 worktree를 전체 체크아웃하다 디스크 가득(k6 결과 tracked) — 만들다 실패한 worktree 자동 정리 · blind worktree(6.7G — 새 파일 3개가 본 트리 커밋과 같음 diff 확인) 제거 → 여유 11G · 재현 worktree는 sparse(k6 · docs 제외 · 4MB)로 다시(scratchpad/wt-d1 · cd2958a98) · 메인 재현 Rv1ReproTest: A3 실행 재현(Flyway 끔 + lazy + current + 보상 none → 첫 거부 = 묶음 검사 · 좌석 맵 안내 없음) · A1 실행 재현(lazy-sweep + none + current + 묶음 끔 + PG → 보상 검사가 다시 거부 · lazy는 정리 검사가 다시 거부) · codex 종합 감사(high): A5 대안 정정(한 줄 + 시험에 F_OBJECTS 명시 — 단언 무변경) · A3은 묶음 검사의 보상 분기도 대상 · A4는 A로 되돌릴 때 재정의 제거도 적어야 → 수용 · 사용자 결정 A5 '프로필 두 줄 유지' → 명세 재합의 5 | 수정 워커 |
| 12-03 22:5x | 합친 트리(424a42de2 코드) `./gradlew cleanTest test --rerun` exit 0(48분 30초) · main-app XML 356 · 1902(= 1888 + 힌트 3 + blind 11) · 실패 0 · 오류 0 · 건너뜀 30 · mock-pg 24 · 0 · reconciler-app 6 · 0 → 가정 1 실증(프로필 두 줄로 기존 시험 무변경 통과) · 리뷰 루프 1 수정 워커(Opus · sparse worktree wt-d1 · 커밋 안 함 · patch로 회수) 실행 중 | — |
| 12-03 23:1x | 수정 워커 회수(Opus · 145,571 토큰 · 22:33~22:52 · wt-d1 · patch 231줄 5파일): A1 `keepExpiryHint`(확정 current · 묶음 끔 · 보상 none · lazy 정리 schedule — 지금 설정에서 맞지 않는 키만 · 판정 무변경 · 인자 compensation · holdGroup) · A2 새 시험 ⑤(좌석 맵 none 명시로 규칙 1 메시지) · A3 묶음 검사 두 분기 + NONE_HINT(인자 hold) · A5 주석 · 새 시험 ④(안내대로 고치면 다시 거부 없음 — lazy-sweep · derived · lazy) · 수정 전 Rv1ReproTest 실패 2 · 수정 후 81 중 80 통과(실패 1 = 옛 안내만 따르는 R-A1 — 보상 none을 안 줘 거부가 맞음 · 지움) · 고장 내기 4건 실패 확인 · 메인: patch 본 트리 적용(충돌 없음) · 관련 57 · 0 · 0(exit 0) · **메인 고장 내기 재실행: HoldGroupStartupCheck.kt:75 보상 분기 `$seatMapHint` 지움 → ② 통과(exit 0) — Flyway 끔 @PostConstruct 순서에 기대는 시험(워커 실행에선 실패 · 이번엔 좌석 맵 검사가 먼저 거부)** → 복구 확인 · 결정적 직접 호출 시험 보강 워커(Opus · 본 트리) | 보강 워커 실행 중 |
| 12-03 23:1x | **정정**: 직전 행의 '② 통과 — 순서에 기대는 시험'은 메인 고장 내기 실수였다 — sed 치환(`\$DISABLE_HINT\$seatMapHint`)이 줄을 바꾸지 못해 고장 없이 돌린 것(이번에 같은 sed 뒤 grep 1 = 안 바뀜으로 확인). python으로 확실히 지우고 다시: SeatMapStartupHintDirectTest 3 중 실패 1(`묶음 보상 분기(AUTH_CAPTURE) · LAZY — 좌석 맵 none 안내 있어야 한다`) · SeatMapDefaultStartupHintTest 5 중 실패 1(`Flyway 끔 · lazy · 묶음 보상 분기(auth-capture) — 첫 거부 메시지에 [seat.seat-map.mode=none]가 모두 있어야 한다`) → 복구(백업 · grep 1) · 보강 워커 회수(Opus · 89,014 토큰 · 23:01~23:05): 새 SeatMapStartupHintDirectTest 3(묶음 32경우 · 보상 12 + 36경우 · keepExpiryHint 48경우 — Spring 없이 직접 호출) · ② 위 주석 2줄('순서에 따라 결정적이지 않다' — 메인 실수에서 나온 주석이라 사실과 다름 → 지운다) · 고장 내기 4건 실패 확인 · 19 · 0 · 0 | 코드 커밋 |
| 12-03 23:2x | 테스트 주석 정정(메인 · 주석 한 줄 — '통과하는 실행이 있었다' 삭제) · code 커밋 938b77dff(A1 · A2 · A3 · A5 · 직접 호출 시험) · docs 커밋 ba4df2512(README · ops 운영 문서 · 루프 1 기록) · 전체 `cleanTest test --rerun` 백그라운드(scratchpad/t03-full2.log) ∥ 리뷰 루프 2 packet(OUT=/tmp/claude-1000/-home-jun-project-lab-backend-labs-commerce/0961cd42-5c49-4146-8c52-81561cdbcc92/scratchpad/adr019d/rv2 · base 01924e40e · **리뷰한 SHA ba4df2512** · 누적 diff 1,117줄 + 루프 1 수정분 367줄 · 범위에 README · ops 운영 문서 더함 · 보안 스캔 키 0 · IP 가림 · 홈 경로 0) → codex high ∥ Opus | 리뷰 2 실행 중 |
| 12-03 23:4x | 리뷰 루프 2 회수: codex high 지적 1(낮음 — B1) ∥ Opus(207,714 토큰) 낮음 4(B2~B5 · 높음 0 · 명세 위반 코드 없음) · codex 종합 감사: B4는 시험 이름도(⑦ · SeatMapNoneTest '기본 none') · **B6 누락: Flyway 끔에서 묶음 · 보상 검사가 먼저 거부하면 안내(좌석 맵 none만)를 따라도 규칙 1 · 보상 검사에 다시 거부 — A1과 같은 유형 두 번째(정지 규칙)** · B5는 짧은 연결 문구로 · B1~B3 이상 없음 → 사용자 결정 B6 '공통 안내 하나로'(sweep 아닌 만료 안내 함수 하나 — 좌석 맵 · 묶음 · 보상 · 정리 검사가 같이 씀) → 수정 워커(Opus · wt-d1을 ba4df2512로 · patch) · 메인 문서: B2 ops 되돌림 줄에 앱 여러 대 예외 · B5 README 연결 문구 | 수정 워커 실행 중 |
| 12-04 00:1x | 전체 `cleanTest test --rerun`(938b77dff 코드) exit 0 · main-app 1907(= 1902 + 직접 호출 3 + 힌트 ④ ⑤ 2) · 실패 0 · 건너뜀 30 · 루프 2 수정 워커 회수(Opus · 202,482 토큰 · 23:35~00:10 · wt-d1: 남아 있던 루프 1 초안(ba4df2512의 부분집합)을 stash · patch 백업 후 ba4df2512 체크아웃 · patch 709줄 13파일): B6 공통 함수 `SeatMapStartupCheck.expiryHint`(sweep이면 빈 값 · 좌석 맵 none은 늘 · 푸시 끔 · 확정 current · 묶음 끔 · 보상 none · lazy 정리 schedule — 조건 맞을 때만 · except로 그 메시지에 이미 있는 키 뺌) — 좌석 맵 · 묶음 두 분기 · 보상 두 메시지 · lazy 정리 메시지가 씀 · 판정 무변경 · 좌석 맵 안내를 event일 때만 내게 했더니 blind 5-7 깨짐 → 늘 냄(주석) · 새 ⑥(Flyway 끔 · 운영 기본값 · 묶음 보상 · 묶음 확정 · 보상 PG 없음 × 3 만료 — 먼저 거부한 검사를 고유 문구로 확인 · 메시지가 안내한 키만 따라 재기동 → 거부 없음) · DirectTest ④ 512건 · ⑤ 288 조합 · B1 · B3 · B4 주석 · 이름 · 수정 전 ⑥ 실패(`첫 거부 메시지에 안내 [seat.confirm.mode=current] 가 없다`) · 88 · 0 · 고장 내기: 첫 시도 ⑥이 놓침(부분 문자열 · 미리 정한 키 목록) → ⑥ 고쳐 다시 실패 확인 → 복구 · 남은 것: 규칙 1 메시지는 공통 함수 안 씀(보상 none 안내 없음) → 메인 판단: 사용자 결정 '공통 안내 하나로' 범위 → 같은 워커에 규칙 1 적용 지시 | 워커 이어서 |
| 12-04 00:3x | 워커 이어서 회수(Opus · 222,843 토큰 누적 · ~00:19): 규칙 1 메시지도 `expiryHint`(except 확정 · 묶음 키) · 새 ⑦(좌석 맵 none 명시 · 기본 refund · 규칙 1 첫 거부 → 안내만 따라 재기동 거부 없음) · DirectTest ⑤에 규칙 1 · 고장 내기(보상 none 뺌) → ⑦ · ③④⑤ 실패 · 93 · 0 · patch 763줄 13파일 · 메인: 본 트리 적용 · 고장 내기 재실행(python — 보상 none `takeIf { false && … }` · grep 1) → SeatMapDefaultStartupHintTest 7 중 실패 3(`Flyway 켬 · lazy · PG 주소 있음 — 첫 거부 메시지에 안내 [(seat.compensation.mode, none)] 가 없다`) → 백업 복구 · grep 0 · code 커밋 d3dee5fda · docs 커밋 d58419328 · 전체 `cleanTest test --rerun` 백그라운드(t03-full3.log) · **절차 위반 기록: 고정 규칙 '변수 경로 rm -r 금지'를 리뷰 packet 만들 때 어김(rv1 · rv2 `rm -rf "$OUT"` — 실행됨 · scratchpad 안 · 대상은 그때 새로 만든 폴더) · rv3에서 안전 검사가 막아 삭제 없이 다시 만듦** · 리뷰 루프 3(마지막) packet(OUT=/tmp/claude-1000/-home-jun-project-lab-backend-labs-commerce/0961cd42-5c49-4146-8c52-81561cdbcc92/scratchpad/adr019d/rv3 · base 01924e40e · **리뷰한 SHA d58419328** · 누적 diff + 루프 2 수정분 · 스캔 0) → codex high ∥ Opus | 리뷰 3 실행 중 |
| 12-04 01:0x | 리뷰 루프 3 회수: codex high **지적 0** ∥ Opus(176,816 토큰) 중간 1 · 낮음 2 → C1(reconciler 프로필 규칙 1 · lazy 정리 메시지에 공통 안내가 샘 — 루프 2 수정이 만든 것 · 주석 SeatMapStartupCheck.kt:83 사실과 다름 · 메인 코드 확인 HoldStrategyStartupCheck.kt:264 · :275 프로필 무관 계산) · C2(README '지금 적용된 방식' 표에 ADR-019 행 없음) · C3(시험 주석 2곳 옛 기본값) · codex 종합 감사: C1은 두 호출에 빈 안내(공통 함수 무변경)로 좁힘 · C2는 표 행만(기동 조건 중복) · **안내 사슬 세 번째 경로(limit-strategy · inject-app 비기본 + lazy → 공통 안내를 따라도 규칙 2 · 5에 다시 거부 · 주석은 '다시 거부되지 않는다'고 단정)** → 사용자 결정 '보장 범위를 적고 닫음'(명세 재합의 7 · 같은 유형 세 번째 — 정지 규칙) · 루프 3 새 채택 3 → 규칙상 review unresolved 조건이나 사용자 결정으로 고친 곳만 재점검 후 닫음 · 수정 워커(Opus · wt-d1 d58419328) · 메인 문서: C2 README 표 행 + 기동 조건 한 문단(옛 하네스 · 만료 방식 · 앱 여러 대) · 명세 재합의 6 · 7 | 수정 워커 실행 중 |
| 12-04 01:1x | 루프 3 수정 워커 회수(Opus · 102,375 토큰 · 00:48~00:58 · wt-d1 d58419328 — 남은 루프 2 변경 stash): C1 `HoldStrategyStartupCheck.checkConfig`에서 reconciler면 두 호출에 빈 안내(공통 함수 무변경) · 주석 정정 · 보장 범위 주석(재합의 7) · DirectTest ⑥(reconciler → 좌석 맵 · 정리 안내 없음 / 업무 프로필 대조) · C3 주석 · 수정 전 ⑥ 실패(`reconciler — 좌석 맵 none 안내가 없어야 한다`) · 수정 후 61 · 0 · 0(Adr017DefaultModeBootTest reconciler 기동 포함) · 고장 내기 → ⑥만 실패 → 복구 · patch 157줄 6파일 · 메인: 본 트리 적용 · code 커밋 a7bfc4d4f · docs 커밋 1ebb1ddef · **수정 뒤 표적 재점검(codex high · 미러 OUT=…/scratchpad/adr019d/rv3p · fix diff d58419328..1ebb1ddef): '재점검 이상 없음'** → 리뷰 마감(루프 3 새 채택 3 — 사용자 결정 '보장 범위를 적고 닫음'으로 고친 곳만 재점검 후 닫음 · user override) | 전체 시험 · 스모크 |
| 12-04 01:2x | 메인 고장 내기(C1 — python `if (reconciler) "" else ` 지움 · grep 0) → SeatMapStartupHintDirectTest 실패(`reconciler — 좌석 맵 none 안내가 없어야 한다`) → 복구 grep 1 · 전체 `cleanTest test --rerun`(d3dee5fda 코드) exit 0 · main-app 1911 · 0 · 30 · mock-pg 24 · reconciler 6 | — |
| 12-04 01:3x | 로컬 스모크(bootJar 1ebb1ddef 코드 · postgres:16 임시 컨테이너 seatlab-smoke-adr019d 127.0.0.1:25440): ② 키 없이 `--seat.hold.expiry-mode=lazy --seat.hold.counter-drift.cleanup.mode=schedule` → exit 1 · 첫 거부 `seat.seat-map.mode=event 는 seat.hold.expiry-mode=sweep에서만 쓴다 … 되돌리려면 seat.seat-map.mode=none … · seat.confirm.mode=current도 … · seat.hold-group.enabled=false도 … · seat.compensation.mode=none도` · public 표 0(스키마 무변경) ③ 안내 키 모두(none · current · 묶음 false · 보상 none) + lazy + schedule → Started 20.98초 ① 키 없이(loadtest 프로필 · PG 주소 · 보상 스케줄러 끔) → configprops mode EVENT · cacheForm BYTES · bytesEncoding GZIP · /internal/reset 1만 석 · gzip GET `Content-Encoding: gzip` · `Vary: Accept-Encoding` · 54,079B · 비gzip GET 701,695B · 풀면 같음 · 선점 201 → 다음 gzip GET available false(무효화) · seat.seatmap.requests mode event · source db · cache · 정합성 위반 0 · 앱 종료 · 컨테이너 제거 | 스모크 통과 |
| 12-04 02:1x | 최종 코드(a7bfc4d4f · 1ebb1ddef) 전체 `cleanTest test --rerun` BUILD SUCCESSFUL 46분 19초 · main-app XML 357 · 1912 · 실패 0 · 오류 0 · 건너뜀 30 · mock-pg 24 · 0 · reconciler-app 6 · 0 · NEXT N00h · 측정 로그 1행 · CS 이슈 0건(아카이브 없음) | 완료 요약 |
| 12-04 | 결과 보고 → 사용자 "진행하자" → push(feat/adr-019-default-switch · 4fed6421a · 기준 origin/main 89e1b6847 조상 확인) · PR #23 생성(본문 파일 · CI 검사 없음 · MERGEABLE) · merge 커밋 병합 **74f380547** · 정리: 재현 worktree wt-d1에 남은 변경 6파일은 a7bfc4d4f와 같음(diff 0) — `--force` 제거는 명시 요청 시만이라 남김 · stash 2개(rv2 · rv3 pre-checkout)도 남김 | 병합 완료 |

## 요구 대조

<!-- req-check:v1 -->
| task | 원문 위치 | 요구 | 만든 곳 / 넘긴 곳 | 상태 |
|---|---|---|---|---|
| T01 | spec §2 E1 · §9 01 | 코드 기본값 mode EVENT · cache-form BYTES (`SeatMapProperties.kt`) | SeatMapProperties.kt:14 · :20 · 86f397ac4 | 닫음 |
| T01 | spec §2 E1 · §9 01 | `application.yml` mode event · cache-form bytes (코드와 같은 값) | application.yml:72 · :77 · 86f397ac4 | 닫음 |
| T01 | spec §2 E2 · §4 | `server.compression` 키를 더하지 않음 | 86f397ac4 diff에 키 추가 0(주석 application.yml:65만) | 닫음 |
| T01 | spec §2 E7 · §9 01 | `application.yml` 주석에 앱 한 대 전제(여러 대면 none · redis 명시) | application.yml:63-64 · SeatMapProperties.kt:8-10 · 86f397ac4 | 닫음 |
| T01 | spec §2 E5 · §9 01 | `application-test.yml`에 `seat.seat-map.mode: none` 한 줄 | application-test.yml:17-19(+ cache-form objects — 진행 중 결정) · 86f397ac4 | 닫음 |
| T01 | spec §2 E4 | 키 없이 좌석 맵 때문에 거부될 때 첫 거부 메시지(Flyway 켬 · 끔)에 `seat.seat-map.mode=none` 안내 | 공통 안내 `SeatMapStartupCheck.expiryHint` · 좌석 맵 · 묶음 두 분기 · 보상 두 메시지 · 규칙 1 · lazy 정리가 씀(d3dee5fda) · reconciler 제외(a7bfc4d4f) · 시험 SeatMapDefaultStartupHintTest ① ② ④ ⑥ ⑦ · SeatMapStartupHintDirectTest | 닫음 |
| T01 | spec §2 E4 | sweep 아닌 만료 방식을 안내하는 다른 기동 검사 메시지에 좌석 맵 안내 함께 | HoldStrategyStartupCheck lazy 정리 메시지 · 규칙 1 메시지 → expiryHint(d3dee5fda · a7bfc4d4f) · 시험 ③ ⑤ · DirectTest ⑤ | 닫음 |
| T01 | spec §2 E6 · §4 | 좌석 맵 동작 코드 · 판정 조건 무변경 | 86f397ac4 — SeatMapView · Changes · Push · 컨트롤러 · 변환기 diff 0 · check 조건식 diff 0 | 닫음 |
| T01 | spec §8 가정 1 | 기본값 + 프로필 줄로 전체 테스트 통과(기존 단언 무변경) | 최종 1912 · 0 · 30(log 12-04 02:1x) | 닫음 |
| T02 | spec §5 1 | blind: 코드 기본값 시험 | Adr019DefaultContractTest `5-1` · 424a42de2 | 닫음 |
| T02 | spec §5 2 | blind: yml 바인딩 · server.compression 꺼짐 시험 | Adr019DefaultContractTest `5-2` 둘 · 424a42de2 | 닫음 |
| T02 | spec §5 3 | blind: 키 없음 + sweep 기동 · gzip/비gzip 응답 · 무효화 · 캐시 source 시험 | Adr019DefaultHttpTest `5-3` · 424a42de2 | 닫음 |
| T02 | spec §5 4 | blind: 키 없음 + lazy · lazy-sweep · derived 거부 · 안내 · 스키마 무변경 시험 | Adr019DefaultBootTest `5-4` 둘(Flyway 켬 · 끔) · 424a42de2 | 닫음 |
| T02 | spec §5 5 | blind: mode=none 명시 + lazy 기동 시험 | Adr019DefaultBootTest `5-5` · 424a42de2 | 닫음 |
| T02 | spec §5 6 | blind: 좌석 맵 밖 2KB 넘는 JSON 비압축 시험 | Adr019DefaultHttpTest `5-6` · `5-6 대조` · 424a42de2 | 닫음 |
| T02 | spec §5 7 | blind: 교차 안내 시험 | Adr019DefaultContractTest `5-7` · Adr019DefaultBootTest `5-7` · 424a42de2 | 닫음 |
| T02 | spec §9 02 | 기준 SHA 89e1b6847에서 해당 시험 실패 확인 | 01924e40e(코드 = 89e1b6847)에서 11 중 실패 7 · 모두 계약 원인 · 통과 4 = 회귀 방지 · 대조(log 21:0x) | 닫음 |
| T03 | spec §5 | 로컬 스모크 3종 | log 12-04 01:3x(① ② ③ 통과) | 닫음 |
| T03 | spec §5 | 듀얼 리뷰 루프(≤ 3) | 루프 1~3(ledger A1~A5 · B1~B6 · C1~C4) · 표적 재점검 이상 없음 · 마감 user override(log 01:1x) | 닫음 |
| T03 | spec §2 E7 · §1 Q/A 1 | README(진행 상황 · ADR 표 · 구조 문단 · 앱 한 대 전제 · 서버 압축 안 켠 까닭) | README.md:6 · 지금 적용된 방식 표 · 기동 조건 문단 · ADR 표 019행 · 구조 문단 · ba4df2512 · d58419328 · 1ebb1ddef | 닫음 |
| T03 | spec §0 Q/A 1 · §9 03 | NEXT 갱신(N00g ① 완료 · 서버 압축 안 켠 까닭) | NEXT N00h · N00g ① 완료 표시(다음 docs 커밋) | 닫음 |
| T03 | spec §9 03 | 측정 로그 1행 | docs/measurement-log.md 2026-12-04 행(다음 docs 커밋) | 닫음 |
| T03 | 리뷰 A4(2026-12-03 루프 1 채택 — 함께 바뀌어야 하는 곳) | `ops/expiry-mode-cutover/README.md` 4단계 좌석 맵 none · 묶음 끔 · 되돌릴 때 제거 | ops/expiry-mode-cutover/README.md:42-44 · ba4df2512 · d58419328 | 닫음 |
| T03 | spec §7 | push · PR · 병합(결과 보고 뒤) | PR #23 · merge 커밋 74f380547(log 12-04) | 닫음 |

## 리뷰 ledger

| id | task | 루프 | 출처 | 근거 | repro | impact | need | 판정 | status |
|---|---|---|---|---|---|---|---|---|---|
| A1 | T01 | 1 | codex 1 · opus 4 | SeatMapStartupCheck.kt:44-46 · CompensationScheduling.kt:101-104 | 실행 — cd2958a98 · Rv1ReproTest R-A1 · `다시 거부: [seat.compensation.mode=refund는 결제 시작이 있는 확정 모드…]`(lazy-sweep) · lazy는 정리 검사 | 계약 | 반드시 필요 | 채택 — E4 '안내대로 띄웠는데 다시 거부되는 일이 없게' · 좌석 맵 메시지가 sweep 아닌 만료로 뜨는 데 필요한 키를 지금 설정 기준으로 모두(보상 none · lazy 정리 schedule 포함) | fixed(938b77dff) |
| A2 | T01 | 1 | opus 1 | Adr018ContractGapTest.kt:21,48-52 · HoldStrategyStartupCheck.kt:335 | 코드로만 확인 — ② 테스트 공백 | 검증 | 반드시 필요 | 채택 — 규칙 1 메시지 안내를 보는 새 시험(좌석 맵 none 명시로 규칙 1에 닿게 · 기존 단언 무변경) | fixed(938b77dff) |
| A3 | T01 | 1 | opus 2 · 감사 | HoldGroupStartupCheck.kt:58-68 | 실행 — cd2958a98 · Rv1ReproTest R-A3 · 첫 거부 `seat.hold-group.enabled=true는 seat.confirm.mode=conditional-extend에서만 쓴다 …` · 좌석 맵 안내 없음 | 계약 | 반드시 필요 | 채택 — E4 첫 문장 · 묶음 검사 두 분기(확정 · 보상)에 만료 방식이 sweep 아니면 NONE_HINT | fixed(938b77dff) |
| A4 | T03 | 1 | opus 3 · 감사 | ops/expiry-mode-cutover/README.md:39-41 | 코드로만 확인 — ① 문서 | 문서 | 반드시 필요 | 채택 — task 03 문서(B·C·D 전환에 좌석 맵 none · 묶음 끔 · A로 되돌릴 때 그 재정의 제거) | fixed(ba4df2512) |
| A5 | T01 | 1 | codex 2 · opus 5 · 감사 | application-test.yml:17-19 | 해당 없음 — 명세 | 문서 | 하면 좋다 | open question → 사용자 결정 '프로필 두 줄 유지'(재합의 5) · 시험 주석으로 밝힘 | fixed(938b77dff) |
| B1 | T01 | 2 | codex | SeatMapChanges.kt:17 · SeatMapController.kt:24 | 코드로만 확인 — ① 문서 | 문서 | 하면 좋다 | 채택 — 주석만 | fixed(d3dee5fda) |
| B2 | T03 | 2 | opus 1 | ops/expiry-mode-cutover/README.md:44 | 코드로만 확인 — ① 문서 | 문서 | 반드시 필요 | 채택 — 되돌림 줄에 앱 여러 대면 none(또는 redis) 남김 | fixed(d58419328) |
| B3 | T01 | 2 | opus 2 | SeatMapProperties.kt:10 | 코드로만 확인 — ① 문서 | 문서 | 하면 좋다 | 채택 — KDoc 나눠 적음 | fixed(d3dee5fda) |
| B4 | T01 | 2 | opus 3 · 감사 | Adr018ContractGapTest.kt:21,48-52 · SeatMapNoneTest.kt:6,10 | 코드로만 확인 — ① 문서(시험 이름 · 주석) | 검증 | 하면 좋다 | 채택 — 이름 · 주석만(단언 무변경) | fixed(d3dee5fda) |
| B5 | T03 | 2 | opus 4 · 감사 | README.md:171 | 코드로만 확인 — ① 문서 | 문서 | 하면 좋다 | 채택 — 연결 문구(ADR 후속 목록과 다르게 정한 사실) | fixed(d58419328) |
| B6 | T01 | 2 | 감사(main-synthesis 아님 — codex 감사 누락 후보) | HoldGroupStartupCheck.kt:65-75 · CompensationScheduling.kt:92-104 · HoldStrategyStartupCheck.kt:332-335 | 코드로만 확인 — ③ 명세 위반(E4 '안내대로 띄웠는데 다시 거부되는 일이 없게' · 메시지가 좌석 맵 none만 더함) | 계약 | 반드시 필요 | 채택 — A1과 같은 유형 두 번째 → 사용자 결정 '공통 안내 하나로' | fixed(d3dee5fda) |
| C1 | T01 | 3 | opus 1 · 감사 | HoldStrategyStartupCheck.kt:264 · :275 · :321-361 · SeatMapStartupCheck.kt:83 | 코드로만 확인 — ③ 명세 위반(E7) | 계약 | 반드시 필요 | 채택 — reconciler면 두 호출에 빈 안내 · 주석 정정 · 직접 호출 시험 | fixed(a7bfc4d4f) |
| C2 | T03 | 3 | opus 2 · 감사 | README.md:35-48 | 코드로만 확인 — ① 문서 | 문서 | 하면 좋다 | 채택 — 표 행 | fixed(1ebb1ddef) |
| C3 | T01 | 3 | opus 3 | SeatMapPushCloseDuringOpenTest.kt:161 · SeatMapBytesHttpTest.kt:195 | 코드로만 확인 — ① 문서 | 문서 | 있으면 좋다 | 채택 — 주석만 | fixed(a7bfc4d4f) |
| C4 | T01 | 3 | 감사 | SeatMapStartupCheck.kt:76-84 · HoldStrategyStartupCheck.kt:294-301 | 미실행 — 사용자 결정으로 보장 범위 밖 | 계약 | 하면 좋다 | 후보(B) → NEXT — 비기본 좌석 전략 · 매수 방식 · inject-app 조합의 안내 · 이번엔 보장 범위를 주석 · 명세에 적음(재합의 7) | user-deferred |

## CS 이슈

- 0건(이번 작업에서 새로 정리할 CS 이슈 없음 — study-note 아카이브 없음).

## 생략한 검증

## 완료 요약

- **결과**: 좌석 맵 조회 기본값 = event + bytes(담는 형태 gzip — 코드 · yml 같은 값) · 서버 전체 응답 압축은 켜지 않음(사용자 결정 — ADR-019 후속 목록과 다름 · README · NEXT에 까닭) · sweep 아닌 만료 방식을 키 없이 띄우면 거부(자동 후퇴 없음) · 거부 안내는 공통 함수 `SeatMapStartupCheck.expiryHint` 하나(좌석 맵 · 묶음 두 분기 · 보상 두 메시지 · ADR-015 규칙 1 · lazy 정리가 씀 · reconciler 프로필 제외 · 보장 범위 = 좌석 전략 · 매수 방식 · inject-app 기본값일 때 — 재합의 7) · 테스트 프로필 none · objects 두 줄(재합의 5) · README '지금 적용된 방식' · 운영 문서 4단계.
- **검증**: blind 계약 시험 11(기준 01924e40e에서 7 실패 — 계약 원인 · 4 = 회귀 방지 · 대조) · 구현 · 수정 시험(SeatMapDefaultStartupHintTest 7 · SeatMapStartupHintDirectTest 6 — 조건표 수백 경우) · 최종 전체 `cleanTest test --rerun` main-app 1912 · 실패 0 · 건너뜀 30 · mock-pg 24 · reconciler 6 · 로컬 스모크 3종(① 키 없이 gzip 54,079B · 풀면 비gzip 701,695B와 같음 · 선점 뒤 바로 반영 · 정합성 0 ② lazy 거부 · 스키마 무변경 ③ 안내대로 기동) · 듀얼 리뷰 3루프(채택 14 · 후보 1) + 표적 재점검 이상 없음 · 고장 내기 메인 4회.
- **핵심 diff**(실파일 — 전 `git show 89e1b6847:` · 후 `git show 1ebb1ddef:`):

  `SeatMapProperties.kt` 전 :12 · :18 → 후 :15 · :21
  ```kotlin
      val mode: SeatMapMode = SeatMapMode.NONE,
      val cacheForm: SeatMapCacheForm = SeatMapCacheForm.OBJECTS,
  ```
  ```kotlin
      val mode: SeatMapMode = SeatMapMode.EVENT,
      val cacheForm: SeatMapCacheForm = SeatMapCacheForm.BYTES,
  ```
  `application.yml` 전 `mode: none` · `cache-form: objects` → 후 :71-77 `mode: event` · `cache-form: bytes`(+ 앱 한 대 전제 · 서버 압축 안 켬 주석 :62-65).
  `SeatMapStartupCheck.kt` 거부 메시지 끝 — 전 :36 `"되돌리려면 seat.seat-map.mode=none(또는 ttl · redis) · seat.seat-map.push.enabled=false, 또는 seat.hold.expiry-mode=sweep"` → 후 :58-59
  ```kotlin
                      "되돌리려면 seat.seat-map.mode=none(또는 ttl · redis) · seat.seat-map.push.enabled=false, 또는 seat.hold.expiry-mode=sweep" +
                      expiryHint(properties, hold, confirm, compensation, holdGroup, except = setOf(SEAT_MAP_MODE_KEY, SEAT_MAP_PUSH_KEY))
  ```
  `application-test.yml` 후 :17-19(전에는 없음)
  ```yaml
    seat-map:
      mode: none
      cache-form: objects
  ```
  diff 규모(89e1b6847..1ebb1ddef · main-app · ops · README): 25파일 +1040 −52(시험 5파일이 +831).
- **확인하지 않은 것**: 앱 여러 대로 띄우는 옛 하네스를 새 이미지로 돌릴 때(측정 SHA 이미지면 영향 없음) · Flyway 끈 기동의 @PostConstruct 순서(보장 안 됨 — 직접 호출 시험이 순서와 무관하게 봄) · 보장 범위 밖 조합(C4).
- **뺀 것**: 서버 전체 응답 압축 — 다시 더할 조건: 2KB 넘는 다른 JSON 응답이 생기거나 대역 문제가 관측될 때 · 비기본 좌석 전략 · 매수 방식 · inject-app 조합의 안내(C4) — 그 조합을 기본 운영에 쓰게 될 때.
- **더 나은 대안 후보**: 기동 검사 안내를 검사마다 붙이는 대신 '목표 구성 하나'를 계산해 한 번에 보여 주는 검사 계층(검사가 늘수록 사슬 조합이 늘어남 — 이번에 같은 유형 세 번).
- **단순화 주석**: 새 `단순화:` 주석 없음.
- 이 넷은 NEXT N00h '다음에 확인할 것'에 옮김.
