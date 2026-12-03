# k6/ADR-019 하네스 계약 (회차 폴더 · 행 형식 · 무효 사유 · 단계 결과)

> 이 문서가 ADR-019 2단계 하네스의 **연결 계약**이다. 측정 명세는 `docs/plans/2026-11-22/adr-019-measurement/requirement-spec.md`(재합의 3 — Q/A 24~29 · 재합의 4 — Q/A 30 · 31), 하네스 설계는 같은 폴더의 `harness-design.md`(§4가 자원 계단 정본)다.
> 재합의 4가 바꾼 것: 직접 재는 목표 부하 `T_RATE` = 300/s(재합의 4에서 500/s → Q/A 34로 400/s → Q/A 42로 300) · 필요 부하 `D_RATE` = 40,000/s(직접 재지 않음 — D 추정 필요 코어 = c(T) × D ÷ T, 선형 추정) · 판정 = D 추정 필요 코어 최소(§9 — 'Q/A 26 ① 캐시 없음이 통과하면 캐시 불필요'는 없앴다) ·
>   압축 없는(identity) 셀은 T × 응답 크기 > 1Gbps라 **네트워크에 막힘** — 최대 계단만 재고 계단을 오르지 않는다(§0 · §9).
> - 쓰는 쪽: `scenarios/map19.js`(행 · k6 요약) · `scripts/run19.sh`(회차 폴더 · 표본 · 덤프) · `scripts/sse19.py run`(SSE 기록).
> - 읽는 쪽: `scripts/stale19.py` · `decode19.py` · `sse19.py analyze` · `summarize19.py` · `campaign19.sh` · `selftest19.py`.
> - 구현과 이 문서가 다르면 구현의 결함이다(바꾸려면 이 문서를 먼저 고친다).
> - 수치(앱 CPU 계단 · 목표 부하 T · W · 상한 · 비율 · 표본률 · 판정 값 · 시간)의 출처는 `scripts/plan19.py` 한 곳이다. **측정 전 고정(`FIXED = True` · 2026-11-24 · M1)** —
>   하네스 리뷰 루프 1이 더한 값(`IDENTITY_MEASURE_RATE` · `STATS_MAX_GAP_S` · `PC_SAMPLE_MAX_GAP_S` · `SERVER_SAT_FRAC` · `SEND_LAG_P99_MAX_MS` · `K6_CPU_SAT_FRAC` · `K6_REQ_TIMEOUT_S` · `TIMEOUT_EVIDENCE_FRAC`)은 '고정(2026-11-24 · 하네스 리뷰 루프 1)'이고,
>   같은 리뷰로 `STALE_AHEAD_TOL_MS`(§5 — K9) · `SSE_MISS_MAX`(§7 — K15)는 없앴다. 하네스 리뷰 루프 2가 더한 값(`QUIET_MAX_S` · `COLLECT_S` · `SSE_MEM_WIN_S` · `DECODE_GAP_S` · `LINK_MB_S` —
>   `QUIET_MAX_S` · `DECODE_GAP_S`는 run19.sh에 있던 값(180초 · 2초)을 그대로 옮김)은 '고정(2026-11-24 · 하네스 리뷰 루프 2)'이다(기존 고정 값은 바꾸지 않았다 — `IDENTITY_MEASURE_RATE` 150 그대로). 하네스 리뷰 루프 3이 더한 값(`HOST_OTHER_CPU_MAX` · `WRITE_AMBIGUOUS_MAX` · `CONSISTENCY_KEYS` · `SEAT_MAP_FIELDS`)은 '고정(2026-11-24 · 하네스 리뷰 루프 3)'이고 `DECIDE_FALSE_HOLD_PP`는 +2 → +4%p(Q/A 38)다. `PC_OTHER_CPU_MAX`(4코어 — PC 감시)는 '고정(2026-11-25 · Q/A 45)'이다(Q/A 44의 기본값 2코어를 조용한 PC 실측 smoke19-164k — 측정 밖 2.40~2.76코어 — 으로 바꿈). `FIXED = False`이면 run19.sh는 `--smoke` · `--dry-run` · `--simulate`만, campaign19.sh는 `--dry-run` · `--simulate`만 받는다. T 찾기(`tfind`)는 값을 정하는 도구라 언제나 `--smoke`로만 돈다.
> - 재사용(고치지 않는다 — source · import): ADR-009 `scripts/lib.sh`(원격 실행 · 배포 · 시계 차 · health · reset · consistency · actuator) · ADR-014 `scripts/lib14.sh`
>   (이미지 ID · reset 재시도 · PC 표본 줄 · 표본기 멈춤) · `pclink14.sh` · `pccheck14.sh` · `scenarios/lib14.js`(결정적 난수) · compose `ADR-009/compose.yml` +
>   `compose.tmpfs.yml` + `ADR-014/compose.expiry.yml`(이미지 고정 · nofile). ADR-018에서는 방식(동결 · 이미지 고정 · 재측정 루프 · 결과 폴더)만 따른다.

## 0. 용어

- **셀**(17방식 — 명세 Q/A 14): `none-gzip` · `none-identity` · `{ttl1,ttl5,redis1,redis5,event}-bytes-gzip` · `…-bytes-identity` · `…-objects`. 셀마다 다른 것 =
  `seat.seat-map.mode` · `ttl` · `cache-form` · `bytes-encoding`와 `server.compression.enabled`(gzip 셀 켬 · identity 셀 끔) · k6 `Accept-Encoding`(gzip 셀 `gzip` · identity 셀 보내지 않음).
  SSE 셀 `sse500` · `sse1000` · `sse2000` = `event-bytes-gzip` + `seat.seat-map.push.enabled=true`(연결 수만 다름).
- **단계**(재합의 3 — 명세 Q/A 24~27):
  - `resource`(자원 계단 — 주 결과): 회차 = (셀, 앱 CPU 수 c, rep). 부하 = 목표 조회 도착률 `T_RATE`(300/s — Q/A 42 · 이력 500 → Q/A 34로 400 → Q/A 42로 300: 예열 보강 뒤 400/s 5번 중 2번 부하 중간 순간 피크로 실패 — log CS-1) + 고르는 사용자 `W_RATE`(모든 회차 같음) · 앱 CPU = compose `APP_CPUS`(c) — 그 밖 자원 · JVM 옵션은 모든 회차 같다(M2).
    앱 CPU 계단 = `CPU_STEPS`(오름차순 · 마지막 = 최대 계단 · 최대 ≤ `CPU_MAX_ALLOWED` = .164 16스레드 − DB 4 − Redis 1 − 여유 1).
  - **네트워크에 막힌 셀**(`plan19.net_bound` · `plan19.py --net-bound <셀>` — Q/A 31): 압축 없는(identity) 셀이고 `T_RATE` > `IDENTITY_NET_RATE`(1Gbps ÷ 비압축 맵 약 0.7MB ≈ 170/s)이면 —
    지금 값으로 `none-identity` · `*-bytes-identity` 6방식. 계획 단계에서 정한다: 그 셀의 계단 = 최대 계단 하나(`plan19.ladder_of`) · 계단 오르기 안 함 · c(T) · D 추정 없음 · 판정 후보 제외.
    **잰 부하 = `IDENTITY_MEASURE_RATE`(150/s — 1Gbps 아래 · 명세 Q/A 32)**: T 300/s로 재면 .164 회선을 꽉 채워 상주 서비스가 느려질 수 있어 회선 아래 부하로 지표(화면 나이 · 헛선점 · CPU 등)만 얻고,
    'T에서는 네트워크에 막힘'은 계산(300/s × 약 0.7MB ≈ 210MB/s > 125MB/s)으로 적는다. 표에는 잰 부하가 T와 다르다고 나눠 적는다(§9 `rate_note`).
    그 회차의 회선 사용(하네스 리뷰 루프 2 L9 — `plan19.py --budget`의 `identity_wire`) = (조회 150 + 고르는 사용자 W 10) × 약 0.7MB + curl 표본(0.7MB ÷ `DECODE_GAP_S` 2초)
    ≈ 112MB/s ≈ 1Gbps의 약 90%(넘으면 budget 문제 · exit 1).
  - `sse`(연결 계단 하나 + 저속 쓰기 — 앱 CPU = 최대 계단).
  - `tfind`(T 찾기 — dry-run 도구 · 캠페인 단계 아님 · `--smoke`만): none-gzip × 최대 계단 앱 CPU에서 조회 도착률 계단 `TFIND_STEPS`를 올려 기준을 겨우 지키는 도착률 = T 후보(`summarize19.py --tfind`).
  - 단계는 캠페인을 따로 돌린다(사용자 확인 — 단계마다).
- **자리 · 회차**: 캠페인 자리 = (rep, 셀) — resource 17 × 3 = 51 · sse 3. 순서 = `plan19.py --order <단계>`(열 = 순번 · rep · 셀 — 회차 r은 셀 목록을 (r − 1) × 6칸 회전).
  resource 자리마다 앱 CPU 계단은 캠페인이 오른다(§9). 회차 하나 = run19.sh 한 번.
- **보는 사용자**(view) · **고르는 사용자**(pick) — 설계 §4. 시각은 모두 **서버 시계 ms**(PC ms + k6 직전 시계 차 `CLOCK_OFFSET_MS`) — 단, `k6-window.json` · `sse-window.json` ·
  `timeline-stats.jsonl`의 `t_ms`와 행의 `el`은 PC ms(자원 표본과 같은 축).

## 1. 결과 폴더

`<results-root 기본 k6/ADR-019/results>/<캠페인 id>/<단계>/<자리>/rep<k>/` — 자리 = resource `<셀>/c<앱 CPU>` · sse · tfind `<셀>`. 재측정은 앞 시도를 `rep<k>.attempt<n>`로 옮긴다.
캠페인 단계 폴더(`<id>/<단계>/`)에는 `order.txt` · `plan.json`(resource는 `ladder` — 앱 CPU 계단) · `images.json` · `start-conditions.json|.log` · `CAMPAIGN.log`(RUN · END · SKIP · STUCK · CLIMB 줄) · `runner.log` · `campaign19.json`(끝 집계).
`<id>/MATRIX.log` = 회차 한 줄씩(단계 · 자리 · rep · 시도 · status).
스모크 결과(`smoke19-*`)는 커밋 대상이 아니다.

## 2. 회차 폴더 파일

