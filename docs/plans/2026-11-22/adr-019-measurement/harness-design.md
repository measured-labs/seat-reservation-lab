# 하네스 설계 — ADR-019 2단계 측정 (task 02)

> 정본: 이 작업의 `requirement-spec.md`(Q/A 1~21 · M1~M9 · §5). 여기서는 `k6/ADR-019/`의 구조와 계약만 정한다. 수치(계단 · 상한 · 비율 · 표본률 · 판정 값)는 dry-run 뒤 **측정 전 고정 커밋**(M1)에서 `plan19.py` 한 곳에 넣는다 — 아래 `(고정)` 표시.

## 1. 재사용과 새로 만드는 것

- **재사용(source · import — 고치지 않는다)**: `k6/ADR-009/scripts/lib.sh`(서버 상수 · `remote` · `deploy_sha` · `reset`) · `k6/ADR-014/scripts/lib14.sh`(`compose_up14` · `compose_down14` · `env14` · `reset_with_retry`) · `pccheck14.sh` · `pclink14.sh`(측정 전 · 중 PC 점검) · `ADR-009/compose.yml` + `compose.tmpfs.yml`(앱 · DB · Redis 스택). ADR-018의 동결(`git archive`로 하네스 경로를 풀어 해시 · `exec`) · 이미지 ID 고정(`images.json`) · 재측정 루프(환경 무효 · 하네스 무효 각 2회 · 연속 무효 5회 정지) · 결과 폴더 계약의 **방식**을 그대로 따른다(파일은 ADR-019용으로 새로 쓴다).
- **새로 만드는 것(`k6/ADR-019/`)**:

| 파일 | 역할 |
|---|---|
| `INTERFACE.md` | 회차 폴더 파일 · 행 형식 · 무효 사유 표(이 설계의 §4~§6을 파일 단위로) |
| `compose.map19.yml` | 앱 `SPRING_APPLICATION_JSON`에 `seat.seat-map.*`(mode · ttl · cache-form · bytes-encoding · push.enabled) · `server.compression.*` · 힙을 넣는 오버레이 |
| `scenarios/map19.js` | 보는 사용자 + 고르는 사용자(k6 · constant-arrival-rate) |
| `scripts/plan19.py` | 값 · 셀 · 순서의 단일 출처(`--render` · `--order` · `--expected-config` · `--budget`) |
| `scripts/run19.sh` | 회차 1개(벽 찾기 계단 1벌 · 공통 고정 부하 1회 · SSE 계단 1벌 중 하나) |
| `scripts/campaign19.sh` | 캠페인 루프(단계 = 벽 찾기 · 고정 부하 · SSE — 단계마다 사용자 확인으로 시작) |
| `scripts/sse19.py` | SSE 클라이언트(Q/A 20) |
| `scripts/decode19.py` | 표본 응답의 해제 · 파싱 시간 측정(Q/A 21) |
| `scripts/stale19.py` | 화면 나이 · 헛선점 계산(M5) |
| `scripts/summarize19.py` | 회차 · 캠페인 판정(한계 · 지표 표 · 무효) |
| `scripts/selftest19.py` | 서버 없는 자체 시험(§7) |
| `scripts/hhash19.sh` | 하네스 해시(재사용 경로 포함) |

## 2. 셀(17방식 — Q/A 14)

| 방식 | 캐시 형태 | 전송 형태 | 응답 압축(`server.compression.enabled`) | k6 `Accept-Encoding` |
|---|---|---|---|---|
| none-gzip · none-identity | — | gzip · identity | 켬 · 끔 | `gzip` · 보내지 않음 |
| ttl1 · ttl5 · redis1 · redis5 · event × bytes-gzip | bytes(gzip) | gzip | 켬 | `gzip` |
| 같은 5 × bytes-identity | bytes(identity) | identity | 끔 | 보내지 않음 |
| 같은 5 × objects | objects | gzip | 켬 | `gzip` |

- 압축 켬 = `server.compression.enabled=true` · `mime-types=application/json` · `min-response-size` 기본(2KB). 모두 기동 인자(compose 오버레이)로만 — `application.yml` 기본값은 바꾸지 않는다(M6).
- event · push는 `hold.expiry-mode=sweep`에서만 기동한다(application.yml 주석) — 모든 셀을 `sweep`으로 같게 둔다(M2).
- 앱 인스턴스 하나(Q/A 19) · JVM = ADR-010(2g · 세대형 ZGC). 캐시가 메모리를 더 요구하면(dry-run의 GC 관측) 모든 셀에 같은 값으로 늘린다(Q/A 18) — 값과 근거는 고정 커밋에.

## 3. 회차의 흐름(`run19.sh`)

ADR-018 `run18.sh`의 순서를 따른다: 배포(SHA) → 이전 스택 내리기 → 이미지 ID 대조 → 기동 · health → 앱 컨테이너 1개 확인 → 예열 → 시드(`POST /internal/reset?schedules=1&seatsPerSchedule=10000`) → 시계 차 → **실효 설정 대조**(configprops의 `seat.seat-map.*` · `server.compression.*`를 `plan19.py --expected-config`와 대조 — 다르면 하네스 무효 `cond-config-mismatch`) → 스냅숏 before → 부하 → 스냅숏 after → 정합성(`/internal/consistency` — 위반 = 결과가 아니라 결함, M3: 멈추고 보고) → DB 덤프(좌석 쓰기 기록) → 로그 수집 → compose 내리기(볼륨까지 — Redis 값도 회차마다 비워진다: OQ-2b) → 요약.

