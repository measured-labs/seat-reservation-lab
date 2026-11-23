# k6/ADR-019 하네스 계약 (회차 폴더 · 행 형식 · 무효 사유 · 단계 결과)

> 이 문서가 ADR-019 2단계 하네스의 **연결 계약**이다. 측정 명세는 `docs/plans/2026-11-22/adr-019-measurement/requirement-spec.md`, 하네스 설계는 같은 폴더의 `harness-design.md`다.
> - 쓰는 쪽: `scenarios/map19.js`(행 · k6 요약) · `scripts/run19.sh`(회차 폴더 · 표본 · 덤프) · `scripts/sse19.py run`(SSE 기록).
> - 읽는 쪽: `scripts/stale19.py` · `decode19.py` · `sse19.py analyze` · `summarize19.py` · `campaign19.sh` · `selftest19.py`.
> - 구현과 이 문서가 다르면 구현의 결함이다(바꾸려면 이 문서를 먼저 고친다).
> - 수치(계단 · 상한 · 비율 · 표본률 · 판정 값 · 시간)의 출처는 `scripts/plan19.py` 한 곳이다. **지금은 잠정 값이다(`FIXED = False`)** — dry-run 뒤 측정 전 고정 커밋에서 고정한다(M1).
>   `FIXED = False`이면 run19.sh는 `--smoke` · `--dry-run` · `--simulate`만, campaign19.sh는 `--dry-run` · `--simulate`만 받는다.
> - 재사용(고치지 않는다 — source · import): ADR-009 `scripts/lib.sh`(원격 실행 · 배포 · 시계 차 · health · reset · consistency · actuator) · ADR-014 `scripts/lib14.sh`
>   (이미지 ID · reset 재시도 · PC 표본 줄 · 표본기 멈춤) · `pclink14.sh` · `pccheck14.sh` · `scenarios/lib14.js`(결정적 난수) · compose `ADR-009/compose.yml` +
>   `compose.tmpfs.yml` + `ADR-014/compose.expiry.yml`(이미지 고정 · nofile). ADR-018에서는 방식(동결 · 이미지 고정 · 재측정 루프 · 결과 폴더)만 따른다.

## 0. 용어

- **셀**(17방식 — 명세 Q/A 14): `none-gzip` · `none-identity` · `{ttl1,ttl5,redis1,redis5,event}-bytes-gzip` · `…-bytes-identity` · `…-objects`. 셀마다 다른 것 =
  `seat.seat-map.mode` · `ttl` · `cache-form` · `bytes-encoding`와 `server.compression.enabled`(gzip 셀 켬 · identity 셀 끔) · k6 `Accept-Encoding`(gzip 셀 `gzip` · identity 셀 보내지 않음).
  SSE 셀 `sse500` · `sse1000` · `sse2000` = `event-bytes-gzip` + `seat.seat-map.push.enabled=true`(연결 수만 다름).
- **단계**: `wall`(벽 찾기 — 조회 도착률 계단) · `fixed`(공통 고정 부하 — 도착률 하나) · `sse`(연결 계단 하나 + 저속 쓰기). 단계는 캠페인을 따로 돌린다(사용자 확인 — 단계마다).
- **회차**: (단계, 셀, rep). wall · fixed 각 17 × 3 = 51 · sse 3. 순서 = `plan19.py --order <단계>`(열 = 순번 · rep · 셀 — 회차 r은 셀 목록을 (r − 1) × 6칸 회전).
- **보는 사용자**(view) · **고르는 사용자**(pick) — 설계 §4. 시각은 모두 **서버 시계 ms**(PC ms + k6 직전 시계 차 `CLOCK_OFFSET_MS`) — 단, `k6-window.json` · `sse-window.json` ·
  `timeline-stats.jsonl`의 `t_ms`와 행의 `el`은 PC ms(자원 표본과 같은 축).

## 1. 결과 폴더

`<results-root 기본 k6/ADR-019/results>/<캠페인 id>/<단계>/<셀>/rep<k>/` — 재측정은 앞 시도를 `rep<k>.attempt<n>`로 옮긴다. 캠페인 단계 폴더(`<id>/<단계>/`)에는
`order.txt` · `plan.json` · `images.json` · `start-conditions.json|.log` · `CAMPAIGN.log` · `runner.log` · `campaign19.json`(끝 집계). `<id>/MATRIX.log` = 회차 한 줄씩.
스모크 결과(`smoke19-*`)는 커밋 대상이 아니다.