| 파일 | 쓰는 쪽 | 내용 |
|---|---|---|
| `plan.json` | run19 | `plan19.py --render` 그대로(+ `smoke` · `over` · `local`) — `cpus` · `slot` · 자원(`res` · `res_local` — APP_CPUS = c) · 판정 값(`judge`) · 계획 요청 수(`planned`) · 기대 설정(`app_cpus` · `containers` · `jvm` 포함) |
| `images.json` · `meta.json` | run19 | 이미지 ID 고정 · SHA · 하네스 해시 · k6 버전 · sha256 · 앱 · 자원 env · 프로젝트 · `app_cpus` · `slot` |
| `compose.log` · `errors.log` · `harness-reasons.txt` | run19 | 기동 로그 · 오류 · 하네스 무효 사유(한 줄에 하나) |
| `app-instances.txt` | run19 | 앱 컨테이너 이름(정확히 1줄) |
| `seed.json` · `seed-check.json` · `recovery.log` | run19 | reset 응답 · 시드 대조(회차 1 · 좌석 1만 · 모두 AVAILABLE · 홀드 0 · 예약 0) |
| `warmup/` | run19 · map19 | 예열 k6 요약(`k6-summary.json`) · 로그. 예열(plan.json `warmup` — Q/A 41) = 시드 reset 전 · 30초 · 쓰기 5/s · 조회 도착률 = 그 셀의 잰 부하(resource = 그 회차 부하 T 300/s · identity 셀 150/s · sse · tfind = T) — 모든 셀 같은 규칙(M2) · resource 판정 제외 구간 `RES_WARM_S` 20초. **예열 실제 부하 검사**(하네스 리뷰 루프 5 codex 1 — §4 `warmup` · §8 `warmup-short`): 요약의 `iterations{scenario:view0}` · `dropped_iterations{scenario:view0}` ↔ 계획(도착률 × 길이) |
| `app-config.json` | run19 | configprops(`seat.seat-map` · `seat.hold` · `server*` · hikari — 비밀 제외) · 컨테이너 자원(`containers[].cpu` = docker inspect NanoCpus) · nofile · JAVA_TOOL_OPTIONS · **`encoding_probe`**(§2.1) · **`system_cpu_count`**(지표 `system.cpu.count` — JVM이 보는 CPU 수) |
| `quiet.log` | run19 | 앱이 밀린 요청을 다 처리할 때까지 기다린 기록(예열 뒤 · 시드 뒤 · 부하 뒤 — health 응답 < 1초 3번 연속 · 상한 `QUIET_MAX_S` 180초 — plan.json `quiet_max_s`). 작은 앱 CPU에서 예열 · 부하의 밀린 요청이 설정 수집 · 스냅숏을 시간 초과시키지 않게(하네스 조회는 60초 상한). **상한에 닿으면** `quiet-timeout`(부하 뒤는 `quiet-timeout-load` — §4 과부하 허용) |
| `config-check.json` | plan19 | 실효 설정 대조 `{reasons, detail, notes}`(`--cpus` — 앱 CPU 포함) |
| `snap-before.json` · `snap-after.json` (sse: + `snap-opened.json`) | summarize19 --snap | 앱 지표: `seat.seatmap.requests{mode,source}` · `age` · `redis.failures{op}` · `push.connections` · `signal.failures` · JVM 힙 · GC 멈춤 · 프로세스 CPU · `jvm.compilation.time`(JIT — 관측). 등록되지 않은 지표(actuator 404) = `null` · **그 밖 조회 실패(시간 초과 · 5xx) = `null` + `_failed`에 이름**(하네스 리뷰 루프 4 P4 — §8 `metrics-missing`). 태그 조회는 태그 키 · 값을 URL 인코딩한다(smoke19-164f — 공백 · 따옴표 값의 조회 실패 오탐) |
| `snap-jit-prewarm.json` · `snap-jit-warmed.json` | summarize19 --snap … jvm.compilation.time | 관측(Q/A 41 — 판정에 쓰지 않음): 예열 전 · 예열 뒤(시드 전) JIT 컴파일 시간. 실패하면 파일 없음(무효 아님 — `jit.missing`) |
| `rows19.log.gz` | map19 | 행(§3.2) — k6 `--log-format=json` 줄의 `msg`가 행 JSON |
| `k6-summary.json` · `k6-stdout.log.gz` | map19 | k6 요약(§3.1) |
| `k6-window.json` | run19 | `{t0_ms, t1_ms, exit, clock_offset_ms_given, pc_cpus}`(PC ms — 부하 창 · `pc_cpus` = PC 코어 수(nproc) — k6 CPU 포화 판정 §8) |
| `clock-offset.json` | run19 | 부하 앞 · 뒤 시계 차(lib.sh clock_offset) |
| `timeline-stats.jsonl` | run19 | `docker stats` 1초 — 이 프로젝트 app · db · redis만: `{t_ms(PC), Name, CPUPerc, MemUsage, …}` |
| `timeline-host.jsonl` | run19 | 호스트 감시(Q/A 37 — **읽기만**: `/proc/stat` 첫 줄 · CPU 수 · `docker stats --no-stream` 전체의 이름 · CPU — 상주 컨테이너에 명령을 보내지 않는다) 표본 주기 `stats_s`: `{t_ms(PC), stat, ncpu, ctrs:[{Name, CPUPerc}]}` |
| `timeline-client.jsonl` | run19 | k6 PC 5초: `{t, k6_pcpu, k6_rss_kb, load, mem_avail_kb, stat, ncpu, k6_ticks, k6_start, sse_ticks, sse_start}` — k6 값은 **run19가 띄운 측정 k6의 PID**(`.k6.pid` — 이름으로 고르지 않는다 · 하네스 리뷰 루프 2 L5) · k6가 없으면 null. PID 파일(`.k6.pid` · `.sse.pid`) = `PID 시작시각`(run19 `pidfile19` — 띄운 직후 `/proc/<pid>/stat` 22번째 칸 · temp + mv) · 표본기는 지금 시작 시각이 적은 값과 다르면(PID 재사용 — 재점검 PC 2-5) `kill -0` · ps를 그 PID에 쓰지 않고(ps 뒤 한 번 더 대조) 그 프로세스 칸(`k6_pcpu` · `k6_rss_kb` · `*_ticks` · `*_start`)을 null로 둔다(시작 시각을 못 적은 파일은 대조 없이). PC 감시(Q/A 44 — **읽기만**): `stat` = 이 PC `/proc/stat` 첫 cpu 줄(누적 jiffies) · `ncpu` = `^cpu[0-9]` 줄 수 · `k6_ticks` · `sse_ticks` = run19가 띄운 k6 · sse19(`.sse.pid`)의 누적 CPU(`/proc/<pid>/stat` utime + stime jiffies — 없거나 못 읽으면 null) · `k6_start` · `sse_start` = 그 프로세스의 시작 시각(같은 파일 22번째 칸 — 부팅 뒤 jiffies · 이름 괄호 뒤로 셈 · PID 재사용 판별 — 재점검 PC 5). 이 PC의 다른 프로세스에는 아무 명령도 보내지 않는다. smoke19-164i까지의 회차에는 `stat` 이하 칸이 없고 `k6_start` · `sse_start`는 재점검 PC 수정 뒤 회차부터 있다 |
| `consistency.json` | lib.sh | `/internal/consistency` — `v_*` 키가 위반 수. **필수 키 = `plan19.CONSISTENCY_KEYS`**(앱 `LoadtestDataService.consistency`의 `v_*` 10개 — `v_counter_mismatch`는 앱 기본 매수 방식 counter-upsert-precheck라 나온다) — 모두 있고 숫자여야 한다(하네스 리뷰 루프 3 codex 3) |
| `db-dump.json` | run19 | `{seats, available, held:[HELD 좌석 id], reserved, holds:[{seat, user, held_ms, expires_ms}], now_ms}` — `held`는 쓰기 기록 대조(최종 상태 — 명세 Q/A 33 ②) · `now_ms`(덤프 완료 · DB 시계)는 홀드 TTL 검사(§4 — 덤프 구간) |
| `app.log.gz` · `db.log.gz` · `redis.log.gz` · `logs-status.txt` | run19 | 컨테이너 로그(회차 시작부터) |
| `gc.log.gz` | run19 gclog19 | 관측(Q/A 42 · CS-1 — 판정 무관): 회차 끝(compose 내리기 전) 앱 컨테이너의 `/dev/shm/gc.log`(ADR-009 compose JAVA_TOOL_OPTIONS `-Xlog:gc*,safepoint` — 시각 = 서버 시계) — **이 프로젝트 앱 컨테이너에서 `docker exec … cat`으로 읽기만**(상주 컨테이너에 명령 없음) · 없으면 §4 `gc.missing`만(무효 아님) |
| `timeline-throttle.jsonl` | run19 throttle_line19 | 관측(Q/A 42 · CS-1 — 판정 무관): 표본 주기 `stats_s`마다 앱 · DB 컨테이너의 cgroup v2 `cpu.stat`(`usage_usec` · `nr_periods` · `nr_throttled` · `throttled_usec`) `{t_ms(PC), raw}` — 호스트의 cgroup 파일을 읽기만(경로 = systemd 드라이버 `/sys/fs/cgroup/system.slice/docker-<ID>.scope/cpu.stat` · cgroupfs 드라이버 `/sys/fs/cgroup/docker/<ID>/cpu.stat` — ID는 부하 시작 때 `docker inspect`로 한 번 · 컨테이너 안에서 명령을 돌리지 않음) · 못 찾으면 §4 `throttle.missing`만 |
| `pc-link.json` | pclink14 | PC 링크 끊김 `{readable, down, …}` |
| `samples/`(resource) | run19 | `index.jsonl` 줄 `{i, t_ms, ce, code, size, time_total, time_starttransfer}` · `s<i>.body`(curl 원본 — gzip을 풀지 않은 본문 · 머리 제외) · `s<i>.hdr`(표본 사이 `DECODE_GAP_S` 2초) |
| `decode.json`(resource) | decode19 | §6 |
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
- **컨테이너 자원 · JVM 옵션**(하네스 리뷰 K3 — `--cpus`를 줄 때 · M2): 앱 · DB · Redis 컨테이너의 NanoCpus · Memory(docker inspect `HostConfig`)가 plan19 `RES`(로컬 검증 `--local` = `RES_LOCAL` — plan.json `local`)와 같고,
  앱 `JAVA_TOOL_OPTIONS`(컨테이너 env)가 `plan19.expected_jvm()`(ADR-009 compose.yml 조립 = `APP_JVM_OPTS*` + `APP_JVM_TAIL`)와 글자 그대로 같아야 한다. 다르거나 못 읽으면 불일치.
  **본측정(`--smoke` 아님)은 `RES_ENV19`(자원 덮어쓰기)를 받지 않는다**(run19.sh exit 2 — 스모크 전용).
- **앱 CPU**(`--cpus` — 모든 단계 · resource = 계단 값 · sse · tfind = 최대 계단): 앱 컨테이너 NanoCpus = c × 10⁹(docker inspect — 앱 컨테이너가 정확히 하나) ·
  `system_cpu_count` = ⌈c⌉(JVM이 컨테이너 CPU 한도를 본다). 다르거나 못 읽으면 불일치(`cond-config-mismatch`).