- 회차마다 compose down -v로 DB · Redis를 비우고 다시 시드한다(회차 격리). 그래서 셀이 바뀌어도 옛 Redis 값(형태 · 형식이 다른 값)이 남지 않는다.
- DB CPU · 앱 CPU · 앱 메모리: 부하 중 `docker stats`(seatlab 컨테이너만) 1초 표본 — 상주 컨테이너는 보지도 건드리지도 않는다.

## 4. 부하(`map19.js`)

- **보는 사용자**: `GET /api/schedules/{s}/seats`를 constant-arrival-rate(조회 도착률 R)로. 응답 바이트 수 = **본문만**(`Content-Length` 또는 받은 본문 길이 — 머리 제외: 루프 4 L3).
- **고르는 사용자**: 맵 조회 → 생각 시간(0~2초 균등 — 시드로 결정적) → 맵에서 빈자리로 본 좌석 중 하나를 골라 `POST /api/schedules/{s}/seats/{seatId}/hold`(사용자마다 다른 `X-User-Id` — 1인 한도 2에 걸리지 않게) → 성공이면 일정 시간 뒤 해제 또는 그대로(비율 고정). 선점 거절 중 `SEAT_NOT_AVAILABLE` = **헛선점**. 도착률 W(고정).
- 좌석 쓰기는 모두 k6에서 오고 홀드 TTL(5분) > 회차 길이라 만료 배치가 측정 중 좌석을 풀지 않는다(가정 2).
- **벽 찾기**: 조회 도착률 계단 R1 < R2 < …(고정) · 계단마다 T초(고정 — 앞 몇 초는 판정 표본에서 뺌(고정)) · W는 고정. 계단 판정 = 조회 p99 ≤ 상한(고정) · 선점 p99 ≤ 베이스라인 × 배율(고정) · 오류율(5xx · 연결 실패) ≤ 상한(고정). 한계 = 처음 어긴 계단 바로 아래(Q/A 9).
- **공통 고정 부하**: 모든 방식이 버티는 조회 도착률(벽 찾기 결과로 정하는 규칙 — 고정) + W.
- **화면 나이 표본**(M5): 보는 사용자 응답의 일부(표본률 — 고정)를 k6가 파싱해 '팔린 좌석 id 목록 + 받은 시각'을 한 줄로 기록. 고르는 사용자의 쓰기 결과(성공 응답 시각)와 DB 덤프(선점 · 해제 시각)로 좌석별 '바뀐 시각'을 정하고 `stale19.py`가 좌석 단위 늦음 p50 · p99 · 늦은 좌석 비율을 낸다.
- **해제 · 파싱 표본**(Q/A 21): 셀마다 실제 응답 바이트 몇 개를 저장(`samples/`) — `decode19.py`가 부하가 끝난 뒤 PC에서 반복 측정(해제 · JSON 파싱 각각 p50 · p99). 셀의 클라이언트 시간 = k6 요청~마지막 바이트 + 해제 + 파싱.

## 5. SSE(`sse19.py` — Q/A 7 · 11 · 20)

- 회차 = 연결 계단 500 · 1,000 · 2,000 중 하나. 연결을 천천히 연다(초당 연결 수 — 고정). 연결마다 첫 `snapshot` 도착 시각 · 크기, `change` 도착 시각을 기록.
- 전파 지연 = (change 도착 시각) − (그 좌석 쓰기 응답 시각) — 쓰기는 별도 저속 쓰기 부하(k6 · 고르는 사용자와 같은 흐름 · 도착률 고정).
- 연결당 메모리 = 앱 컨테이너 메모리 증가 ÷ 연결 수 · 앱 CPU · 20만 연결 외삽은 추정으로만(결과 문서).
- 셀 = event(bytes-gzip 형태 하나로 고정 — SSE는 캐시 형태와 무관: test-contract-bytes §3) + `push.enabled=true`.

## 6. 무효(M4)와 결과

- 환경 무효(재측정): k6 연결 오류 · PC 메모리 부족 · PC 링크 끊김 · 송신 지연(ADR-018 규칙).
- 하네스 무효(재측정): 실효 설정 불일치 · 이미지 ID 불일치 · 시드 대조 불일치 · 계획 요청 수 ≠ 기록 수 · 표본 누락 비율 초과(고정).
- 결함(재측정하지 않음 · 멈추고 보고): 정합성 위반(M3).
- 무효 사유와 회차는 log에 남긴다 — 조용히 빼지 않는다.
- 결과 폴더: `<root>/<campaign>/<단계>/<방식>/rep<k>/` · 회차 폴더 파일은 `INTERFACE.md`가 정본.

## 7. selftest(`selftest19.py` — §5 검증)

작은 고정 입력으로 기대값을 검증한다: 벽 판정(계단 표 → 한계) · 헛선점 비율 · 화면 나이(표본 + 쓰기 기록 → 좌석 단위 늦음) · 전파 지연 · 해제 · 파싱 집계 · 무효 분류 · `plan19.py`의 셀 17개 · 기대 설정 · 순서 · 시간 예산.

## 8. 검증 순서(task 02)

1. selftest 통과.
2. 로컬 스모크(PC 단독 스택 — 셀 몇 개를 짧게: 결과 파일 모양 · 실효 설정 대조 · 화면 나이 계산이 끝까지 돈다 — 가정 2 실증).
3. .164 스모크(모든 셀 짧게 1회 · 정합성 0 · 지표 수집).
4. dry-run → 값 고정(plan19 FIXED) → 측정 전 고정 커밋 → 듀얼 리뷰 루프.
5. dry-run 예상 시간 보고(상한 없음 — Q/A 17) → 캠페인 단계별 사용자 확인(task 03).