## 2. 회차 폴더 파일

| 파일 | 쓰는 쪽 | 내용 |
|---|---|---|
| `plan.json` | run19 | `plan19.py --render` 그대로(+ `smoke` · `over`) — 판정 값(`judge`) · 계획 요청 수(`planned`) · 기대 설정 |
| `images.json` · `meta.json` | run19 | 이미지 ID 고정 · SHA · 하네스 해시 · k6 버전 · sha256 · 앱 · 자원 env · 프로젝트 · 고정 도착률 |
| `compose.log` · `errors.log` · `harness-reasons.txt` | run19 | 기동 로그 · 오류 · 하네스 무효 사유(한 줄에 하나) |
| `app-instances.txt` | run19 | 앱 컨테이너 이름(정확히 1줄) |
| `seed.json` · `seed-check.json` · `recovery.log` | run19 | reset 응답 · 시드 대조(회차 1 · 좌석 1만 · 모두 AVAILABLE · 홀드 0 · 예약 0) |
| `warmup/` | run19 · map19 | 예열 k6 요약 · 로그(판정에 쓰지 않음) |
| `app-config.json` | run19 | configprops(`seat.seat-map` · `seat.hold` · `server*` · hikari — 비밀 제외) · 컨테이너 자원 · nofile · JAVA_TOOL_OPTIONS · **`encoding_probe`**(§2.1) |
| `config-check.json` | plan19 | 실효 설정 대조 `{reasons, detail, notes}` |
| `snap-before.json` · `snap-after.json` (sse: + `snap-opened.json`) | summarize19 --snap | 앱 지표: `seat.seatmap.requests{mode,source}` · `age` · `redis.failures{op}` · `push.connections` · `signal.failures` · JVM 힙 · GC 멈춤 · 프로세스 CPU |
| `rows19.log.gz` | map19 | 행(§3.2) — k6 `--log-format=json` 줄의 `msg`가 행 JSON |
| `k6-summary.json` · `k6-stdout.log.gz` | map19 | k6 요약(§3.1) |
| `k6-window.json` | run19 | `{t0_ms, t1_ms, exit, clock_offset_ms_given}`(PC ms — 부하 창) |
| `clock-offset.json` | run19 | 부하 앞 · 뒤 시계 차(lib.sh clock_offset) |
| `timeline-stats.jsonl` | run19 | `docker stats` 1초 — 이 프로젝트 app · db · redis만: `{t_ms(PC), Name, CPUPerc, MemUsage, …}` |
| `timeline-client.jsonl` | run19 | k6 PC 5초: `{t, k6_pcpu, k6_rss_kb, load, mem_avail_kb}` |
| `consistency.json` | lib.sh | `/internal/consistency` — `v_*` 키가 위반 수 |
| `db-dump.json` | run19 | `{seats, available, held:[HELD 좌석 id], reserved, holds:[{seat, user, held_ms, expires_ms}], now_ms}` |
| `app.log.gz` · `db.log.gz` · `redis.log.gz` · `logs-status.txt` | run19 | 컨테이너 로그(회차 시작부터) |
| `pc-link.json` | pclink14 | PC 링크 끊김 `{readable, down, …}` |
| `samples/`(fixed) | run19 | `index.jsonl` 줄 `{i, t_ms, ce, code, size, time_total, time_starttransfer}` · `s<i>.body`(curl 원본 — gzip을 풀지 않은 본문 · 머리 제외) · `s<i>.hdr` |
| `decode.json`(fixed) | decode19 | §6 |
| `stale.json` | stale19 | `{bad_rows, false_hold, stale}` §5 |
| `sse-opened.json` · `sse-conns.jsonl` · `sse-frames.jsonl.gz` · `sse-window.json` · `sse19.log`(sse) | sse19 · run19 | §7 |
| `summary19.json` · `status` | summarize19 · run19 | 회차 판정(§8) · 마지막 status 한 줄 |