## 3. k6(`map19.js`)

### 3.1 요약(`k6-summary.json` — 계단 i마다)

| 지표 | 뜻 |
|---|---|
| `iterations{scenario:view<i>}` · `dropped_iterations{scenario:view<i>}` | 보낸 반복 · 보내지 못한 반복(VU 부족 — 서버가 못 따라옴) |
| `view_n_<i>` · `view_ok_<i>` · `view_5xx_<i>` · `view_conn_<i>` · `view_tmo_<i>` · `view_oth_<i>` | 응답 수 · 200 · 5xx · 상태 0(연결 실패 · 시간 초과) · 그중 걸린 시간 ≥ `TMO_EVIDENCE_MS`(시간 초과 — 요청 시간 상한 `REQ_TIMEOUT_S`는 요청마다 명시) · 그 밖 |
| `view_ms_<i>`(p50 · p99) · `view_ttfb_<i>` · `view_judged_<i>` | 판정 표본 = 계단 시작 + `STEP_WARM_S` 뒤에 **보낸**(요청 직전 시각 — 하네스 리뷰 K13) 200 응답의 요청~마지막 바이트 · 첫 바이트 · 그 수 |
| `view_gzip_<i>` · `view_cl_<i>` | Content-Encoding gzip인 200 수 · Content-Length(있을 때 — 본문 바이트 · 머리 제외. Tomcat 압축 응답은 chunked라 없다 → 셀 본문 바이트는 §6 표본이 정본) |
| `data_received{scenario:view<i>}` | 받은 바이트(머리 포함 — 네트워크 확인용) |
| `iterations{scenario:pick}` · `dropped_iterations{scenario:pick}` · `pick_map_ms` | 고르는 사용자 반복 · 그 맵 조회 시간 |

### 3.2 행(`rows19.log.gz` — 한 줄 하나 · 시각 = 서버 ms)

| k | 필드 |
|---|---|
| `v` 표본(resource — 반복 번호 mod `SAMPLE_EVERY` = 0) | `st` 계단 · `it` · `ss` 시나리오 시작 · `t0` 보낸 · `t1` 받은 · `s` 상태 · `ce` · `cl` · `n` 좌석 수 · `sold` 팔린(available=false) 좌석 id 목록 · (`err`: parse) |
| `m` 고르는 맵 | `st` · `it` · `ss` · `u` 사용자 · `t0` · `t1` · `s` · `n` · `cand` 후보 수(빈자리 중 앞쪽 `PICK_TOP_K`) |
| `h` 선점 | `st` · `el`(PC ms — pick 시작부터) · `it` · `u` · `seat` · `tm`(본 맵 받은 시각) · `t0` · `t1` · `s` · `c`(거절 code) · `hid` · `ms`(응답 시간) · `rel`(해제 몫) |
| `r` 해제 | `st` · `it` · `u` · `seat` · `hid` · `t0` · `t1` · `s`(204) · `c` · `ms` |

- 고르는 사용자: 생각 시간 · 좌석 고르기 · 해제 여부 · 해제 지연 = 시드 `SEED|STAGE|REP|pick|it`(lib14.js mulberry32 · fnv1a — 같은 rep이면 앱 CPU가 달라도 같은 흐름). 사용자 = `USER_BASE[단계] + it`(1인 한도 2에 걸리지 않음).
- 헛선점 = `h`의 `s` 409 + `c` `SEAT_NOT_AVAILABLE` ÷ 응답 받은 선점(`s` 201 · 409 — §5).
- 예정 송신(하네스 리뷰 K12) = `ss` + `it` × 1000 ÷ 도착률(`v` = 그 계단 도착률 · `m` = W) — constant-arrival-rate의 반복 번호는 보내지 못한 반복에는 붙지 않는다(로컬 k6 v2.4.0 실측:
  보내지 못한 반복이 생기면 번호가 밀려 송신 지연이 커 보인다) → 보내지 못한 반복이 있는 시나리오는 송신 지연을 재지 않는다(§8).

## 4. 회차 결과 모양(`summary19.json`)

- 공통: `stage · cell · rep · cpus · slot · fixed · config · steps[] · false_hold · false_hold_by_step[] · hold_all{n, p50, p99} · pick{planned, rows, dropped} · resources{app|db|redis: n, cpu_mean(코어), mem_max_mib, mem_p50_mib}` ·
  `resources_by_step[]`(계단마다 warm 뒤) · `write_record{seats, ambiguous, ambiguous_frac, ambiguous_seats, k6_kept, db_held, only_k6, only_db, ok, ambiguous_over}`(§8) · `host{windows[{n, max_gap_ms, other_cpu_mean, host_busy_mean, host_minus_project_mean, unreadable, unreadable_samples, other_readable}], limit, project}`(Q/A 37 — §8 `host-busy` · `host-unreadable`) · `consistency{violations, unreadable, max_per_user}` · `app_metrics`(스냅숏 차 — 좌석 맵 요청 `source` · Redis 실패 `op` · GC · `_missing` = 조회 실패 지표) ·
  `pick{planned, rows, dropped, hold_rows_missing, hold_rows_missing_n, hold_rows_missing_proven}`(루프 4 P2 — §8 `hold-rows-missing`) · `host.windows[].unreadable · unreadable_samples`(루프 4 P7) ·
  `coverage.windows`(표본 덮개 창 — sse는 쓰기 창 + 열기 창 · 루프 4 P6) · 관측(Q/A 41 — 판정에 쓰지 않음): `jit{warmup_ms, seed_ms, load_ms, missing}`(JIT 컴파일 시간 증가 — 예열 · 시드 · 부하 구간) ·
  `warm_ratio{first_s, first_mean, rest_mean, n_first, n_rest, ratio}`(resource · tfind 첫 판정 구간 앱 CPU — 첫 30초 평균 ÷ 나머지 평균) · `reasons` · `status`.
- 공통(하네스 리뷰 루프 5): `warmup{planned, iterations, dropped, drop_frac, short_frac, limit, checked, missing, short, pick}`(codex 1 — 예열 요약 ↔ 계획 · `checked` = 최대 계단 회차(sse · tfind 포함) · §8 `warmup-short`) ·
  관측(Q/A 42 · CS-1 — 판정에 쓰지 않음 · 없으면 `missing`만): `gc{missing, log_cycles{minor, major, other}(로그 전체), cycles{…}(판정 구간과 겹친 주기), max_pause_ms(판정 구간 안 멈춤 최대), pauses_in_window,
  in_window[[시작 ms, 끝 ms, 종류, 원인, 걸린 ms]](서버 시각 — 판정 구간 = `coverage.windows` + `clock_offset_ms_given` · 500개까지 · `truncated`)}` ·
  `throttle{app|db{missing, path, n, nr_periods_delta, nr_throttled_delta, throttled_ms_delta, usage_cores_mean(부하 창 — 마지막 − 처음 표본), by_window[{t0, t1, 같은 칸}](판정 구간마다), increments[[t_ms, d_nr_throttled, d_throttled_ms]](스로틀이 늘어난 표본 간격 — 300개까지), truncated}, missing[역할]}` ·
  sse는 `sse_window_problems`(codex 3 — §8 `sse-window-missing`).
- 공통(하네스 리뷰 루프 1): `coverage{stats:[계단마다 {app|db|redis: {n, max_gap_ms}}], pc{n, max_gap_ms}}`(K4) · `send{lag_n, lag_ms_p50 · p99 · max, skipped[], over_steps[], k6_pcpu_max, pc_cpus}`(K12) ·
  `pc{windows:[판정 구간마다 {n(평균에 넣은 구간 수 — 창과 겹침), n_missing(창과 겹치는 믿을 수 없는 구간 수 — 경계 예외 포함), max_gap_ms(덮지 못한 최대 시간 · 창과 겹치는 한 구간이 `PC_SAMPLE_MAX_GAP_S`보다 길면 그 길이), other_cpu_mean(창 안 측정 밖 코어·초 ÷ 창 안 시간 — 경계 구간은 보수 계산 · §8 `pc-busy`), busy_mean, k6_mean, sse_mean(시간 가중 — 경계 구간은 창 안 비율만큼 · 참고 값)}], other_cpu_mean(창 최대), limit}`(PC 감시 Q/A 44 — §8 `pc-busy` · 코어 단위 · 창 = `coverage.windows`) ·
  `hold_ttl_check{first_hold_t0, k6_end_ms, dump_now_ms, ttl_ms}`(K6 · 루프 2 L1 — `k6_end_ms` = `k6-window.t1_ms` + `clock_offset_ms_given`) · sse는 `sse.hold` · `sse.open`(§7).
- `steps[i]` = `{step, rate, planned, iterations, dropped, n, ok, s5, conn, oth, judged, gzip, view_p50, view_p99, ttfb_p99, cl_p50, data_received, hold_n, hold_fail, hold_p50, hold_p99, hold_p99_inf,
  hold_p99_ok, hold_required, pick_n, pick_s5, pick_conn, pick_dropped, conn_tmo, err_rate, pass, why[]}`.
  `hold_*` = 그 계단 `h` 행 중 계단 시작 + warm 뒤에 보낸(`el`) 것 — 201 · 409는 `ms` · **실패(상태 0 · 5xx)는 무한대**(하네스 리뷰 K1 · 가장 가까운 순위 백분위). p99가 무한대면 `hold_p99` = null · `hold_p99_inf` = true.
  `hold_n` = 그 표본 수(실패 포함) · `hold_fail` = 실패 수 · `hold_p99_ok` = 성공 응답(201 · 409)만의 p99(연결 실패 원인 판정 — §8). `pick_*` = 그 계단 고르는 사용자 요청(`m` · `h` · `r` 행 + 보내지 못한 반복)과
  그중 5xx · 상태 0 · 보내지 못한 반복(k6 요약은 고르는 사용자의 보내지 못한 반복을 계단별로 나누지 않아 마지막 계단에 넣는다 — resource는 계단 하나라 정확).
