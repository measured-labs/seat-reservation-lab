# 하네스 설계 — ADR-019 2단계 측정 (task 02)

> 정본: 이 작업의 `requirement-spec.md`(Q/A 1~28 · M1~M9 · §5). **재합의 3(Q/A 24~28 · 2026-11-23)으로 단계가 '자원 계단 + SSE'로 바뀌었다 — §4가 새 정본이고, 벽 찾기는 T를 정하는 dry-run 도구로만 남는다.** 여기서는 `k6/ADR-019/`의 구조와 계약만 정한다. 수치(계단 · 상한 · 비율 · 표본률 · 판정 값)는 dry-run 뒤 **측정 전 고정 커밋**(M1)에서 `plan19.py` 한 곳에 넣는다 — 아래 `(고정)` 표시.

## 1. 재사용과 새로 만드는 것

- **재사용(source · import — 고치지 않는다)**: `k6/ADR-009/scripts/lib.sh`(서버 상수 · `remote` · `deploy_sha` · `reset`) · `k6/ADR-014/scripts/lib14.sh`(`compose_up14` · `compose_down14` · `env14` · `reset_with_retry`) · `pccheck14.sh` · `pclink14.sh`(측정 전 · 중 PC 점검) · `ADR-009/compose.yml` + `compose.tmpfs.yml`(앱 · DB · Redis 스택). ADR-018의 동결(`git archive`로 하네스 경로를 풀어 해시 · `exec`) · 이미지 ID 고정(`images.json`) · 재측정 루프(환경 무효 · 하네스 무효 각 2회 · 연속 무효 5회 정지) · 결과 폴더 계약의 **방식**을 그대로 따른다(파일은 ADR-019용으로 새로 쓴다).
- **새로 만드는 것(`k6/ADR-019/`)**:

| 파일 | 역할 |
|---|---|
| `INTERFACE.md` | 회차 폴더 파일 · 행 형식 · 무효 사유 표(이 설계의 §4~§6을 파일 단위로) |
| `compose.map19.yml` | 앱 `SPRING_APPLICATION_JSON`에 `seat.seat-map.*`(mode · ttl · cache-form · bytes-encoding · push.enabled) · `server.compression.*` · 힙을 넣는 오버레이 |
| `scenarios/map19.js` | 보는 사용자 + 고르는 사용자(k6 · constant-arrival-rate) |
| `scripts/plan19.py` | 값 · 셀 · 순서의 단일 출처(`--render` · `--order` · `--expected-config` · `--budget`) |
| `scripts/run19.sh` | 회차 1개(자원 계단의 (방식, 앱 CPU) 하나 · SSE 연결 계단 하나 · dry-run의 T 찾기 도착률 계단 1벌 중 하나) |
| `scripts/campaign19.sh` | 캠페인 루프(단계 = 자원 계단 · SSE — 단계마다 사용자 확인으로 시작 · 자원 계단은 방식마다 통과하면 위 계단을 건너뛰고 최대 계단은 모두) |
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
- 앱 인스턴스 하나(Q/A 19 · 28 — 나눠 받기는 추후) · 앱 메모리 4g(Q/A 22 — 모든 셀 · 세대형 ZGC) · Redis 제한 시간 기본 200ms(Q/A 23). 셀 사이에 다른 것은 방식과 앱 CPU 수뿐(M2).

## 3. 회차의 흐름(`run19.sh`)

ADR-018 `run18.sh`의 순서를 따른다: 배포(SHA) → 이전 스택 내리기 → 이미지 ID 대조 → 기동 · health → 앱 컨테이너 1개 확인 → 예열 → 시드(`POST /internal/reset?schedules=1&seatsPerSchedule=10000`) → 시계 차 → **실효 설정 대조**(configprops의 `seat.seat-map.*` · `server.compression.*`를 `plan19.py --expected-config`와 대조 — 다르면 하네스 무효 `cond-config-mismatch`) → 스냅숏 before → 부하 → 스냅숏 after → 정합성(`/internal/consistency` — 위반 = 결과가 아니라 결함, M3: 멈추고 보고) → DB 덤프(좌석 쓰기 기록) → 로그 수집 → compose 내리기(볼륨까지 — Redis 값도 회차마다 비워진다: OQ-2b) → 요약.