### 2.1 실효 설정 대조(`cond-config-mismatch`)

- configprops 대조 키 = `plan19.py --expected-config <셀>`: `seat.seat-map.{mode, ttl, cacheForm, bytesEncoding, push.enabled}` · `server.{compression.enabled, compression.mimeTypes, tomcat.maxConnections}` ·
  `seat.hold.{expiryMode, ttl, maxPerUser, strategy}` · `spring.datasource.hikari.maximumPoolSize`.
- **Spring Boot 3.5의 configprops는 `server` 빈에 `compression`을 드러내지 않는다**(로컬 스모크 실측 — `server` 키: error · jetty · maxHttpRequestHeaderSize · netty · port · reactive · servlet · shutdown · tomcat · undertow).
  그래서 `server.compression.*`이 configprops에 없으면 `notes`에 적고 **행동 대조**(`encoding_probe`)를 실효 값으로 쓴다(있으면 configprops 값도 대조한다):
  시드 뒤 맵 GET 두 번 — `Accept-Encoding: gzip` 요청의 Content-Encoding = 압축 켬 셀만 `gzip`(objects = Tomcat · bytes-gzip = 담긴 gzip · bytes-identity + 압축 끔 = JSON — test-contract-bytes §2) ·
  머리 없는 요청 = 모든 셀 압축 없음. 상태 200이 아니거나 다르면 불일치.

## 3. k6(`map19.js`)

### 3.1 요약(`k6-summary.json` — 계단 i마다)

| 지표 | 뜻 |
|---|---|
| `iterations{scenario:view<i>}` · `dropped_iterations{scenario:view<i>}` | 보낸 반복 · 보내지 못한 반복(VU 부족 — 서버가 못 따라옴) |
| `view_n_<i>` · `view_ok_<i>` · `view_5xx_<i>` · `view_conn_<i>` · `view_oth_<i>` | 응답 수 · 200 · 5xx · 상태 0(연결 실패 · 시간 초과) · 그 밖 |
| `view_ms_<i>`(p50 · p99) · `view_ttfb_<i>` · `view_judged_<i>` | 판정 표본 = 계단 시작 + `STEP_WARM_S` 뒤에 보낸 200 응답의 요청~마지막 바이트 · 첫 바이트 · 그 수 |
| `view_gzip_<i>` · `view_cl_<i>` | Content-Encoding gzip인 200 수 · Content-Length(있을 때 — 본문 바이트 · 머리 제외. Tomcat 압축 응답은 chunked라 없다 → 셀 본문 바이트는 §6 표본이 정본) |
| `data_received{scenario:view<i>}` | 받은 바이트(머리 포함 — 네트워크 확인용) |
| `iterations{scenario:pick}` · `dropped_iterations{scenario:pick}` · `pick_map_ms` | 고르는 사용자 반복 · 그 맵 조회 시간 |

### 3.2 행(`rows19.log.gz` — 한 줄 하나 · 시각 = 서버 ms)

| k | 필드 |
|---|---|
| `v` 표본(fixed — 반복 번호 mod `SAMPLE_EVERY` = 0) | `st` 계단 · `it` · `t0` 보낸 · `t1` 받은 · `s` 상태 · `ce` · `cl` · `n` 좌석 수 · `sold` 팔린(available=false) 좌석 id 목록 · (`err`: parse) |
| `m` 고르는 맵 | `st` · `it` · `u` 사용자 · `t0` · `t1` · `s` · `n` · `cand` 후보 수(빈자리 중 앞쪽 `PICK_TOP_K`) |
| `h` 선점 | `st` · `el`(PC ms — pick 시작부터) · `it` · `u` · `seat` · `tm`(본 맵 받은 시각) · `t0` · `t1` · `s` · `c`(거절 code) · `hid` · `ms`(응답 시간) · `rel`(해제 몫) |
| `r` 해제 | `st` · `it` · `u` · `seat` · `hid` · `t0` · `t1` · `s`(204) · `c` · `ms` |

- 고르는 사용자: 생각 시간 · 좌석 고르기 · 해제 여부 · 해제 지연 = 시드 `SEED|STAGE|REP|pick|it`(lib14.js mulberry32 · fnv1a). 사용자 = `USER_BASE[단계] + it`(1인 한도 2에 걸리지 않음).
- 헛선점 = `h`의 `s` 409 + `c` `SEAT_NOT_AVAILABLE`.