- **판정(Q/A 9 — resource 회차 · tfind 계단 같은 기준)**: `view_p99 ≤ MAP_P99_LIMIT_MS` · `hold_p99 ≤ HOLD_P99_LIMIT_MS`(실패한 선점 = 무한대) · 오류율 ≤ `ERR_RATE_MAX` · 판정 표본 없음 = 어김(`no-sample`) ·
  고르는 사용자가 있는 회차에서 판정 구간 선점 표본 0 = 어김(`no-hold-sample`).
  **오류율**(하네스 리뷰 K1 — 정한 분모) = (조회 5xx + 조회 연결 실패 + 조회 보내지 못한 반복 + 고르는 사용자 요청의 5xx + 상태 0 + 고르는 사용자 보내지 못한 반복)
  ÷ (계획 조회 수 + 고르는 사용자 요청 수) — 고르는 사용자 요청 수 = 그 계단의 맵 · 선점 · 해제 행 + 보내지 못한 반복(반복 하나 = 요청 하나로 셈). 상한은 보는 사용자와 같은 1%(명세 Q/A 24).
  선점 p99는 **절대 상한**이다(자원 계단 회차에는 같은 회차 안 베이스라인 계단이 없다). **기준 어김(pass = false)은 무효가 아니라 결과다**(그 앱 CPU로 T를 못 버팀).
- **과부하 허용(`overload_tolerated`)**: resource · tfind에서 기준을 어긴 계단이 있으면(처음 어긴 계단부터) k6 gracefulStop이 끝나지 않은 반복을 끊고 표본 요청이 시간 초과되어
  `request-count-mismatch`(그 계단부터 · 고르는 사용자 전체) · `write-record-mismatch` · `sample-missing` · `decode-missing`이 날 수 있다 — 이것들은 무효 사유가 아니라 `overload_tolerated`에 적는다
  (하네스 리뷰 루프 5: `metrics-missing`(actuator 지표 조회가 과부하로 시간 초과 — Opus OQ2) · `warmup-short`(최대 계단 예열 누락 — 그 부하를 못 버티면 예열도 못 보낸다 · codex 1)도 같다)
  (어김 자체가 결과다 · 그 회차의 화면 나이 · 클라이언트 시간은 비교에 쓰지 않는다). 기준을 지킨 계단 · 회차에서는 그대로 무효다. `quiet-timeout-load`(부하 뒤 밀린 요청이 180초 안에 안 끝남)도 같다(K6).
  하네스 리뷰 루프 2: `hold-ttl-dump-exceeded`(첫 선점 ~ 덤프 ≥ TTL — 과부하 회차는 quiet가 길어 넘을 수 있다 · L1) · `stale-unexplained`(gracefulStop이 끊은 쓰기는 응답 기록이 없다 · L3)도 같다.
  **같은 대우를 받지 않는 것**: `hold-ttl-load-exceeded`(첫 선점 ~ k6 끝 ≥ TTL — 화면 나이 · 쓰기 기록의 전제가 깨짐) · `decode-shape-mismatch`(과부하와 무관)는 과부하 회차에서도 무효다.
- **resource**: `stale`(§5) · `stale_samples{rows, good, expected}` · `decode`(§6 요약) · `client_ms{p50_sum, p99_sum, note}` = 조회(전송) p50 · p99 + 해제+파싱 p50 · p99 — **각 분위수의 합(상한 근사)**이다:
  전송과 해제+파싱을 따로 재서 더한 값이라 합산 시간의 분위수가 아니다(하네스 리뷰 루프 3 codex 8 — 큰 값이 서로 다른 요청에 있으면 합의 p99가 이 값보다 클 수도 있어 보장된 상한도 아니다). 전송 p99(`view_p99`)와 해제+파싱 p99(`decode_p99`)를 따로 보고한다 ·
  `resource` = 계단마다 같은 지표 한 줄 `{cpus, rate, pass, why[], view_p50, view_p99, hold_p99, err_rate, client_p50_sum, client_p99_sum(상한 근사 — 각 분위수의 합), decode_p50, decode_p99, wire_bytes(본문 — §6 표본),
  false_hold, stale_late_p50, stale_late_p99, stale_late_frac(설명 안 되는 화면 값이 있는 회차는 null · `stale_excluded` = `unexplained` — L3), app_cpu, app_mem_max_mib, db_cpu, redis_cpu(판정 구간 docker stats), redis_failures(앱 지표 seat.seatmap.redis.failures 증가 — op 합 · 카운터 없음(전 · 뒤 404) = 0 · 조회 실패 = null — 루프 4 P4),
  network_bound(identity 셀 · 그 회차 부하 > IDENTITY_NET_RATE — 회차 단위 표지 · 캠페인 판정은 §9의 계획 단계 net_bound를 쓴다)}`.
- **tfind**(dry-run 도구 — T는 이것으로 찾은 500/s를 Q/A 30에서 고정 → Q/A 34로 400(120초 스모크에서 500/s를 못 버팀) → Q/A 42로 300): `tfind = {first_fail, limit, cpus}` — 한계 = 처음 어긴 계단 바로 아래 계단의 도착률(첫 계단부터 어기면 0 · 다 지키면 마지막 계단) = T 후보. `summarize19.py --tfind <회차 폴더>`가 출력한다(status ok · 한계 > 0이 아니면 exit 1).
- **sse**: `sse = {conns, ready(열기 끝에 준비된 연결), open{conns, ready, server_side, client_side, waiting, timeout}(§7), no_receivers, snap_ms_p50 · p99(연결 → 첫 맵), snap_bytes_p50,
  container_mem{before_mib, after_mib, per_conn_kib, win_s, n_before, n_after}, heap{…}, propagation, hold}` · `resources_write`(저속 쓰기 창).
  연결당 메모리 = (모든 연결이 첫 맵을 받은 뒤 `SSE_MEM_WIN_S`(10초)의 앱 컨테이너 메모리 중앙값 − 열기 전 10초 중앙값) ÷ 준비된 연결 수(20만 외삽은 결과 문서에서 추정으로만 · 준비 0이면 null).
  창 = docker stats 실제 간격(스모크 최대 4.3초)의 2배 이상 · **창 안 앱 메모리 표본 0 = `stats-sparse`**(하네스 리뷰 루프 2 L10). run19는 표본기 시작 뒤 창만큼 지나 연결을 열고, 첫 맵 뒤 창만큼 기다려 스냅숏 · 쓰기를 시작한다.

## 5. 화면 나이 · 헛선점(`stale19.py` — M5)

- 바뀐 시각 = k6 쓰기 응답 받은 시각(`h` 201 → 팔림 · `r` 204 → 빔 — 커밋보다 늦다: 늦음을 작게 잰다). 회차 시작 = 모든 좌석 빔(시드 대조).
- 표본 `v`(받은 시각 `t1`)마다 `t1`까지 바뀐 적 있는 좌석(touched)에서: 보인 값 ≠ 실제 값이면 — 다음 쓰기(응답이 `t1` 뒤)를 **표본 받기 전에 보냈고**(쓰기 `t0` < 표본 `t1`) 그 값이 보인 값이면 **앞섬**
  (그 쓰기의 응답 시간 [t0, t1] 안에 커밋이 있어 표본이 먼저 볼 수 있다 · 늦음 아님 — 하네스 리뷰 K9: 표본 뒤에 보낸 쓰기는 앞섬 근거가 아니다 · `STALE_AHEAD_TOL_MS`는 없앴다) ·
  아니면 **늦음 = t1 − 마지막 바뀐 시각**. 한 번도 안 바뀐 좌석을 팔림으로 보이면 **설명 안 됨**.
- **설명 안 됨 > 0 = 하네스 무효 `stale-unexplained`**(하네스 리뷰 루프 2 L3 — 맵 값이나 쓰기 기록 중 하나가 틀렸다 · 종료 시 정합성 0만으로는 맵 값 오류를 잡지 못한다 · M3 · M5):
  재측정 · 반복되면 stuck으로 사람이 본다. 과부하 회차(§4)는 결과로 두되 그 회차의 화면 나이는 비교에서 뺀다(resource 줄 `stale_*` = null).
- **겹친 쓰기**(하네스 리뷰 루프 5 Opus 2): 같은 좌석의 쓰기 송신 · 응답 구간 [t0, t1]이 겹치면 그 사이 커밋 순서를 응답 순서로 알 수 없다 — 겹친 쓰기 묶음의 가장 이른 `t0`부터 **다음 겹치지 않는 쓰기의 응답(`t1`)**까지
  받은 표본의 (표본, 좌석) 쌍은 늦음 판정(touched · late · ahead · unexplained)에서 빼고 `overlap_excluded_pairs` · `overlap_seats`로 적는다(좌석 전체가 모호(아래)가 아니어도 중간 겹침이 늦음을 지어낸다 — 메인 재현 hv5repro: 선점 · 해제 ∥ 다른 선점 · 해제 → late 1 → 0).
- `late_frac` = 늦은 (표본, 좌석) ÷ touched (표본, 좌석) · `late_ms_p50 · p99`(늦은 쌍) · `resp_late_ms_p50 · p99`(표본마다 가장 늦은 좌석 — 없으면 0) · `ahead_pairs` · `unexplained`.
- **커밋 순서가 모호한 좌석**(같은 좌석의 쓰기 구간이 겹쳐 마지막 커밋이 갈림 — §8 쓰기 기록 대조의 '모호'와 같은 규칙 `stale19.last_writes`)은 응답 순서가 실제 좌석 상태 순서가 아닐 수 있어
  늦음 판정(touched · late · ahead · unexplained)에서 빼고 수를 `ambiguous_seats`로 적는다(하네스 리뷰 루프 4 P3).
- **헛선점**(`false_hold` — `{attempts, responded, failed, ok, not_available, other, ratio}`) = `SEAT_NOT_AVAILABLE` ÷ **응답 받은 선점**(`s` 201 · 409 — 하네스 리뷰 루프 2 L8: 상태 0 · 5xx는
  '빈자리로 본 좌석이 이미 팔렸나'에 답하지 않아 분모에서 뺀다 · `failed`로 따로 센다) · **회차 전체 `h` 행**(예열 구간 · 판정 구간 밖 포함 — 모든 셀 같은 방식이라 공정성은 같다 · 판정 구간만이 아니다).
  선점 시도(`attempts` — h 행 전부) 0 = `no-holds`. 캠페인 비교(§9)는 최대 계단의 **유효 회차 모두**(판정 실패 회차 포함 — 감사 3: 실패 회차에도 응답 받은 선점은 비교 자료)의 중앙값.
- 서버 지표 `seat.seatmap.age`는 형태 사이 비교에 쓰지 않는다(M8). DB 기록(`db-dump.json holds[].held_ms`)은 바뀐 시각에 쓰지 않는다 — 최종 상태 대조에만(명세 Q/A 33 ② · 응답 시각이 커밋보다 늦어 화면 나이가 그만큼 작게 나올 수 있음).

## 6. 해제 · 파싱(`decode19.py` — Q/A 16 · 21)