- 회차마다 compose down -v로 DB · Redis를 비우고 다시 시드한다(회차 격리). 그래서 셀이 바뀌어도 옛 Redis 값(형태 · 형식이 다른 값)이 남지 않는다.
- DB CPU · 앱 CPU · 앱 메모리: 부하 중 `docker stats`(seatlab 컨테이너만) 1초 표본 — 상주 컨테이너는 보지도 건드리지도 않는다.

## 4. 부하(`map19.js`)와 자원 계단(재합의 3)

- **보는 사용자**: `GET /api/schedules/{s}/seats`를 constant-arrival-rate(조회 도착률)로. 응답 바이트 수 = **본문만**(머리 제외 — curl 원본 표본의 `size_download`가 기준).
- **고르는 사용자**: 맵 조회 → 생각 시간(0~2초 균등 · 시드로 결정적) → 맵에서 빈자리로 본 좌석 중 하나(앞쪽 K개 — 고정)를 골라 `POST /api/schedules/{s}/seats/{seatId}/hold`(사용자마다 다른 `X-User-Id`) → 일부는 일정 시간 뒤 해제(비율 고정). 선점 거절 중 `SEAT_NOT_AVAILABLE` = **헛선점**. 도착률 W(고정).
- 좌석 쓰기는 모두 k6에서 오고 홀드 TTL(5분) > 회차 길이(가정 2).
- **자원 계단(주 결과 — Q/A 24 · 27)**: 회차 = (방식, 앱 CPU 수 c) 하나. 부하 = 목표 조회 도착률 T + W(모든 회차 같음). 앱 CPU 계단 C1 < C2 < …(값 · 최대는 고정 — .164 16스레드에서 DB 4코어 · Redis와 나눠 쓰는 한도 안). 회차 판정 = 조회 p99 ≤ 상한 · 선점 p99 ≤ 상한 · 오류율 ≤ 상한(Q/A 9 — 값은 고정 · 앞 몇 초 제외). 방식의 **필요 자원** = 통과한 가장 작은 c. 최대 계단에서도 못 지키면 '이 서버로 불가'.
  - 계단 순서: 방식마다 작은 c부터 올리다 처음 통과하면 그 위는 건너뛴다 — 단 **최대 계단은 모든 방식이 잰다**(같은 자원에서의 응답 시간 비교). 건너뛴 계단은 '통과한 계단 위라 측정 안 함'으로 표에 적는다(조용히 빼지 않음).
  - 계단마다 같은 지표를 잰다: 조회 p50 · p99 · 클라이언트 시간(전송 + 해제 + 파싱 — Q/A 21) · 응답 바이트 · 헛선점 비율 · 화면 나이(M5) · 선점 p99 · 앱 CPU · 앱 메모리 · DB CPU · Redis 실패 수(Q/A 23).
- **T와 D(재합의 4 — Q/A 30 · 31)**: 직접 재는 목표 부하 T = 400/s(Q/A 34 — 처음 500/s였으나 120초 스모크 smoke19-164c에서 캐시 없음 10코어가 못 버팀 · 400은 smoke19-164d에서 10코어 통과) · 필요 부하 D = 40,000/s(README 전제). 방식별 c(T)(T를 처리하는 데 필요한 코어)와 D 추정 필요 코어 = c(T) × D / T(선형 추정이라고 표에 적음). 압축 없는(identity) 셀은 T × 약 0.7MB(≈ 280MB/s)가 1Gbps를 넘어 최대 계단에서 150/s로만 재고(Q/A 32) '네트워크에 막힘'.
- **판정(Q/A 31)**: D 추정 필요 코어가 가장 적은 방식 중 헛선점이 상한(같은 전송 형태 none 대비 +4%p — Q/A 38 · 최대 계단 값) 안인 쪽 · 동률이면 더 단순한 쪽(none < ttl < event < redis · bytes와 objects 동률이면 objects 아님) · 자원 배수(none의 D 추정 ÷ 고른 방식) 함께 · 최대 계단 실패 방식은 D 추정 불가 · 후보 제외.
- **화면 나이 표본**(M5)과 **해제 · 파싱 표본**(Q/A 21)은 앞과 같다.