## 4. 단계 결과 모양(`summary19.json`)

- 공통: `stage · cell · rep · fixed · config · steps[] · false_hold · false_hold_by_step[] · hold_all{n, p50, p99} · pick{planned, rows, dropped} · resources{app|db|redis: n, cpu_mean(코어), mem_max_mib, mem_p50_mib}` ·
  `resources_by_step[]`(계단마다 warm 뒤) · `write_record` · `consistency{violations, max_per_user}` · `app_metrics`(스냅숏 차 — 좌석 맵 요청 `source` · Redis 실패 `op` · GC) · `reasons` · `status`.
- `steps[i]` = `{step, rate, planned, iterations, dropped, n, ok, s5, conn, oth, judged, gzip, view_p50, view_p99, ttfb_p99, cl_p50, data_received, hold_n, hold_p50, hold_p99, err_rate, pass, why[]}`.
  `hold_*` = 그 계단 `h` 행 중 계단 시작 + warm 뒤에 보낸 201 · 409의 `ms`(가장 가까운 순위 백분위).
- **wall**: `wall = {baseline_hold_p99, baseline_eff_ms, first_fail, limit}`. 계단 판정(Q/A 9): `view_p99 ≤ MAP_P99_LIMIT_MS` · `hold_p99 ≤ max(첫 계단 hold_p99, HOLD_P99_FLOOR_MS) × HOLD_P99_FACTOR` ·
  `(s5 + conn + dropped) ÷ planned ≤ ERR_RATE_MAX` · 판정 표본 없음 = 어김(`no-sample`). **한계 = 처음 어긴 계단 바로 아래 계단의 도착률**(첫 계단부터 어기면 0 · 다 지키면 마지막 계단).
- **fixed**: `stale`(§5) · `stale_samples{rows, good, expected}` · `decode`(§6 요약) · `client_ms{p50, p99}` = 조회 p50 · p99 + 해제+파싱 p50 · p99 · `overload`(계획 부하를 다 보내지 못함 — 무효가 아니라 표지).
  고정 도착률 = `summarize19.py --fixed-rate <wall 단계 폴더>` = ⌊(셀별 한계의 3회 중앙값 중 최솟값) × `FIXED_RULE_FRAC` ÷ `FIXED_RULE_ROUND`⌋ × `FIXED_RULE_ROUND`(셀이 빠지거나 0이면 정하지 않음).
- **sse**: `sse = {conns, ready, snap_ms_p50 · p99(연결 → 첫 맵), snap_bytes_p50, container_mem{before_mib, after_mib, per_conn_kib}, heap{…}, propagation}` · `resources_write`(저속 쓰기 창).
  연결당 메모리 = (모든 연결이 첫 맵을 받은 뒤 6초의 앱 컨테이너 메모리 중앙값 − 열기 전 6초 중앙값) ÷ 준비된 연결 수(20만 외삽은 결과 문서에서 추정으로만).

## 5. 화면 나이 · 헛선점(`stale19.py` — M5)

- 바뀐 시각 = k6 쓰기 응답 받은 시각(`h` 201 → 팔림 · `r` 204 → 빔 — 커밋보다 늦다: 늦음을 작게 잰다). 회차 시작 = 모든 좌석 빔(시드 대조).
- 표본 `v`(받은 시각 `t1`)마다 `t1`까지 바뀐 적 있는 좌석(touched)에서: 보인 값 ≠ 실제 값이면 — 다음 쓰기 응답이 `t1` 뒤 `STALE_AHEAD_TOL_MS` 안에 와서 보인 값이 되면 **앞섬**(늦음 아님) ·
  아니면 **늦음 = t1 − 마지막 바뀐 시각**. 한 번도 안 바뀐 좌석을 팔림으로 보이면 **설명 안 됨**.
- `late_frac` = 늦은 (표본, 좌석) ÷ touched (표본, 좌석) · `late_ms_p50 · p99`(늦은 쌍) · `resp_late_ms_p50 · p99`(표본마다 가장 늦은 좌석 — 없으면 0) · `ahead_pairs` · `unexplained`.
- 서버 지표 `seat.seatmap.age`는 형태 사이 비교에 쓰지 않는다(M8).