- resource 회차 부하 중(warm + 5초 뒤 2초 간격) curl로 실제 응답 `DECODE_SAMPLES`개를 원본으로 저장 → 부하가 끝나고 스택을 내린 뒤 PC에서 표본마다 `DECODE_REPEAT`번: 해제(gzip이면 `gzip.decompress`) · 파싱(`json.loads`).
- `decode.json` = `{repeat, errors, shape_errors, samples, measurements, gunzip_ms_p50 · p99, parse_ms_p50 · p99, decode_ms_p50 · p99(같은 반복의 해제+파싱), wire_bytes_p50(전송 본문), json_bytes_p50,
  per_sample[{…, seats, shape}]}`. 파싱 시간은 Python json 값 — 셀 사이 비교용.
- **표본마다 좌석 수 · 형태를 시드 · 계약과 대조**(하네스 리뷰 루프 2 L6 · 루프 3 codex 7): 배열 · 원소 = 1단계 계약 `test-contract.md` §2의 필드 정확히 다섯(`plan19.SEAT_MAP_FIELDS` — `seatId` 정수 · `section` 문자열 · `rowNo` · `seatNo` 정수 · `available` 참거짓) · `seatId` 오름차순(중복 없음) · 길이 = `plan.json seed.seats`(1만).
  어긋나면 `shape_errors`에 적고 회차는 `decode-shape-mismatch`(하네스 — 다른 크기의 본문 바이트 · 해제 · 파싱 시간이 1만 석 결과로 집계되지 않게 · `shape_errors`가 없는 decode.json도 같음).

## 7. SSE(`sse19.py` — Q/A 7 · 11 · 20)

- 연결을 초당 `SSE_OPEN_RATE`개로 연다(HTTP/1.1 · chunked 풀기 · 표준 라이브러리 asyncio). 모든 연결이 첫 `snapshot`을 받거나(또는 닫히거나) `SSE_OPEN_TIMEOUT_S`가 지나면 `sse-opened.json` `{t_ms, t_all_sent, conns, ready, failed, timeout}`
  → run19가 `SSE_MEM_WIN_S`(10초) 뒤 스냅숏(`snap-opened.json`) → 저속 쓰기(map19 pick만 — `SSE_WRITE_RATE`/s × `SSE_WRITE_S`초) → `SSE_SETTLE_S` 뒤 멈춤 파일 → 연결을 닫고 기록.
- **열기 단계**(`sse.open` — 하네스 리뷰 루프 2 L2): `sse-opened.json t_ms`에 준비되지 않은 연결(첫 맵이 없거나 그 전에 닫힘)을 아래 '닫힌 사유'로 나눈다 —
  서버 쪽(`http <상태>` · `eof` · `end` · `IncompleteReadError`) = **결과**(`ready` · `server_side`로 보고 · 무효 아님) · 클라이언트 · 환경 쪽 = 무효(`sse-conn-error` · `sse-client-error`) ·
  첫 맵도 종료도 없음(시한 초과 · `timeout` 참) = 하네스 무효 `sse-open-timeout`. 기록한 연결 수 ≠ 계획 = `sse-missing`.
- `sse-conns.jsonl` 줄 `{c, t_open, t_hdr, status, t_snap, snap_bytes, n_change, n_ping, err, t_close}` · `sse-frames.jsonl.gz` 줄 `{c, t, s:[[좌석, 빔 여부]…]}` ·
  `sse-window.json` `{t_start_ms, t_opened_ms, t_write0_ms, t_write1_ms, t_stop_ms}`(PC ms).
- 전파 지연(`propagation`): 연결 c가 쓰기 w(`h` 201 · `r` 204)를 받아야 하는 조건 = 첫 맵을 w 송신 전에 받았고 w 응답 전에 닫히지 않음. c의 그 좌석 change 중 w 송신 뒤 ·
  같은 좌석에 같은 값을 쓰는 다음 쓰기 송신 전에 처음 w의 값을 실은 것 → 지연 = 도착 − w 응답 받은 시각(음수 가능). 그 창에 다른 값 change만 있으면 **합쳐짐** · 아무것도 없으면 **놓침**.
  `{expected, delivered, coalesced, missed, miss_frac, lat_ms_p50, lat_ms_p99, lat_ms_max}`. **놓친 비율은 결과다**(하네스 리뷰 K15 — 푸시가 실제로 놓친 것 · 무효 사유 아님).
  받아야 할 변경이 0이면(`miss_frac` null — 하네스 리뷰 루프 2 · 감사 4로 나눔): **쓰기 자체가 없었음**(선점 201 · 해제 204 행 0) = 하네스 무효 `sse-no-writes` ·
  **모든 연결이 서버 쪽에서 거절 · 종료돼 받을 연결이 없었음** = 결과(`sse.no_receivers` 참) · 그 밖(연결은 있는데 받을 변경 0) = 하네스 무효 `sse-no-receivers`.
- **연결 유지(`sse.hold` — 하네스 리뷰 K8)**: `{ready, alive_write0, alive_write1(쓰기 창 시작 · 끝에 살아 있던 준비된 연결), closed_server, closed_client, closed_server_in_write, closed_client_in_write}`
  (시각 = `sse-window` PC ms + `k6-window.clock_offset_ms_given`). 닫힌 사유(`sse-conns.jsonl err`)의 구분:
  · **서버 쪽 종료 = 결과**(유지 연결 수 · 종료 수로 보고 · 무효 아님): `eof`(읽기 EOF) · `end`(chunked 끝 조각) · `IncompleteReadError`(조각 도중 EOF) · `http <상태>`(200 아닌 응답).
  · 연결 태스크의 파싱 · 형식 예외(change 원소 키 누락 `KeyError` 등)는 모두 `err`에 남고(`<예외 이름>: …`), `gather`가 돌려준 태스크 예외도 `task <예외 이름>: …`로 남긴다(하네스 리뷰 루프 3 codex 5 — 조용히 버리지 않는다).
  · **클라이언트 · 환경 쪽 = 무효**: OSError 계열(연결 실패 · 리셋 · 시간 초과 · 이름 풀이 `gaierror` — PC · 링크와 가를 수 없음) → `sse-conn-error`(환경) · 그 밖 예외(파싱 등) → `sse-client-error`(하네스).
  · `err` 없음 = 멈춤 파일로 닫음(정상).

## 8. 무효 사유와 분류(M4)

status = `ok` · `invalid:<사유,…>` · `defect:consistency`. 분류(`summarize19.kind_of` = `campaign19.sh kind_of`): 아래 환경 사유(`host-busy` · `host-unreadable` · `pc-busy` 포함)가 하나라도 있으면 env · 그 밖 무효 = harness · defect는 재측정하지 않고 멈춘다(campaign exit 9).