## 5. SSE(`sse19.py` — Q/A 7 · 11 · 20)

- 회차 = 연결 계단 500 · 1,000 · 2,000 중 하나. 연결을 천천히 연다(초당 연결 수 — 고정). 연결마다 첫 `snapshot` 도착 시각 · 크기, `change` 도착 시각을 기록.
- 전파 지연 = (change 도착 시각) − (그 좌석 쓰기 응답 시각) — 쓰기는 별도 저속 쓰기 부하(k6 · 고르는 사용자와 같은 흐름 · 도착률 고정).
- 연결당 메모리 = 앱 컨테이너 메모리 증가 ÷ 연결 수 · 앱 CPU · 20만 연결 외삽은 추정으로만(결과 문서).
- 셀 = event(bytes-gzip 형태 하나로 고정 — SSE는 캐시 형태와 무관: test-contract-bytes §3) + `push.enabled=true`.

> 하네스 리뷰 루프 1(2026-11-24) 반영: SSE에서 서버 쪽 종료 · 놓친 변경은 결과(유지 연결 수 · 종료 수 · 놓친 비율)로 · 클라이언트 쪽 오류만 무효 · identity 6방식은 최대 계단에서 150/s로 잼(Q/A 32) · 자세한 규칙은 `k6/ADR-019/INTERFACE.md`가 정본.

## 6. 무효(M4)와 결과

- 환경 무효(재측정): k6 연결 오류(바로 끝난 상태 0 — 시간 상한에 닿은 상태 0은 서버 쪽 근거라 결과) · PC 메모리 부족 · PC 링크 끊김 · 송신 지연(k6 쪽 증거 — 예정 대비 실제 송신 차이 · k6 CPU 포화).
- 하네스 무효(재측정): 실효 설정 불일치 · 이미지 ID 불일치 · 시드 대조 불일치 · 계획 요청 수 ≠ 기록 수 · 표본 누락 비율 초과(고정).
- 결함(재측정하지 않음 · 멈추고 보고): 정합성 위반(M3).
- 무효 사유와 회차는 log에 남긴다 — 조용히 빼지 않는다.
- 결과 폴더: `<root>/<campaign>/<단계>/<방식>/rep<k>/` · 회차 폴더 파일은 `INTERFACE.md`가 정본.

## 7. selftest(`selftest19.py` — §5 검증)

작은 고정 입력으로 기대값을 검증한다: 자원 계단 판정(계단 표 → 필요 자원 · 건너뜀 · 최대 계단 · '이 서버로 불가') · Q/A 26 판정(none 통과 → 캐시 불필요 · 동률 규칙) · T 찾기(도착률 계단 → T) · 헛선점 비율 · 화면 나이(표본 + 쓰기 기록 → 좌석 단위 늦음) · 전파 지연 · 해제 · 파싱 집계 · 무효 분류 · `plan19.py`의 셀 17개 · 기대 설정 · 순서 · 시간 예산.

## 8. 검증 순서(task 02)

1. selftest 통과.
2. 로컬 스모크(PC 단독 스택 — 셀 몇 개를 짧게: 결과 파일 모양 · 실효 설정 대조 · 화면 나이 계산이 끝까지 돈다 — 가정 2 실증).
3. .164 스모크(모든 셀 짧게 1회 · 정합성 0 · 지표 수집).
4. dry-run(T 찾기 · 앱 CPU 계단 최대 · GC 로그로 4g 확인 · 예상 시간) → 값 고정(plan19 FIXED) → 측정 전 고정 커밋 → 듀얼 리뷰 루프.
5. dry-run 예상 시간 보고(상한 없음 — Q/A 17) → 캠페인 단계별 사용자 확인(task 03).