## 6. 해제 · 파싱(`decode19.py` — Q/A 16 · 21)

- 고정 부하 중(warm + 5초 뒤 2초 간격) curl로 실제 응답 `DECODE_SAMPLES`개를 원본으로 저장 → 부하가 끝나고 스택을 내린 뒤 PC에서 표본마다 `DECODE_REPEAT`번: 해제(gzip이면 `gzip.decompress`) · 파싱(`json.loads`).
- `decode.json` = `{repeat, errors, samples, measurements, gunzip_ms_p50 · p99, parse_ms_p50 · p99, decode_ms_p50 · p99(같은 반복의 해제+파싱), wire_bytes_p50(전송 본문), json_bytes_p50, per_sample[]}`.
  파싱 시간은 Python json 값 — 셀 사이 비교용.

## 7. SSE(`sse19.py` — Q/A 7 · 11 · 20)

- 연결을 초당 `SSE_OPEN_RATE`개로 연다(HTTP/1.1 · chunked 풀기 · 표준 라이브러리 asyncio). 모든 연결이 첫 `snapshot`을 받거나 `SSE_OPEN_TIMEOUT_S`가 지나면 `sse-opened.json` `{t_ms, t_all_sent, conns, ready, failed, timeout}`
  → run19가 5초 뒤 스냅숏(`snap-opened.json`) → 저속 쓰기(map19 pick만 — `SSE_WRITE_RATE`/s × `SSE_WRITE_S`초) → `SSE_SETTLE_S` 뒤 멈춤 파일 → 연결을 닫고 기록.
- `sse-conns.jsonl` 줄 `{c, t_open, t_hdr, status, t_snap, snap_bytes, n_change, n_ping, err, t_close}` · `sse-frames.jsonl.gz` 줄 `{c, t, s:[[좌석, 빔 여부]…]}` ·
  `sse-window.json` `{t_start_ms, t_opened_ms, t_write0_ms, t_write1_ms, t_stop_ms}`(PC ms).
- 전파 지연(`propagation`): 연결 c가 쓰기 w(`h` 201 · `r` 204)를 받아야 하는 조건 = 첫 맵을 w 송신 전에 받았고 w 응답 전에 닫히지 않음. c의 그 좌석 change 중 w 송신 뒤 ·
  같은 좌석에 같은 값을 쓰는 다음 쓰기 송신 전에 처음 w의 값을 실은 것 → 지연 = 도착 − w 응답 받은 시각(음수 가능). 그 창에 다른 값 change만 있으면 **합쳐짐** · 아무것도 없으면 **놓침**.
  `{expected, delivered, coalesced, missed, miss_frac, lat_ms_p50, lat_ms_p99, lat_ms_max}`.

## 8. 무효 사유와 분류(M4)

status = `ok` · `invalid:<사유,…>` · `defect:consistency`. 분류(`summarize19.kind_of` = `campaign19.sh kind_of`): 아래 환경 사유가 하나라도 있으면 env · 그 밖 무효 = harness · defect는 재측정하지 않고 멈춘다(campaign exit 9).