| 사유 | 분류 | 조건 |
|---|---|---|
| `k6-conn-error` | 환경 | sse: 연결 실패(상태 0) 하나라도 · resource · tfind: (처음 어긴 계단까지 중) 연결 실패(조회 + 고르는 사용자)가 있는 계단에 **서버 쪽 근거가 없음** — 서버 쪽 근거 = 성공 응답이 느림(조회 p99 > 상한 · 성공한 선점 p99 `hold_p99_ok` > 상한) · **시간 초과 상태 0이 있음**(`conn_tmo` > 0 — 걸린 시간 ≥ `TIMEOUT_EVIDENCE_FRAC`(0.9) × `K6_REQ_TIMEOUT_S`(60초) = 54초: 조회는 k6 `view_tmo_<i>` · 고르는 사용자는 행의 t1 − t0 · 서버가 답하지 않음 — 메인 판정 · 바로 끝난 상태 0(연결 거부 · 리셋)만 환경 후보) · 판정 표본 0(`no-sample`)이면 그 판정 구간 앱 CPU 평균 ≥ `SERVER_SAT_FRAC`(0.9) × c(하네스 리뷰 K10). 근거가 있으면 결과(오류율로 센다) |
| `k6-send-lag` | 환경 | 서버가 버틴 계단(조회 p99 · 성공한 선점 p99 ≤ 상한 — sse는 계단 없이)에서 송신 지연(§3.2 — 실제 송신 − 예정 송신) p99 > `SEND_LAG_P99_MAX_MS`(1000ms) · 보내지 못한 반복이 있는 시나리오는 재지 않음(K12 — 서버 지연과의 상관만으로 PC 원인이라 하지 않는다) |
| `k6-cpu-saturated` | 환경 | 부하 창 k6 CPU(PC 표본 `k6_pcpu` — ps 수명 평균 · run19가 띄운 k6의 PID) 최대 ≥ `K6_CPU_SAT_FRAC`(0.9) × `pc_cpus` × 100%(K12) |
| `sse-conn-error` | 환경 | SSE 연결이 OSError 계열로 닫힘(§7 — K8) |
| `host-busy` | 환경 | 판정 구간(계단마다 · sse는 부하 창) **측정 밖 컨테이너**(`timeline-host.jsonl` docker stats 중 이름이 `<프로젝트>-`로 시작하지 않는 것) CPU 합의 평균 > `HOST_OTHER_CPU_MAX`(1코어 — Q/A 37). 평균인 까닭: 측정을 흔드는 것은 구간 동안 빼앗긴 CPU 총량이고 단일 표본 튐(p90)은 표본 30개 안팎에서 흔들린다. 호스트 전체(`/proc/stat` 차분) · 호스트 − 이 프로젝트(표본기 · dockerd · OS 포함)는 기록만 |
| `host-unreadable` | 환경 | 판정 구간 동안 측정 밖 컨테이너 CPU를 **하나도 못 읽음**(`other_readable` 0 · `unreadable` > 0 — 상한 판정 불가 · 0으로 두고 통과시키지 않는다 · 재측정 — 하네스 리뷰 루프 5 codex 2 · OQ4). 일부만 못 읽으면 그 컨테이너만 빼고 수를 기록(아래) · 측정 밖 컨테이너가 없으면(로컬) 판정 그대로 |
| `host-stats-missing` · `host-sample-sparse` | 하네스 | `timeline-host.jsonl` 없음 · 판정 구간 호스트 표본(stat · 컨테이너 목록을 읽었고 이 프로젝트 앱 컨테이너가 든 줄)이 없거나 최대 간격 > `STATS_MAX_GAP_S`(`stats-sparse`와 같은 규칙). CPU 값을 못 읽은('--') **측정 밖** 컨테이너는 그 컨테이너만 빼고 표본을 쓴다(`unreadable` 수 기록) · **이 프로젝트** 컨테이너를 못 읽은 표본만 버린다(루프 4 P7). 측정 밖 컨테이너가 있는데 **하나도 못 읽은 표본**은 측정 밖 CPU 결측 — 0으로 평균에 넣지 않고(`other_cpu_mean` = 읽은 표본만) 결측 표본을 뺀 표본으로 간격 규칙을 다시 적용(`n_other` · `max_gap_other_ms` · `other_missing_samples` — 하네스 리뷰 루프 6 Opus 1) · 측정 밖 컨테이너가 아예 없는 표본(로컬)은 0 |
| `pc-busy` | 환경 | PC 감시(Q/A 44 — Q/A 37의 PC 쪽 짝): 판정 구간(`host-busy`와 같은 창 — 계단마다 · sse는 쓰기 창 + 열기 창) PC 표본(`timeline-client.jsonl` 5초) 사이 **측정 밖 PC CPU** = PC 전체 바쁨(`stat` 차분 — (1 − Δidle(idle + iowait) ÷ Δtotal) × `ncpu`) − k6 − sse19(누적 CPU 차분 ÷ 코어당 jiffies)의 **창 평균**(창 안 측정 밖 코어·초 합 ÷ 창 안 시간 합 — 시간 = 코어당 jiffies × 창 안 비율 · 재점검 PC 4) > `PC_OTHER_CPU_MAX`(4코어). 평균에 넣는 구간 = 이웃한 두 표본 사이 중 **판정 창과 겹치는 구간** — 창 경계에 걸친 구간은 **보수 계산**(재점검 PC 3): 그 구간의 측정 밖 코어·초 전부가 창 안에 있었다고 보고 물리 상한으로 자른다 — 창 안 몫 = min(구간 측정 밖 코어·초, 창 안 초 × `ncpu`) · 분모는 창 안 시간(구간 안 어디에 몰렸는지 모르므로 의심되면 `pc-busy` — 재측정 쪽. 균등 가정이면 창 안쪽에 몰린 부하를 과소 계산해 통과시킨다). 그 대가로 고르게 바쁜 PC도 경계 구간 몫이 짧은 창 안 시간에 몰려 평균이 오른다(예: 15초 창 · 고르게 1.9코어 → 2.38코어 = `pc-busy`). **믿을 수 없는 구간**: Δtotal ≤ 0 · 앞뒤 `ncpu` 다름 · 앞뒤 `k6_start`/`sse_start` 다름(PID 재사용) · **둘 다 없고 그 프로세스가 살아 있을 수 있음**(같은 프로세스인지 모름 — 재점검 PC 2-5) · 누적 CPU 되감김 · 측정 밖 몫 < −0.25코어(`summarize19.PC_NEG_TOL` — 그 이상의 작은 음수는 카운터를 차례로 읽는 어긋남으로 보고 0) · 누적 CPU가 앞 또는 뒤에 없는데 그 프로세스가 그 구간에 살아 있을 수 있음(수명 = k6 `k6-window.json` [t0_ms, t1_ms] · sse19 `sse-window.json` [t_start_ms, t_stop_ms](run19가 띄우기 직전 · wait 뒤 — PID 파일은 그 사이에만 있다) · sse-window가 없거나 틀리면 수명 모름 = 언제든 · 표본 시각 1초 해상도를 감안). 앞이 없고 뒤만 있는 구간은 앞 표본 때 아직 안 떴음이 분명할 때만 뒤 값 전체 · 둘 다 없는 구간은 구간 내내 안 떴거나 끝난 뒤가 분명할 때만 0(resource · tfind의 sse19 = 없음 → 0). **믿을 수 없는 구간이 창과 하나라도 겹치면 `pc-sample-sparse`**(아래 `pc-stat-missing` 행 — 결측을 평균에서 빼고 통과시키지 않는다 · 재점검 PC 2). `k6_pcpu`(ps 수명 평균)는 쓰지 않는다. **계단 통과 여부와 무관 — 과부하 허용(`overload_tolerated`) 대상이 아니다**(PC가 부하를 제때 못 만들면 계단 어김도 PC 탓일 수 있다 — smoke19-164i bytes-gzip 4셀). 측정 밖 몫에는 표본기 · ssh · OS · 상시 데스크톱 프로세스도 든다(조용한 PC 실측 2.40~2.76코어 — smoke19-164k · Q/A 45). **5초 표본의 알려진 한계**(재점검 PC 3 — 고치지 않고 닫음): ① 창 경계 구간에서 측정 프로세스(k6 · sse19) 누적 CPU를 모르면(경계 예외 — `pc-stat-missing` 행 ①) 그 구간의 창 안 시간은 덮이지 않은 시간으로만 센다 — 그 몇 초에 몰린 짧은 측정 밖 부하는 보지 못한다 ② PID 재사용 경쟁 — 표본기가 PID 파일의 시작 시각을 대조한 뒤 `kill -0` · `ps`(`client_line14`)를 부르기 전에 그 PID가 다른 프로세스로 재사용되면 막지 못한다(시작 시각 기록에 실패한 PID 파일도 대조 없이 부른다). **캠페인 중 PC를 비우는 것이 기본이고 이 감시는 안전장치다** — 판정이 통과해도 PC가 조용했다는 증명은 아니다 |
| `pc-stat-missing` | 하네스 | `timeline-client.jsonl` 전체에 읽히는 `stat`(`cpu …`) · `ncpu` 칸이 없음(smoke19-164i까지의 형식 포함) — PC 감시 판정 불가. 판정 구간마다 `pc-sample-sparse`(아래 · 같은 사유 — 재점검 PC 2: 결측을 0으로 메우지도 평균에서 빼고 통과시키지도 않는다): ① 창과 겹치는 **믿을 수 없는 구간이 하나라도 있음**(위 `pc-busy` 행) — 예외 하나: 창 경계에 걸친 구간이 측정 프로세스 누적 CPU만 모르고 모르는 프로세스마다 수명 경계(띄움 · 거둠)가 그 구간 안이면 그 구간의 창 안 시간은 덮이지 않은 시간(실행기가 k6를 창 시작에 띄우고 창 끝 뒤에 거둔다 — sse 쓰기 창은 k6 수명 그 자체라 꼬리 구간은 늘 뒤 값이 없다) ② 평균에 넣은 구간이 없음 ③ 덮지 못한 시간(창 머리 · 꼬리 · 구간 사이)의 최대 또는 창과 겹치는 한 구간의 길이(그 안 부하를 고르게 펴 버린다) > `PC_SAMPLE_MAX_GAP_S` |
| `plan-mismatch` | 하네스 | 회차 `plan.json` ≠ `plan19.render`(단계 · 셀 · rep · 앱 CPU — `smoke` · `over` · `local` 칸이 참이면 다름) 또는 `meta.json`의 단계 · 셀 · rep · 앱 CPU · 자리가 다르거나 `smoke` · `local` 참 · 파일 없음(하네스 리뷰 루프 3 codex 1). status 파일이 아니라 **캠페인이 계단 상태(`stair_state`) · sse 재개(`campaign19.sh sst_of` · `summarize19.py --plan-check`)에서 판정** — 재측정(앞 시도로 옮겨 남김) · 표(`per_c.plan_mismatch_reps`) · sse 표에서 뺀다. 캠페인은 `smoke19-` id를 받지 않는다(exit 2) |
| `pc-cpus-missing` · `send-lag-missing` | 하네스 | `k6-window.json`에 `pc_cpus` 없음 · 송신 지연을 잴 행(`v` · `m`)이 있는데 하나도 못 잼(`ss` 없음) |
| `stats-sparse` · `pc-sample-sparse` | 하네스 | 판정 구간(계단마다 · sse는 부하 창 + 열기 창 [`t_start_ms` − `SSE_MEM_WIN_S`, `t_opened_ms` + `SSE_MEM_WIN_S`] 따로 — 루프 4 P6 · `host-sample-sparse` · `host-busy`도 같은 창)의 app · db · redis docker stats 표본이 없거나 최대 간격(앞뒤 끝 포함) > `STATS_MAX_GAP_S`(10초) · 부하 창 PC 표본이 없거나 최대 간격 > `PC_SAMPLE_MAX_GAP_S`(15초)(K4 · PC 감시가 판정 구간마다 덮지 못한 시간에 같은 상한을 쓰는 규칙은 위 `pc-stat-missing` 행). **표본 = 파싱 가능한 값을 가진 행**(하네스 리뷰 루프 2 L4 — docker stats는 CPU · 메모리 둘 다 · PC는 `k6_pcpu` · `mem_avail_kb` 둘 다 — '--' · null 행은 세지 않는다) · sse 연결당 메모리 창(§4)에 앱 메모리 표본 0(L10) |
| `hold-ttl-load-exceeded` · `hold-ttl-dump-exceeded` · `hold-ttl-unknown` | 하네스 | 홀드 TTL(300초 — 가정 2 · K6 · 루프 2 L1)을 두 구간으로: 첫 선점 성공(보낸 시각) ~ **k6 끝**(`k6_end_ms`) ≥ TTL = `-load-`(화면 나이 · 쓰기 기록의 전제 — 과부하여도 무효) · ~ **DB 덤프 완료**(`now_ms`) ≥ TTL = `-dump-`(과부하 회차는 `overload_tolerated` · 통과 회차는 무효) · `now_ms` · k6 창 없음 = `-unknown`. 예산: `plan19.py --budget`이 구간별 최악(부하 + gracefulStop · + `QUIET_MAX_S` + `COLLECT_S`)과 통과 회차의 quiet 허용 시간을 출력 — 허용 ≤ 0이면 문제 |
| `quiet-timeout` · `quiet-timeout-load` | 하네스 | `quiet.log` 상한(180초) 도달(K6) — `-load`(부하 뒤)는 기준을 어긴 회차에서 `overload_tolerated` |
| `pc-mem-low` | 환경 | PC MemAvailable < `PC_MEM_RUN_MIN_KB`(부하 중 5초 표본 — **`k6-window` [t0_ms, t1_ms] 안 표본만** · 하네스 리뷰 루프 3 codex 6) |
| `pc-link-down` | 환경 | PC 링크 끊김 ≥ 1 |
| `pc-link-missing` | 하네스 | 링크 기록을 못 읽음 |
| `cond-config-mismatch` | 하네스 | §2.1(앱 CPU 포함) |
| `cond-image-mismatch` · `aux-image-mismatch` | 하네스 | 이미지 ID ≠ images.json |
| `seed-mismatch` · `seed-check-failed` | 하네스 | 시드 대조 불일치 · 실패 |
| `request-count-mismatch` | 하네스 | 계단마다 보낸 + 보내지 못한 반복 ≠ 계획(±1) · 응답 수 ≠ 보낸 반복 · 고르는 사용자 맵 행 + 보내지 못한 반복 ≠ 계획(±1) |
| `accept-encoding-mismatch` | 하네스 | gzip 셀의 200 중 gzip 아닌 것 · identity 셀의 gzip 응답 |
| `sample-missing` | 하네스 | resource 표본(좌석 수 = 1만 · 파싱 성공) < 기대(보낸 반복 ÷ `SAMPLE_EVERY`) × (1 − `SAMPLE_MISSING_MAX`) |
| `stale-unexplained` | 하네스 | 화면 나이 표본에 쓰기 기록으로 설명할 수 없는 값(한 번도 바뀌지 않은 좌석이 팔림)이 하나라도 — §5(과부하 회차는 `overload_tolerated` · 화면 나이 비교 제외) |
| `decode-shape-mismatch` | 하네스 | resource 해제 · 파싱 표본의 좌석 수 · 형태가 시드 · 계약 §2(필드 다섯 · 형식 · 오름차순)와 다름(§6 — 과부하와 무관) |
| `decode-missing` · `decode-failed` | 하네스 | resource 해제 · 파싱 표본 < `DECODE_SAMPLES` · 실패 |
| `write-record-mismatch` | 하네스 | DB HELD 좌석 ≠ k6 쓰기 기록상 마지막이 선점인 좌석(가정 2) — **커밋 순서가 모호한 좌석은 빼고**(하네스 리뷰 루프 3 codex 4): 쓰기 A가 마지막일 수 있다 = 같은 좌석의 다른 쓰기 중 A 응답 뒤에 보낸 것이 없음 · 그런 쓰기의 결과(선점 · 해제)가 갈리면 모호 |
| `hold-rows-missing` | 하네스 | 고르는 사용자 반복 ID(`it`)로 대조 — 맵 응답 200 · 선점 후보(`cand`) > 0인 `m` 행의 반복에 `h` 행이 없음(헛선점 분모가 조용히 줄어든다 · 루프 4 P2). 과부하 회차는 gracefulStop이 끊은 반복일 수 있어 `overload_tolerated` · **해제 행(`r`)이 있는데 `h`가 없으면(끝난 반복) 과부하여도 무효** |
| `metrics-missing` | 하네스 | 판정 · 보고에 쓰는 앱 지표(`seat.seatmap.requests` · `redis.failures` · `signal.failures` — 태그 포함)의 스냅숏 조회 실패(`_failed`) · 부하 전에 있던 지표가 부하 뒤 없음 — 0으로 두지 않는다(루프 4 P4 · `app_metrics._missing`). 과부하 회차(처음 어긴 계단부터)는 `overload_tolerated`(루프 5 Opus OQ2) · 통과 회차는 무효. gc · memory · compilation 등 관측 지표의 조회 실패는 `app_metrics._observe_missing`에 표시만(무효 아님) · 부하 전에 없던 태그는 0에서의 증가(결측 아님) |
| `write-record-ambiguous` | 하네스 | 모호 좌석 ÷ 쓴 좌석 > `WRITE_AMBIGUOUS_MAX`(5% — 대조가 좌석 대부분을 확인하지 못함 · 과부하 회차는 `overload_tolerated`) |
| `no-holds` | 하네스 | resource · tfind에서 선점 시도 0 |
| `warmup-short` · `warmup-summary-missing` | 하네스 | 예열 k6 요약(`warmup/k6-summary.json`)의 조회 반복이 계획(예열 도착률 × 길이)보다 모자란 비율 `short_frac` = max(보내지 못한 반복, 계획 − 실행 반복) ÷ 계획(음수 0) > `WARMUP_DROP_MAX`(0.15)(하네스 리뷰 루프 6 재점검 — k6 `iterations`는 끝난 반복만 세고 `gracefulStop`에 중단된 반복은 실행에도 누락에도 없어, 누락만 보면 실행 0 · 누락 0이 통과했다 · 정상 회차는 실행 = 계획 또는 계획 + 1(0초에 1회) · 누락 0~51 → smoke19-164h c10 0 · 0.6%) — **최대 계단 회차만**(sse · tfind 포함 · 통과 회차 = 무효 · 기준을 어긴 과부하 회차 = `overload_tolerated`) · 그 아래 계단은 `warmup`에 기록만(작은 앱 CPU는 JIT 컴파일이 예열 CPU를 먹어 누락이 정상 — 1코어 90~98% · 2코어 90%에도 본부하 통과(smoke19-164c)) · 근거(Q/A 41 · 42 전 T 400 예열): .164 10코어 · 400/s 예열 누락 1.5 · 8.4 · 3.9% · sse 0 · 0.15% · identity 150/s 0.1%(최대 8.4%의 약 1.8배) · 요약이 없거나 조회 반복 수가 없음 = `warmup-summary-missing`(하네스 리뷰 루프 5 codex 1) · **고르는 사용자(pick — 예열 쓰기 5/s × 30초)도 같은 대조 · 같은 상한**(`warmup.pick` — 모자란 비율 `short_frac`(같은 식) > 0.15 또는 pick 반복 · 누락 지표가 둘 다 없음 = short · 하네스 리뷰 루프 6 codex 1) |
| `sse-window-missing` | 하네스 | sse: `sse-window.json`이 없거나 필수 시각(`t_start_ms` ≤ `t_opened_ms` ≤ `t_write0_ms` ≤ `t_write1_ms` — PC ms 숫자)이 없거나 순서가 틀림(`sse_window_problems` — 연결당 메모리 · 쓰기 창 CPU · 연결 유지 시각이 빠지거나 틀린다 · 하네스 리뷰 루프 5 codex 3). 그때 표본 덮개 · 호스트 감시 창은 쓰기 창만 |
| `sse-missing` · `sse-open-missing` · `sse-open-timeout` · `sse-no-writes` · `sse-no-receivers` · `sse-client-error` · `sse19-exit-<n>` | 하네스 | SSE 기록 없음(연결 수 ≠ 계획 포함) · 첫 맵 시한 초과(첫 맵도 종료도 없는 연결 — 서버 쪽 거절 · 종료는 결과 · 루프 2 L2) · 쓰기 자체가 없음 · 연결은 있는데 받을 변경 0(모두 서버 쪽 종료면 결과 — §7) · 클라이언트 쪽 예외(§7) · 클라이언트 비정상 종료(놓친 비율 · 서버 쪽 종료는 결과 — K8 · K15) |
| `artifact-corrupt:<파일>` | 하네스 | 요약기가 읽는 측정 산출물이 있는데 못 읽음 — 잘린 · 깨진 gzip(`rows19.log.gz` · `sse-frames.jsonl.gz`) · UTF-8 아님 · 깨진 JSON 줄(`sse-conns.jsonl`) · 깨진 JSON(`summarize19.JSON_ARTIFACTS` — 그 파일의 `…-missing` 사유도 함께). 요약기 예외(`summarize-failed` — 캠페인 멈춤)가 아니라 재측정 상한에 탄다(하네스 리뷰 루프 6 codex 2). 관측 전용(`gc.log.gz` · `snap-jit-*.json`)이 깨지면 결측 표시만 · 코드 결함으로 난 예외만 `summarize-failed` |
| `rows-missing` · `rows-broken` · `k6-summary-missing` · `k6-window-missing` · `stats-missing` · `k6-exit-<n>` | 하네스 | 기록 없음 · 깨짐 · k6 비정상 종료 |
| `deploy-failed` · `compose-up-failed` · `compose-down-failed` · `unhealthy` · `app-instances-not-one` · `reset-failed` · `warmup-failed` · `seed-failed` · `clock-offset-bad` · `app-config-failed` · `app-snap-failed` · `app-log-missing` · `end-check-failed` · `db-dump-failed` · `db-dump-missing` · `consistency-missing` · `stale-failed` · `meta-write-failed` · `summarize-failed` | 하네스 | 회차 절차 실패(summarize-failed는 캠페인이 멈춘다 — exit 8) |
| `consistency-unreadable` | 하네스 | 정합성 응답의 필수 위반 키(`CONSISTENCY_KEYS`) 누락 · null · 숫자 아님 · 그 밖 `v_*`의 숫자 아님 — '모든 위반 0'을 확인하지 못함(codex 3 · 위반 > 0이 함께 있으면 결함이 앞선다) |
| `defect:consistency` | 결함 | `/internal/consistency`의 `v_*` > 0(M3 — 결과가 아니라 결함 · 멈추고 보고) |