| 사유 | 분류 | 조건 |
|---|---|---|
| `k6-conn-error` | 환경 | fixed · sse: 연결 실패(상태 0) 하나라도 · wall: 처음 어긴 계단까지 중 조회 p99 · 선점 p99를 지킨 계단에 연결 실패(막힌 계단의 연결 실패는 결과 — 오류율로 센다) |
| `pc-mem-low` | 환경 | PC MemAvailable < `PC_MEM_RUN_MIN_KB`(부하 중 5초 표본) |
| `pc-link-down` | 환경 | PC 링크 끊김 ≥ 1 |
| `pc-link-missing` | 하네스 | 링크 기록을 못 읽음 |
| `cond-config-mismatch` | 하네스 | §2.1 |
| `cond-image-mismatch` · `aux-image-mismatch` | 하네스 | 이미지 ID ≠ images.json |
| `seed-mismatch` · `seed-check-failed` | 하네스 | 시드 대조 불일치 · 실패 |
| `request-count-mismatch` | 하네스 | 계단마다 보낸 + 보내지 못한 반복 ≠ 계획(±1) · 응답 수 ≠ 보낸 반복 · 고르는 사용자 맵 행 + 보내지 못한 반복 ≠ 계획(±1) |
| `accept-encoding-mismatch` | 하네스 | gzip 셀의 200 중 gzip 아닌 것 · identity 셀의 gzip 응답 |
| `sample-missing` | 하네스 | fixed 표본(좌석 수 = 1만 · 파싱 성공) < 기대(보낸 반복 ÷ `SAMPLE_EVERY`) × (1 − `SAMPLE_MISSING_MAX`) |
| `decode-missing` · `decode-failed` | 하네스 | fixed 해제 · 파싱 표본 < `DECODE_SAMPLES` · 실패 |
| `write-record-mismatch` | 하네스 | DB HELD 좌석 ≠ k6 쓰기 기록상 마지막이 선점인 좌석(가정 2) |
| `no-holds` | 하네스 | wall · fixed에서 선점 시도 0 |
| `sse-missing` · `sse-open-missing` · `sse-open-timeout` · `sse-miss` · `sse19-exit-<n>` | 하네스 | SSE 기록 없음 · 첫 맵 시한 초과 · 놓침 비율 > `SSE_MISS_MAX` · 클라이언트 비정상 종료 |
| `rows-missing` · `rows-broken` · `k6-summary-missing` · `k6-window-missing` · `stats-missing` · `k6-exit-<n>` | 하네스 | 기록 없음 · 깨짐 · k6 비정상 종료 |
| `deploy-failed` · `compose-up-failed` · `compose-down-failed` · `unhealthy` · `app-instances-not-one` · `reset-failed` · `warmup-failed` · `seed-failed` · `clock-offset-bad` · `app-config-failed` · `app-snap-failed` · `app-log-missing` · `end-check-failed` · `db-dump-failed` · `db-dump-missing` · `consistency-missing` · `stale-failed` · `meta-write-failed` · `summarize-failed` | 하네스 | 회차 절차 실패(summarize-failed는 캠페인이 멈춘다 — exit 8) |
| `defect:consistency` | 결함 | `/internal/consistency`의 `v_*` > 0(M3 — 결과가 아니라 결함 · 멈추고 보고) |

- 재측정(campaign19): 자리마다 환경 2번 · 하네스 2번(따로) · 연속 무효 5회 정지 · 무효 사유와 회차는 `CAMPAIGN.log` · `MATRIX.log`에 남는다(조용히 빼지 않는다).

## 9. 캠페인 집계(`campaign19.json`)

- `table[셀]` = status ok 회차만: wall `{reps, limit(중앙값), limit_range, limits}` · fixed `{reps, false_hold, view_p99, hold_p99, db_cpu, app_cpu, stale_late_p50 · p99 · frac, client_p50 · p99, wire_bytes}`(각 중앙값 + `_range`) ·
  sse `{ready, snap_ms_p99, prop_p50, prop_p99, per_conn_kib, app_cpu_write}`.
- fixed `decision`(Q/A 10 — 값은 plan19 `DECIDE_*`): 같은 전송 형태의 none 대비 헛선점 +`DECIDE_FALSE_HOLD_PP`%p 안 · 선점 p99 `DECIDE_HOLD_P99_FACTOR`배 안 = 후보 →
  DB CPU 최소(차 `DECIDE_DB_CPU_TIE` 안 = 동률 → 벽 찾기 한계가 높은 쪽 — `--wall`). 기본값 결정은 사람이 한다.

## 10. 로컬 검증(`run19.sh --local`)

- `--smoke --worktree --local` + 환경 `LOCAL19_HOME`(배포 폴더 뿌리): ssh 감싸개로 이 PC의 docker에 띄운다 · compose 프로젝트 `seatlab19local`(다른 프로젝트 · 상주 컨테이너를 건드리지 않음) ·
  db 포트 공개 없음(`compose.local19.yml`) · 자원 = plan19 `RES_LOCAL`(tmpfs · DB 메모리 한도만 작게). 측정에는 쓰지 않는다.