- 재측정(campaign19): 자리마다 환경 2번 · 하네스 2번(따로) · 연속 무효 5회 정지 · 무효 사유와 회차는 `CAMPAIGN.log` · `MATRIX.log`에 남는다(조용히 빼지 않는다).
  **status `ok`인데 `summary19.json`이 없거나 깨짐(resource.pass가 참 · 거짓이 아님) = 하네스 무효**(재측정 — 하네스 리뷰 K5 · `stair_state`).
- **k6 고정**(하네스 리뷰 K7 · ADR-011 · M2): campaign19.sh가 캠페인 시작에 `k6 version` 첫 줄 · 바이너리 sha256을 단계 `plan.json`(`k6_version` · `k6_sha256`)에 적고,
  재개(`--id`)와 회차마다 다시 대조한다(다르면 exit 2 · 멈춤). **재개 때 기존 결함(`defect:*`) 자리가 있으면 다른 자리를 재지 않고 곧바로 exit 9**(추가 RUN 없음 — 하네스 리뷰 루프 4 P1 · M3) ·
  SSE 재측정 라운드도 결함 자리는 대상이 아니다. run19.sh도 `K6_PIN_VERSION` · `K6_PIN_SHA256`이 주어지면 서버 접속 전에 대조한다(다르면 exit 2).
  resource는 계단을 오르려면 그 계단의 유효 결과가 있어야 해서 무효 회차를 **그 자리에서 곧바로** 재측정한다(상한은 같다 — 다 쓰면 그 계단은 `stuck`).

## 9. 캠페인 — 계단 오르기와 집계(`campaign19.json`)

- **네트워크에 막힌 셀**(§0): 자리마다 최대 계단만 잰다(통과 · 어김 모두 계단을 오르지 않음 · 무효면 같은 계단 재측정 — 상한 같음). `--next`는 끝에 `net_bound:<재지 않은 계단>`을 붙이고
  `CAMPAIGN.log`에 `NETBOUND rep<k> <셀> 앱 CPU <…> 측정 안 함 — <사유>`(T × 응답 크기 > 1Gbps) 줄을 남긴다 · 표의 그 계단 칸 `note` = `네트워크에 막혀 측정 안 함(최대 계단만)`.
  그 셀의 다른 계단 폴더가 있어도(스모크 등) 표 · 판정은 최대 계단만 본다.
- **계단 오르기(resource — 설계 §4 · `plan19.climb` · `summarize19.py --next <단계 폴더> <rep> <셀>`)**: 자리(rep, 셀)마다 작은 c부터 잰다 — 처음 통과(pass)하면 그 위 계단(최대 계단 제외)은 건너뛰고
  `CAMPAIGN.log`에 `SKIP … 통과한 계단 위라 측정 안 함` · 표의 계단 칸 `skipped_reps` · `note`로 남긴다(조용히 빼지 않는다) · **최대 계단은 모든 방식 · 모든 rep이 잰다**.
  재측정 상한을 다 써도 무효인 계단은 `stuck` — 그 위는 판정할 수 없어 최대 계단만 잰다(`무효로 남은 계단 위라 측정 안 함`) · 그 자리는 `--check` exit 4.
  `--next` 출력 = `run <c> <시도>` | `done[ stuck:…][ skipped:…][ skipped_stuck:…][ net_bound:…]` | `done defect:<c>`.
- **3회 처리**: rep마다 **따로 오른다**(rep 1의 결과로 rep 2 · 3의 계단을 정하지 않는다 — 한 회차의 잡음이 나머지 회차의 계단 목록을 정하지 않게).
  rep k의 필요 자원 c_k = 처음 통과한 계단(최대 계단에서도 어기면 없음). 방식의 **필요 자원 `needed` = 3회 모두 통과한 가장 작은 계단 = max(c_k)**('문제없이 처리'의 보수 기준 ·
  통과한 계단 위는 통과로 본다 — 계단을 건너뛴 전제와 같다) · 한 rep이라도 최대 계단에서 어기면 없음(= 이 서버로 불가). 참고로 `needed_median`(3회 중앙값) · `agree`(3회가 같은가) ·
  `nonmonotonic_reps`(아래 계단에서 통과했는데 최대 계단에서 어긴 rep — 단조 가정이 깨진 회차: 표에 '단조 아님')를 함께 적는다.
  **최대 계단 어김(Q/A 36 — 리뷰 K2를 바꿈)**: `top_fail_reps` = 최대 계단에서 어긴 rep. **모든 회차가 어기면**(`max_fail_reps`) `needed` = 없음 → `ct_status = max-fail` · D 추정 없음 · 후보 제외(Q/A 31).
  **일부 회차만 어기면** `needed`는 Q/A 29 문구대로(3회 모두 통과한 가장 작은 계단) 계산하고 `max_step_flag` = '최대 계단 어김 — 단조 아님(rep […])'을 표 · 판정에 남긴다 — 그 방식이 고른 방식이 되면 판정 = `needs-human`(사람 확인).
  일부만 어겼는데 3회 모두 통과한 계단이 없으면(어느 계단도 못 지킨 rep) `ct_status = no-common-pass`(D 추정 불가 · 후보 아님 — `rejected` `no-common-pass`).
  **조용히 빼지 않는다**(하네스 리뷰 루프 4 P5 · Q/A 36 취지): `partial_pass{min_c, d_est_cores, reps}` = 통과한 회차들의 최소 c(T)와 그 D 추정 · 표에 `partial_flag` —
  그 D 추정이 후보 최소(고른 방식) 이하이고(후보가 없으면 언제나) 헛선점이 상한 밖이 아니면 판정 `needs-human` · `flagged_partial`.
  **모든 회차가 최대 계단만 어기고 아래 계단에서는 회차마다 처음 통과가 있는 방식**(하네스 리뷰 루프 5 Opus 1)도 `max-fail`(후보 제외 · `rejected` `max-step-fail` — Q/A 36)은 그대로 두되
  `verdict` = '최대 계단 <n>회 어김 — 아래 계단 c… 통과(회차별 처음 통과) · 단조 아님 · D 추정 불가 · 후보 제외'(사실대로) · `partial_pass` · `partial_flag`를 같은 규칙으로 남기고 같은 조건에서 `needs-human` · `flagged_partial`.
- **c(T) · D 추정(Q/A 30)**: `c_t` = `needed`(계단을 다 잰 `state = ok` 방식만 · 네트워크에 막힌 셀은 없음) · `d_est_cores` = c(T) × `D_RATE` ÷ T(T = 잰 부하 `rate` — 없으면 `T_RATE`) — **선형 추정**이라 표에 `(추정)`으로 적는다
  (캐시 방식은 DB 읽기가 TTL · 변경마다라 실제로는 선형보다 유리할 수 있음 · 앱 한 대가 아니라 '총 코어'). `ct_status` = `ok` · `incomplete`(계단 미완) · `stuck`(무효로 남은 계단 있음) ·
  `max-fail`(모든 회차 최대 계단 실패 — D 추정 불가) · `no-common-pass`(3회 모두 통과한 계단 없음) · `net-bound`(네트워크에 막힘) · `ct_status_text` = 그 한국어. 잰 부하가 `T_RATE`와 다르면(스모크 등) `rate_note` —
  네트워크에 막힌 셀은 `rate_note` = '잰 부하 150/s(Q/A 32 — 회선 아래 · 최대 계단만) · T 300/s에서는 네트워크에 막힘(계산 — …)'.
  표 · 판정 문구의 D 추정 필요 코어는 소수 첫째 자리(정수면 정수 — T 300이라 c × 40000 ÷ 300은 대개 나누어떨어지지 않는다 · JSON 값은 그대로).
- `table[셀]` = `{state(ok · stuck · incomplete), rate(T), needed_by_rep, needed, needed_median, agree, nonmonotonic_reps, top_fail_reps, max_fail_reps, max_step_flag, network_bound, c_t, d_est_cores, ct_status, ct_status_text, t_rate, d_rate, est_note?, rate_note?,
  per_c{"c": 계단 칸}, at_max(최대 계단 칸의 지표), verdict?(네트워크에 막힘 사유 · 최대 계단 실패)}` ·
  계단 칸 = `{measured(유효 회차 수), pass, fail, skipped_reps, skipped_stuck_reps, stuck_reps, plan_mismatch_reps(고정 계획과 다른 마지막 시도 — 결과에 넣지 않음), note?, network_bound, 지표 중앙값 + _range + _none}`(지표 = §4 resource 줄).
  **값 없는 회차를 조용히 빼지 않는다**(하네스 리뷰 루프 2 L7): `<키>_none` = 값 없는 회차 수 · 조회 p50 · p99 · 선점 p99(값 없음 = 실패한 선점 무한대 · 판정 표본 없음)는
  **무한대로 둔 순위 중앙값**(`<키>_inf` 참이면 중앙값이 무한대 — 값은 null · 표에 `∞`) · 범위(`_range`)는 유한 값만.
  **화면 나이 · 클라이언트 시간**(`client_p50_sum · p99_sum` · `decode_p50 · p99` · `stale_late_p50 · p99 · frac`)의 중앙값 · 범위는 **판정 실패(pass = false) 회차를 뺀다** — 실패 회차 값은 `<키>_failed`에 따로(하네스 리뷰 K11).
- **판정(`decision` — Q/A 31 · Q/A 26을 바꿈 · 값은 plan19)**: 방식이 빠졌거나 `state ≠ ok`이면 `incomplete`(판정하지 않음) — 단 **판정 후보가 될 수 없는 셀(네트워크에 막힌 identity)만
  `stuck`**이면 판정을 계산하되 `provisional` = 참(잠정) · `campaign_state` = `incomplete`(그 셀도 최대 계단 3회를 재야 한다 — 하네스 리뷰 루프 2 L11 · 감사 2) · 후보 셀이 stuck이거나
  계단 미완 · 빠진 방식이 있으면 지금처럼 `incomplete`. 그 밖은 `provisional` = 거짓 · `campaign_state` = `complete`.
  `d_est_cores`가 있는 방식만 후보(캐시 없음 none도 같은 후보 — '캐시 없음이 통과하면 캐시 불필요' 규칙은 없다) · 네트워크에 막힌 셀 = `rejected` `network-bound` · 최대 계단 실패 = `max-step-fail`(D 추정 불가) →
  **최대 계단의 헛선점**이 같은 전송 형태 none 대비 +`DECIDE_FALSE_HOLD_PP`(4 — Q/A 38)%p 안(그 값 자체는 안) — **그 방식 또는 기준 none의 값이 없거나 결측 회차(`false_hold_none` > 0)가 있으면 `판정 불가`**(`undecided` — 하네스 리뷰 루프 3 codex 2: 남은 값만으로 고르지 않는다) → `d_est_cores` 최소(`least-d-cores` · `d_est_cores` · `c_t`) —
  판정 불가 방식의 `d_est_cores`가 후보 최소 이하면 결론을 내지 않는다(`undecidable`) →
  동률이면 더 단순한 쪽(`MODE_RANK` none < ttl < event < redis · 같은 방식이면 `FORM_RANK` bytes < objects) — 그래도 여럿이면 `best = null`(`simplest`에 남김 · 사람이 정함) ·
  고른 방식에 `max_step_flag`가 있으면 `best = null` · `flagged_best` · `needs-human`(Q/A 36) · 일부 회차 통과 방식(위 `partial_pass`)이 이길 수 있으면 `flagged_partial` · `needs-human` · 후보가 없을 때 판정 불가 방식이 있으면 `undecidable` · **실제로 헛선점 상한을 넘어 다 빠졌을 때만 `no-candidate`** · D 추정이 되는 방식이 없으면 `impossible`.
  **자원 배수**(`multiple` — best · `multiples` — simplest 각각) = `{ref, value, text}` · value = 같은 전송 형태 캐시 없음(`none-<전송>`)의 `d_est_cores` ÷ 고른 방식의 `d_est_cores`(추정) ·
  캐시 없음이 D 추정 불가(최대 계단 실패 · 네트워크에 막힘 · 계단 미완)면 value = null · text = `캐시 없음 불가(…)`. 기본값 결정은 사람이 한다.
- **표 출력**(`summarize19.py --campaign <resource 단계 폴더>`): 방식마다 `| 방식 | 상태 | 회차별 처음 통과 | c(T)(또는 ct_status_text) | D 추정 필요 코어(추정) | 최대 계단 조회 p99 · 헛선점 · 앱 CPU · DB CPU | 비고(verdict · rate_note · 단조 아님) |`
  + 판정 줄(rule · best · 사람 확인 표지 · 자원 배수 · 동률 · 제외 사유) — 전체는 `campaign19.json`.
- `sse`: `table[셀]` = `{ready, snap_ms_p99, prop_p50, prop_p99, per_conn_kib, app_cpu_write, miss_frac, alive_write0, alive_write1, closed_server, closed_server_in_write}`(놓친 비율 · 연결 유지 = 결과 — K8 · K15).

## 10. 로컬 검증(`run19.sh --local`)

- `--smoke --worktree --local` + 환경 `LOCAL19_HOME`(배포 폴더 뿌리) · resource는 `--cpus`: ssh 감싸개로 이 PC의 docker에 띄운다 · compose 프로젝트 `seatlab19local`(다른 프로젝트 · 상주 컨테이너를 건드리지 않음) ·
  db 포트 공개 없음(`compose.local19.yml`) · 자원 = plan19 `RES_LOCAL`(tmpfs · DB 메모리 한도만 작게). 측정에는 쓰지 않는다.
