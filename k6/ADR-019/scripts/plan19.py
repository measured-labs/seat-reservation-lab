#!/usr/bin/env python3
"""ADR-019 2단계 측정 계획의 단일 출처(측정 명세 docs/plans/2026-11-22/adr-019-measurement · 하네스 설계 harness-design.md §4(재합의 3) · 재합의 4(Q/A 30 · 31) · 계약 k6/ADR-019/INTERFACE.md).
셀 17방식(Q/A 14) · 단계(자원 계단 resource — 주 결과 · SSE sse · T 찾기 tfind — dry-run 도구) · 앱 CPU 계단 · 직접 재는 목표 부하 T + W · 필요 부하 D(추정용) ·
네트워크에 막힌 셀(identity · T × 응답 크기 > 1Gbps — 최대 계단만) · 회차 순서 · 회차 렌더(앱 손잡이 · 자원 · k6 환경) · 기대 설정(configprops · 앱 CPU 대조) · 시간 예산. run19.sh · campaign19.sh · summarize19.py · stale19.py · sse19.py · selftest19.py가 이 파일을 읽는다.

    plan19.py --cells                                                 → 셀 17개 표(JSON)
    plan19.py --ladder                                                → 앱 CPU 계단(공백으로 나눈 한 줄 — 오름차순 · 마지막 = 최대 계단)
    plan19.py --net-bound <셀>                                        → exit 0 + 사유 한 줄 = 네트워크에 막힘(최대 계단만 잰다) · exit 1 = 아님
    plan19.py --order <resource|sse>                                  → "순번 회차 셀" 줄(campaign19.sh order.txt — 자원 계단의 앱 CPU는 캠페인이 계단을 오르며 정한다)
    plan19.py --render --stage <resource|sse|tfind> --cell <셀> --rep k [--cpus c] [--over '<json>']   → 회차 계획 JSON(plan.json)
    plan19.py --expected-config <셀> [--cpus c] [--local]             → 기대 설정 JSON(configprops 접두어 → 키 → 값 · 앱 CPU · 컨테이너 자원 · JVM 옵션)
    plan19.py --config-check <셀> <app-config.json> [--cpus c] [--local]   → {"reasons":[…],"detail":[…]} · exit 0 일치 · 1 불일치 · 2 판정 불가
    plan19.py --budget [--json]                                       → 단계별 회차 수(자원 계단은 최소 · 최대) · 예상 시간 · 문제(있으면 exit 1)
    plan19.py --fixed                                                 → exit 0 = 측정 전 고정(FIXED = True) · 1 = 잠정 값(본 캠페인 거부)

**FIXED = True — 아래 수치는 측정 전 고정값이다(2026-11-24 · M1). FIXED가 False인 동안의 규칙:** 이 상태에서 run19.sh는 --smoke · --dry-run · --simulate만,
campaign19.sh는 --dry-run · --simulate만 허용한다(ADR-018 시작 조건 ⑤와 같은 방식). tfind는 값을 정하는 도구라 언제나 --smoke로만 돈다(캠페인 단계가 아니다)."""
import json
import math
import sys
from pathlib import Path

FIXED = True    # 측정 전 고정(2026-11-24 · M1 — .164 스모크 smoke19-164a · T 찾기 smoke19-164b 뒤 · 사용자 확인 "진행하자"). 결과를 본 뒤 바꾸지 않는다

# ---- 셀(17방식 — Q/A 14 · 하네스 설계 §2) -----------------------------------------------------------------------------------------
CACHE_MODES = [("ttl1", "ttl", 1), ("ttl5", "ttl", 5), ("redis1", "redis", 1), ("redis5", "redis", 5), ("event", "event", None)]
FORMS = [("bytes-gzip", "bytes", "gzip"), ("bytes-identity", "bytes", "identity"), ("objects", "objects", "gzip")]


def _cell(name, mode, ttl_s, cache_form, enc, transfer):
    gz = transfer == "gzip"
    return {"name": name, "mode": mode, "ttl_s": ttl_s if ttl_s is not None else 1, "cache_form": cache_form, "bytes_encoding": enc,
            "transfer": transfer, "compression": gz, "accept_gzip": gz}


def _cells():
    out = [_cell("none-gzip", "none", None, "objects", "gzip", "gzip"), _cell("none-identity", "none", None, "objects", "gzip", "identity")]
    for form, cache_form, enc in FORMS:
        for base, mode, ttl in CACHE_MODES:
            transfer = "identity" if enc == "identity" and cache_form == "bytes" else "gzip"
            out.append(_cell(f"{base}-{form}", mode, ttl, cache_form, enc, transfer))
    return out


CELLS = _cells()
CELL = {c["name"]: c for c in CELLS}
SSE_BASE = "event-bytes-gzip"          # SSE 셀 = event + bytes-gzip 하나(설계 §5 · test-contract-bytes §3) + push.enabled=true
STAGES = ("resource", "sse", "tfind")  # resource = 자원 계단(주 결과) · sse = SSE 연결 계단 · tfind = T 찾기(dry-run 도구 — 캠페인 단계 아님 · --smoke만)
CAMPAIGN_STAGES = ("resource", "sse")
REPS = 3
TFIND_CELL = "none-gzip"               # T 찾기 도구의 셀(.164 T 찾기 — none-gzip 10코어 500/s 통과 · 700/s 실패 → Q/A 30의 T 500 · 120초 스모크에서 500 못 버팀 → Q/A 34로 400 → Q/A 42로 300)

# ---- 공통 조건(M2 — 모든 셀 같다 · 셀 사이에 다른 것은 방식과 앱 CPU 수뿐) ---------------------------------------------------------------
SCHEDULE = 1
SEATS = 10_000                         # Q/A 3
HOLD_TTL_S = 300                       # 앱 기본 5분(가정 2 — 회차 부하 길이 < TTL)
EXPIRY_INTERVAL_S = 10
POOL = 10
TOMCAT_MAX_CONNECTIONS = 20_000
COMPRESSION_MIME = ["application/json"]
MAX_PER_USER = 2
# 자원(ADR-018 run18 RES 기준 · 앱 메모리만 4g — 사용자 Q/A 18 · 22: 캐시 때문에 2g 한도에 붙음(로컬 스모크 2,018~2,048MiB) → 모든 셀 같은 값 4g · ADR-010(2g)과 다름을 결과에 밝힘 · 세대형 ZGC 그대로).
# APP_CPUS는 회차마다 앱 CPU 계단 값으로 덮는다(render — 그 밖 자원 · JVM 옵션은 모든 회차 같다: M2).
RES = {"APP_CPUS": "4", "DB_CPUS": "4", "APP_MEM": "4g", "APP_JVM_OPTS": "-XX:+UseZGC", "APP_JVM_OPTS2": "-XX:+ZGenerational", "APP_JVM_OPTS3": "",
       "APP_JVM_OPTS4": "", "PG_CHECKPOINT_TIMEOUT": "5min", "PG_MAX_WAL_SIZE": "1GB", "PG_SHARED_BUFFERS": "128MB", "PG_TMPFS_SIZE": "12g", "DB_MEM": "14g",
       "REDIS_CPUS": "1", "REDIS_MEM": "1g"}
# 로컬 검증(run19.sh --local) 전용 — PC 메모리를 덜 잡는다(측정에는 쓰지 않는다)
RES_LOCAL = dict(RES, PG_TMPFS_SIZE="2g", DB_MEM="4g")
# 앱 JAVA_TOOL_OPTIONS = ADR-009 compose.yml의 조립(APP_JVM_OPTS … OPTS4 + 아래 꼬리) — 실효 설정 대조(K3)가 이 값과 컨테이너 env를 비교한다
APP_JVM_TAIL = "-XX:MaxRAMPercentage=75 -Xlog:async -Xlog:gc*,safepoint:file=/dev/shm/gc.log:time,uptime,level,tags:filecount=0"

# ---- 자원 계단(재합의 3 — Q/A 24 · 27 · 하네스 설계 §4) -------------------------------------------------------------------------------
CPU_STEPS = [1, 2, 4, 8, 10]           # 고정(2026-11-24). 앱 CPU 계단(코어 · 오름차순 · 정수) · 마지막 = 최대 계단(모든 방식이 잰다)
HOST_THREADS = 16                      # .164 하드웨어 스레드(명세 Q/A 24)
HOST_RESERVE = 1                       # 앱 · DB · Redis 밖에 남기는 몫(도커 · OS · 표본기)
CPU_MAX_ALLOWED = HOST_THREADS - int(RES["DB_CPUS"]) - int(RES["REDIS_CPUS"]) - HOST_RESERVE   # = 10 — DB 4코어 · Redis와 나눠 쓰는 한도
T_RATE = 300                           # 고정(2026-11-24 · 하네스 리뷰 루프 5 — Q/A 42). 직접 재는 목표 조회 도착률 T(/s · 모든 resource 회차 같음 · .164 한 대로 직접 잴 수 있는 위쪽).
                                       #   이력: Q/A 30의 500/s → Q/A 34로 400(smoke19-164c: 500/s × 120초에서 캐시 없음 10코어도 못 버팀) → Q/A 42로 300(예열 보강(Q/A 41) 뒤
                                       #   none-gzip 10코어 · 400/s × 120초 5번 중 2번 실패(Q/A 42 근거) — 시작 과도가 아니라 부하 중간 순간 피크(smoke19-164g 앱 CPU 6.2 → 10 · 측정 밖 0) ·
                                       #   가설 = 동시 GC × CPU 쿼터 스로틀링(CS-1 — 미확정 · GC 로그 · 스로틀 관측 칸으로 확인) → 30초 계단 앱 CPU 4.3코어인 300으로 여유)
D_RATE = 40_000                        # Q/A 30 — 필요 부하 D(/s · README 전제 20만 명 ÷ 5초). 직접 재지 않는다 — D 추정 필요 코어 = c(T) × D ÷ T(선형 추정)
W_RATE = 10                            # 고정(2026-11-24) — 고르는 사용자 도착률(/s · 모든 회차 같음)
RES_S = 120                            # 고정(2026-11-24) — resource 회차 부하 길이(초)
RES_WARM_S = 20                        # 고정(2026-11-24 · Q/A 41 — smoke19-164e 시작 약 40초 과도: 예열 50/s × 20초가 400/s를 데우지 못함 · 10 → 20 · Q/A 42로 300에도 그대로) —
                                       #   resource 회차 앞 몇 초는 판정 표본에서 뺀다
IDENTITY_NET_RATE = 170                # 1Gbps(125MB/s) ÷ 비압축 1만 석 맵 ≈ 0.7MB → 약 170/s(명세 사전 확인 · .164 스모크 본문 701,7xx바이트) —
                                       # T가 넘으면(T × 응답 크기 > 1Gbps) identity 셀은 '네트워크에 막힘': 최대 계단만 재고 계단을 오르지 않는다 · D 추정 · 후보 제외(Q/A 31)
IDENTITY_BODY_MB = 0.7                 # 사유 문구용(비압축 본문 크기 — 판정은 IDENTITY_NET_RATE 하나로)
IDENTITY_MEASURE_RATE = 150            # 고정(2026-11-24 · 하네스 리뷰 루프 1 — Q/A 32 사용자 결정 · 값은 바꾸지 않음). 네트워크에 막힌(identity) 셀을 최대 계단에서 재는 조회 도착률(/s) —
                                       # 회선 사용(하네스 리뷰 루프 2 L9 — budget identity_wire): (조회 150 + 고르는 사용자 W 10) × 약 0.7MB + curl 표본(0.7MB ÷ DECODE_GAP_S)
                                       # ≈ 112MB/s ≈ 1Gbps(125MB/s)의 약 90%(1Gbps 아래 · 상주 서비스와 나눠 쓰는 여유는 약 10%). 표에는 'T에서는 네트워크에 막힘(계산)'과 나눠 적는다
LINK_MB_S = 125.0                      # 고정(2026-11-24 · 하네스 리뷰 루프 2) — .164 회선 1Gbps = 125MB/s(budget 회선 사용률의 분모 · 넘으면 문제)

# ---- T 찾기(dry-run 도구 — Q/A 25 · 앞의 벽 찾기 도구) ---------------------------------------------------------------------------------
TFIND_STEPS = [300, 500, 700, 900, 1100, 1300, 1600, 2000]   # 고정(2026-11-24 · T 찾기 smoke19-164b와 같은 계단 — 그때 T 500 근거 → Q/A 34로 400 → Q/A 42로 300) — 조회 도착률 계단(/s · 오름차순) · none-gzip × 최대 계단 앱 CPU
STEP_S = 30                            # 고정(2026-11-24) — T 찾기 계단 길이(초)
STEP_WARM_S = 10                       # 고정(2026-11-24) — 계단 앞 몇 초는 판정 표본에서 뺀다

# ---- 판정(Q/A 9 — 회차 · 계단 모두 같은 기준 · 고정(2026-11-24) · 결과를 본 뒤 바꾸지 않는다) ------------------------------------------------------
MAP_P99_LIMIT_MS = 500.0               # 고정(2026-11-24) — 조회 p99 상한
HOLD_P99_LIMIT_MS = 100.0              # 고정(2026-11-24) — 선점 p99 상한(자원 계단 회차에는 같은 회차 안 베이스라인이 없어 절대 상한으로 — T 찾기도 같은 값)
ERR_RATE_MAX = 0.01                    # 고정(2026-11-24) — (5xx + 연결 실패 + 보내지 못한 반복) ÷ 계획 요청 상한
# Q/A 31 판정 규칙(Q/A 26을 바꿈 — 'D 추정 필요 코어가 가장 적은 방식'. 캐시 없음도 같은 후보 — '캐시 없음이 통과하면 캐시 불필요'는 없앴다)
DECIDE_FALSE_HOLD_PP = 4.0             # 고정(2026-11-24 · Q/A 38 — +2 → +4%p: 회차당 이항 표준오차 약 1.4~1.7%p · 3회 중앙값 차이 약 2%p 폭) — 헛선점 비율이 같은 전송 형태의 none 대비 +X%p 안(최대 계단에서 — 모든 방식이 잰 같은 자원)
MODE_RANK = {"none": 0, "ttl": 1, "event": 2, "redis": 3}   # 동률이면 더 단순한 쪽(Q/A 31 — Q/A 26과 같은 순서)
FORM_RANK = {"bytes": 0, "objects": 1}                     # bytes와 objects 동률이면 objects 아님 — none은 objects 형태로 적혀 있어도 0

# ---- 표본 · SSE · 예열 -----------------------------------------------------------------------------------------------------------
THINK_S = (0.0, 2.0)                   # Q/A 5 — 생각 시간 ~ U[0, 2]초(시드로 결정적)
PICK_TOP_K = 20                        # 고정(2026-11-24) — 고르는 사용자는 맵에서 빈자리로 본 좌석 중 좌석 번호 앞쪽 K개(인기 구역) 가운데 하나를 고른다
RELEASE_FRAC = 0.5                     # 고정(2026-11-24) — 선점 성공 뒤 해제하는 비율(나머지는 그대로 둔다)
RELEASE_DELAY_S = (1.0, 3.0)           # 고정(2026-11-24) — 해제까지 ~ U초
STALE_SAMPLE_EVERY = 20                # 고정(2026-11-24) — 화면 나이 표본률: 보는 사용자 응답 N개마다 1개(반복 번호 mod N == 0 — 결정적)
SAMPLE_MISSING_MAX = 0.05              # 고정(2026-11-24) — 표본 누락 비율 상한(계획 표본 대비) — 넘으면 하네스 무효
DECODE_SAMPLES = 5                     # 고정(2026-11-24) — resource 회차마다 저장하는 실제 응답 바이트 수(curl 원본)
DECODE_REPEAT = 50                     # 고정(2026-11-24) — decode19.py 반복 측정 횟수(표본마다)
DECODE_GAP_S = 2                       # 고정(2026-11-24 · 하네스 리뷰 루프 2 — run19.sh에 있던 값을 이곳으로) — curl 표본 사이 쉼(초)
SSE_STEPS = [500, 1000, 2000]          # Q/A 7 — 연결 계단
SSE_OPEN_RATE = 50                     # 고정(2026-11-24) — 초당 여는 연결 수
SSE_OPEN_TIMEOUT_S = 120               # 고정(2026-11-24) — 모든 연결의 첫 맵을 기다리는 상한(넘으면 sse-open-timeout)
SSE_WRITE_RATE = 2                     # 고정(2026-11-24) — SSE 회차의 저속 쓰기 도착률(/s · 고르는 사용자와 같은 흐름)
SSE_WRITE_S = 60                       # 고정(2026-11-24) — 저속 쓰기 길이(초)
SSE_SETTLE_S = 5                       # 고정(2026-11-24) — 쓰기 끝 뒤 마지막 change를 기다리는 시간
SSE_MEM_WIN_S = 10                     # 고정(2026-11-24 · 하네스 리뷰 루프 2 L10) — 연결당 메모리의 앞 · 뒤 창(초): 열기 전 창 · 모든 연결이 첫 맵을 받은 뒤 창.
                                       #   docker stats 실제 간격(스모크 실측 최대 4.3초 — STATS_S 주석)의 2배 이상 · 창 안 앱 메모리 표본 0이면 stats-sparse.
                                       #   run19.sh는 표본기 시작 뒤 이 창만큼 지나서 연결을 열고, 첫 맵 뒤 이 창만큼 기다린 뒤 스냅숏 · 쓰기를 시작한다(창이 쓰기와 겹치지 않게)
WARMUP = {"s": 30, "w": 5}              # 고정(2026-11-24 · Q/A 41 — smoke19-164e 시작 약 40초 과도: 예열 50/s × 20초가 400/s를 데우지 못함 · Q/A 42로 300에도 그대로) — 예열(시드 전 · 30초 ·
                                       #   쓰기 5/s 그대로). 조회 도착률 = 그 셀의 잰 부하(render — resource = 그 회차 부하(T 300/s · identity 셀 150/s) ·
                                       #   sse · tfind = T) — 모든 셀 같은 규칙(M2). 시드 reset 전이라 홀드 TTL과 무관(시드가 홀드 · 캐시를 비운다)
PC_MEM_RUN_MIN_KB = 4 * 1024 * 1024    # ADR-014 plan14 그대로
CONSISTENCY_GRACE_S = 20               # /internal/consistency?graceSeconds — 배치 주기 × 2
STATS_S = 1                            # docker stats 표본 주기(초 — 설계 §3 · 실제 간격은 원격 docker stats 한 번이 2~3초라 약 3.3~4.3초 — 스모크 실측)
# 표본 덮개 · 원인 근거(고정(2026-11-24 · 하네스 리뷰 루프 1) — 판정표 K4 · K10 · K12. 결과를 본 뒤 바꾸지 않는다)
STATS_MAX_GAP_S = 10                   # K4 — 판정 구간(계단마다 · sse는 쓰기 창)에서 app · db · redis docker stats 표본 사이 최대 간격(구간 앞뒤 끝 포함). 넘거나 표본 0 = 하네스 무효(stats-sparse)
                                       #   스모크 실측 최대 4.3초(smoke19-164b)의 약 2.3배
PC_SAMPLE_MAX_GAP_S = 15               # K4 — 부하 창에서 PC 표본(5초 주기) 사이 최대 간격(앞뒤 끝 포함). 넘거나 표본 0 = 하네스 무효(pc-sample-sparse)
SERVER_SAT_FRAC = 0.9                  # K10 — 판정 표본 0 + 연결 실패 계단의 '서버 쪽 근거' = 그 판정 구간 앱 CPU 평균 ≥ 이 비율 × 앱 CPU 계단 c(있으면 결과 · 없으면 환경 무효)
SEND_LAG_P99_MAX_MS = 1000.0           # K12 — 송신 지연(실제 송신 − 예정 송신(시나리오 시작 + 반복 번호 ÷ 도착률)) p99 상한. 서버가 버틴 계단에서 넘으면 환경 무효(k6-send-lag)
K6_REQ_TIMEOUT_S = 60                  # 고정(2026-11-24 · 하네스 리뷰 루프 1) — k6 요청 시간 상한(초 · k6 기본값과 같은 값을 map19가 요청마다 명시)
TIMEOUT_EVIDENCE_FRAC = 0.9            # 고정(2026-11-24 · 하네스 리뷰 루프 1 — 메인 판정) — 상태 0 요청 중 걸린 시간 ≥ 이 비율 × 요청 시간 상한 = 시간 초과(서버가 답하지 않음)
                                       #   = 서버 쪽 근거(그 계단의 실패는 결과) · 바로 끝난 상태 0(연결 거부 · 리셋)만 환경 무효 후보(k6-conn-error)
K6_CPU_SAT_FRAC = 0.9                  # K12 — 부하 창 k6 프로세스 CPU(ps pcpu — 수명 평균이라 순간값보다 작다) 최대 ≥ 이 비율 × PC 코어 수 × 100% = 환경 무효(k6-cpu-saturated)
# 홀드 TTL 예산(고정(2026-11-24 · 하네스 리뷰 루프 2 L1) — 첫 선점 ~ k6 끝 · ~ DB 덤프를 나눠 본다)
QUIET_MAX_S = 180                      # run19.sh quiet19 상한(초 — 값은 그대로 · 이곳이 출처): 부하 뒤 밀린 요청이 다 처리될 때까지 기다리는 최대
COLLECT_S = 30                         # 부하 뒤 덤프까지의 수집 몫(초 — quiet 제외: 시계 차 · 스냅숏 · 정합성 · 덤프). 스모크 실측 k6 끝 → 덤프 완료 최대 11.7초
                                       #   (smoke19-164a sse500 · quiet 2초 포함 · resource는 3.7~4.0초)의 약 2.5배

# 하네스 리뷰 루프 3(고정(2026-11-24 · 하네스 리뷰 루프 3) — 결과를 본 뒤 바꾸지 않는다)
HOST_OTHER_CPU_MAX = 1.0               # Q/A 37 — 측정 밖 컨테이너(.164 docker stats 전체 중 이 프로젝트 밖) CPU 합의 판정 구간 평균 상한(코어). 넘으면 환경 무효 host-busy.
                                       #   평균인 까닭: 측정을 흔드는 것은 판정 구간 동안 빼앗긴 CPU 총량이고, docker stats 한 표본의 순간 튐(p90)은 표본 30개 안팎에서 흔들린다
PC_OTHER_CPU_MAX = 4.0                 # 고정(2026-11-25 · Q/A 45 — 2.0에서 바꿈) — PC 쪽 짝(Q/A 37): 판정 구간(host_check와 같은 창) PC 표본 사이 PC 전체 바쁨(/proc/stat 차분) − 측정
                                       #   프로세스(k6 · sse19 누적 CPU 차분 — 믿을 수 없는 구간이 창과 겹치면 pc-sample-sparse · 재점검 PC 2)의 시간 가중 평균 상한(코어 — 24코어 PC). 넘으면 환경 무효 pc-busy(계단 통과와 무관 — 과부하 허용 대상 아님).
                                       #   조용한 PC 실측(smoke19-164k): 측정 중 측정 밖 2.40~2.76코어(상시 데스크톱 약 1.9 + 표본기 ssh · jq) → 2.0이면 전부 무효 · 4.0 = 실측 최대 + 약 1.2 여유
                                       #   (오염 사례 smoke19-164i: 측정 밖 약 17코어 · 송신 지연 p99 293ms — 여전히 크게 갈림)
WRITE_AMBIGUOUS_MAX = 0.05             # codex 4 — 쓰기 기록 대조에서 커밋 순서가 모호한 좌석(같은 좌석의 쓰기 구간이 겹침) ÷ 쓴 좌석 상한(SAMPLE_MISSING_MAX와 같은 5%).
                                       #   넘으면 하네스 무효 write-record-ambiguous(대조가 좌석 대부분을 확인하지 못함)
# 하네스 리뷰 루프 5(고정(2026-11-24 · 하네스 리뷰 루프 5) — 결과를 본 뒤 바꾸지 않는다)
WARMUP_DROP_MAX = 0.15                 # codex 1 — 예열 k6의 보내지 못한 조회 반복(dropped_iterations{scenario:view0}) ÷ 계획(예열 도착률 × 예열 길이) 상한.
                                       #   최대 계단(앱 CPU = CPU_STEPS[-1] — sse · tfind 포함) 회차만 판정: 넘으면 warmup-short(통과 회차 = 하네스 무효 · 기준을 어긴 과부하 회차 =
                                       #   overload_tolerated) · 그 아래 계단은 기록만(summary warmup). 근거(.164 예열 요약 실측 — Q/A 41 · 42 전 T 400 예열): 10코어 · 400/s 예열 누락 1.5% · 8.4% · 3.9%
                                       #   (smoke19-164f rep1 · rep2 · 164g) · sse 0% · 0.15% · identity 150/s 0.1% → 최대 8.4%의 약 1.8배. 작은 계단은 JIT 컴파일이 예열 CPU를 먹어
                                       #   누락이 정상(1코어 90~98% — 164c · 164e · 164f · 2코어 90%인 164c ttl1-bytes-gzip c2도 본부하 통과) — 판정하면 통과 계단이 늘 무효가 된다
                                       #   고정(2026-11-24 · 하네스 리뷰 루프 6) — 같은 값을 예열 고르는 사용자(pick — 쓰기 WARMUP w/s × s)의 보내지 못한 반복 ÷ 계획에도 쓴다
                                       #   (codex 1 — 같은 최대 계단 회차 · 같은 과부하 허용 · pick 지표가 없으면 short). 별도 값을 두지 않는 까닭: 예열 pick 누락 실측이 없어
                                       #   근거 있는 다른 값을 정할 수 없고, '예열 부하가 계획대로 나갔나'는 조회와 같은 질문이다
CONSISTENCY_KEYS = ("v_duplicate_hold_seats", "v_excess_hold_rows", "v_duplicate_confirmed_seats", "v_reserved_without_confirmed",
                    "v_confirmed_on_unreserved_seat", "v_held_without_hold", "v_hold_on_unheld_seat", "v_stale_held_seats", "v_over_limit_users",
                    "v_counter_mismatch")
                                       # codex 3 — 앱 /internal/consistency(LoadtestDataService.consistency)가 내는 위반 키 전부 · 모두 있고 숫자 0이어야 한다.
                                       #   v_counter_mismatch는 매수 방식이 counter 계열일 때만 나온다 — ADR-019 compose는 limit-strategy를 넣지 않아 앱 기본(counter-upsert-precheck)
SEAT_MAP_FIELDS = ("seatId", "section", "rowNo", "seatNo", "available")   # codex 7 — 1단계 계약 test-contract.md §2(필드 정확히 다섯 · seatId 오름차순)
SEAT_MAP_TYPES = (int, str, int, int, bool)

# ---- 하네스 상수 -----------------------------------------------------------------------------------------------------------------
USER_BASE = {"warmup": 9_000_000, "tfind": 1_000_000, "resource": 3_000_000, "sse": 5_000_000}
SEED = "adr019"
OTHER_S = 150                          # 회차 고정 몫(배포 · 기동 · 예열 · 시드 · 수집 · 내리기)
GRACE_S = 10                           # k6 gracefulStop
ORDER_ROT = 6                          # 회차 r의 셀 순서 = CELLS를 (r − 1) × 6칸 회전(시간 효과와 섞이지 않게)
BUDGET_HOURS = None                    # Q/A 17 — 상한 없음(예상 시간만 보고)


def _vus(rate, life_s):
    pre = max(20, math.ceil(rate * life_s * 1.3))
    return pre, max(pre + 10, math.ceil(pre * 2))


def values():
    return {k: v for k, v in globals().items() if k.isupper() and k not in ("CELL", "CELLS", "CACHE_MODES", "FORMS")}


def cpu_max():
    return CPU_STEPS[-1]


def net_bound(cell, rate=None):
    """네트워크에 막힌 셀인가(Q/A 31): 압축 없는(identity) 셀이고 조회 도착률(기본 T) > IDENTITY_NET_RATE(= 1Gbps ÷ 비압축 맵) — 최대 계단만 잰다."""
    c = CELL.get(cell)
    r = T_RATE if rate is None else rate
    return bool(c and c["transfer"] == "identity" and r > IDENTITY_NET_RATE)


def net_bound_reason(rate=None):
    r = T_RATE if rate is None else rate
    return (f"네트워크에 막힘 — 압축 없는 응답: T {r:g}/s × 약 {IDENTITY_BODY_MB:g}MB ≈ {r * IDENTITY_BODY_MB:g}MB/s > 1Gbps(125MB/s · 한도 약 {IDENTITY_NET_RATE}/s · 계산) "
            f"· 최대 계단에서 회선 아래 {IDENTITY_MEASURE_RATE}/s로만 잼(Q/A 32 — 계단 오르기 안 함) · D 추정 · 후보 제외")


def ladder_of(cell, ladder=None):
    """그 셀이 오르는 앱 CPU 계단 — 네트워크에 막힌 셀은 최대 계단 하나(Q/A 31) · 그 밖은 전체 계단."""
    ladder = list(ladder or CPU_STEPS)
    return ladder[-1:] if net_bound(cell) else ladder


def sse_cell(n):
    return f"sse{n}"


def cells_of(stage):
    if stage == "sse":
        return [sse_cell(n) for n in SSE_STEPS]
    if stage == "tfind":
        return [TFIND_CELL]
    return [c["name"] for c in CELLS]


def reps_of(stage):
    return REPS if stage == "resource" else 1


def order(stage):
    """캠페인 단계의 자리 순서 [(순번, 회차, 셀)] — 회차 우선(rep 1 → 3) · 회차 r은 셀 목록을 (r − 1) × ORDER_ROT칸 회전. SSE는 연결 계단 오름차순 1회씩.
    자원 계단의 자리(회차, 셀)마다 앱 CPU 계단은 캠페인이 오르며 정한다(climb — 처음 통과하면 그 위는 최대 계단만)."""
    if stage not in CAMPAIGN_STAGES:
        raise SystemExit(f"캠페인 단계 {stage}(resource · sse — tfind는 run19.sh --smoke로만)")
    rows, seq = [], 0
    for r in range(1, reps_of(stage) + 1):
        names = cells_of(stage)
        k = ((r - 1) * ORDER_ROT) % len(names)
        for c in names[k:] + names[:k]:
            seq += 1
            rows.append((seq, r, c))
    return rows


def climb(results, ladder=None):
    """자원 계단 오르기(회차 하나 · 셀 하나 — 설계 §4). results = {c: 'pass' | 'fail' | 'stuck'}(stuck = 재측정 상한을 다 써도 무효).
    작은 c부터 — 처음 통과(pass)하면 그 위 계단(최대 계단 제외)은 건너뛴다 · stuck이면 그 위는 판정할 수 없어 최대 계단만 · 최대 계단은 언제나 잰다.
    반환 {next: 다음에 잴 c 또는 None, skipped: 통과한 계단 위라 건너뛴 c, skipped_stuck: 무효 계단 위라 건너뛴 c, needed: 처음 통과한 c 또는 None}."""
    ladder = list(ladder or CPU_STEPS)
    top = ladder[-1]
    skipped, skipped_stuck, needed, stop = [], [], None, None
    for c in ladder:
        if stop is not None and c != top:
            (skipped if stop == "pass" else skipped_stuck).append(c)
            continue
        if c not in results:
            return {"next": c, "skipped": skipped, "skipped_stuck": skipped_stuck, "needed": needed}
        if results[c] == "pass" and needed is None and stop is None:
            needed, stop = c, "pass"
        elif results[c] == "stuck" and stop is None:
            stop = "stuck"
    return {"next": None, "skipped": skipped, "skipped_stuck": skipped_stuck, "needed": needed}


def base_of(cell):
    """셀 → 앱 손잡이를 정하는 셀(SSE 셀은 event-bytes-gzip)."""
    if cell.startswith("sse"):
        n = int(cell[3:]) if cell[3:].isdigit() else None
        if n not in SSE_STEPS:
            raise SystemExit(f"SSE 셀 {cell}")
        return CELL[SSE_BASE], True
    if cell not in CELL:
        raise SystemExit(f"셀 {cell}")
    return CELL[cell], False


def app_env(cell):
    c, push = base_of(cell)
    return {"MAP_MODE": c["mode"], "MAP_TTL": f"{c['ttl_s']}s", "MAP_CACHE_FORM": c["cache_form"], "MAP_BYTES_ENCODING": c["bytes_encoding"],
            "MAP_PUSH": "true" if push else "false", "COMPRESSION": "true" if c["compression"] else "false",
            "HOLD_TTL": f"{HOLD_TTL_S}s", "EXPIRY_INTERVAL": f"{EXPIRY_INTERVAL_S}s", "POOL_SIZE": str(POOL),
            "TOMCAT_MAX_CONNECTIONS": str(TOMCAT_MAX_CONNECTIONS)}


def _bytes(v):
    """compose 메모리 값('4g' · '512m') → 바이트(docker inspect HostConfig.Memory와 같은 단위)."""
    v = str(v).strip().lower()
    mult = {"k": 2 ** 10, "m": 2 ** 20, "g": 2 ** 30}.get(v[-1:])
    return int(float(v[:-1]) * mult) if mult else int(v)


def expected_jvm(res=None):
    """앱 JAVA_TOOL_OPTIONS 기대 값(ADR-009 compose.yml 조립 — 빈 APP_JVM_OPTS*는 건너뜀)."""
    res = res or RES
    return " ".join([res[k] for k in ("APP_JVM_OPTS", "APP_JVM_OPTS2", "APP_JVM_OPTS3", "APP_JVM_OPTS4") if res.get(k)] + [APP_JVM_TAIL])


def expected_config(cell, cpus=None, local=False):
    c, push = base_of(cell)
    out = {
        "seat.seat-map": {"mode": c["mode"].upper(), "ttl": f"PT{c['ttl_s']}S", "cacheForm": c["cache_form"].upper(),
                          "bytesEncoding": c["bytes_encoding"].upper(), "push.enabled": push},
        "server": {"compression.enabled": c["compression"], "compression.mimeTypes": COMPRESSION_MIME,
                   "tomcat.maxConnections": TOMCAT_MAX_CONNECTIONS},
        "seat.hold": {"expiryMode": "SWEEP", "ttl": f"PT{HOLD_TTL_S // 60}M" if HOLD_TTL_S % 60 == 0 else f"PT{HOLD_TTL_S}S",
                      "maxPerUser": MAX_PER_USER, "strategy": "PESSIMISTIC_NOWAIT"},
        "spring.datasource.hikari": {"maximumPoolSize": POOL},
    }
    if cpus is not None:
        # 앱 CPU 실효 값: 컨테이너 NanoCpus(docker inspect) = c × 10⁹ · JVM이 보는 CPU 수(지표 system.cpu.count) = ⌈c⌉
        out["app_cpus"] = {"nano_cpus": int(round(float(cpus) * 1e9)), "system_cpu_count": math.ceil(float(cpus))}
        # K3 — 앱 · DB · Redis 컨테이너 CPU(NanoCpus) · 메모리(바이트)와 앱 JVM 옵션(M2 — 셀 사이에 다른 것은 앱 CPU 수뿐). 로컬 검증은 RES_LOCAL
        res = RES_LOCAL if local else RES
        out["containers"] = {"app": {"cpu": out["app_cpus"]["nano_cpus"], "mem": _bytes(res["APP_MEM"])},
                             "db": {"cpu": int(round(float(res["DB_CPUS"]) * 1e9)), "mem": _bytes(res["DB_MEM"])},
                             "redis": {"cpu": int(round(float(res["REDIS_CPUS"]) * 1e9)), "mem": _bytes(res["REDIS_MEM"])}}
        out["jvm"] = expected_jvm(res)
    return out


def _get(props, prefix, dotted):
    for b in props:
        if b.get("prefix") == prefix:
            cur = b.get("properties")
            for part in dotted.split("."):
                cur = cur.get(part) if isinstance(cur, dict) else None
            return cur
    return None


def config_check(cell, cfg, cpus=None, local=False):
    """app-config.json(dict — configprops · containers · system_cpu_count · java_tool_options · encoding_probe) ↔ 기대 설정.
    cpus를 주면 앱 CPU 실효 값 · 앱 · DB · Redis 컨테이너 CPU · 메모리 · 앱 JVM 옵션도 대조한다(K3 — local = 로컬 검증 자원 RES_LOCAL).
    사유 cond-config-mismatch(값 다름) · cond-config-missing(파일 없음 · 깨짐)."""
    try:
        want = expected_config(cell, cpus, local)
    except SystemExit as e:
        return 2, {"reasons": ["cond-config-missing"], "detail": [str(e)]}
    if not isinstance(cfg, dict) or not isinstance(cfg.get("configprops"), list):
        return 2, {"reasons": ["cond-config-missing"], "detail": ["app-config.json 없음·깨짐"]}
    props, detail, notes = cfg["configprops"], [], []
    for prefix, kv in want.items():
        if prefix in ("app_cpus", "containers", "jvm"):
            continue
        for key, w in kv.items():
            got = _get(props, prefix, key)
            if got is None and prefix == "server" and key.startswith("compression."):
                # Spring Boot 3.5 configprops의 server 빈은 compression을 드러내지 않는다(로컬 스모크 실측) — 아래 행동 대조(encoding_probe)가 실효 값이다
                notes.append(f"{prefix}.{key}: configprops에 없음 — 응답 압축은 encoding_probe로 대조")
                continue
            ok = (got is w) if isinstance(w, bool) or isinstance(got, bool) else (list(got) == list(w) if isinstance(w, list) and isinstance(got, list) else got == w)
            if not ok:
                detail.append(f"{prefix}.{key}: 기대 {w!r} · 실제 {got!r}")
    if "app_cpus" in want:
        apps = [k for k in (cfg.get("containers") or []) if isinstance(k, dict) and str(k.get("name", "")).endswith("-app-1")]
        got_nano = apps[0].get("cpu") if len(apps) == 1 else None
        if got_nano != want["app_cpus"]["nano_cpus"]:
            detail.append(f"app NanoCpus: 기대 {want['app_cpus']['nano_cpus']} · 실제 {got_nano!r}(앱 컨테이너 {len(apps)}개)")
        got_cnt = cfg.get("system_cpu_count")
        if got_cnt != want["app_cpus"]["system_cpu_count"]:
            detail.append(f"system.cpu.count: 기대 {want['app_cpus']['system_cpu_count']} · 실제 {got_cnt!r}")
        conts = [k for k in (cfg.get("containers") or []) if isinstance(k, dict)]
        for role, w in want["containers"].items():
            got = [k for k in conts if str(k.get("name", "")).endswith(f"-{role}-1")]
            got = got[0] if len(got) == 1 else {}
            for key, label in (("cpu", "NanoCpus"), ("mem", "Memory")):
                if role == "app" and key == "cpu":
                    continue   # 위 app NanoCpus에서 대조
                if got.get(key) != w[key]:
                    detail.append(f"{role} {label}: 기대 {w[key]} · 실제 {got.get(key)!r}(컨테이너 {'있음' if got else '없음 · 여럿'})")
        jto = [x[len("JAVA_TOOL_OPTIONS="):] for x in (cfg.get("java_tool_options") or []) if isinstance(x, str) and x.startswith("JAVA_TOOL_OPTIONS=")]
        if jto != [want["jvm"]]:
            detail.append(f"JAVA_TOOL_OPTIONS: 기대 {want['jvm']!r} · 실제 {jto!r}")
    want_enc = expected_encoding(cell)
    probe = cfg.get("encoding_probe")
    if not isinstance(probe, dict):
        detail.append("encoding_probe 없음")
    else:
        for req, w in want_enc.items():
            got = (probe.get(req) or {})
            if got.get("status") != 200 or got.get("content_encoding") != w:
                detail.append(f"encoding_probe.{req}: 기대 Content-Encoding {w!r} · 실제 {got.get('content_encoding')!r}(상태 {got.get('status')})")
    return (1 if detail else 0), {"reasons": ["cond-config-mismatch"] if detail else [], "detail": detail, "notes": notes}


def expected_encoding(cell):
    """응답 압축의 실효 값(행동): 맵 GET에 Accept-Encoding: gzip을 보내면 압축 켬 셀만 Content-Encoding: gzip(objects = Tomcat · bytes-gzip = 담긴 gzip ·
    bytes-identity + 압축 끔 = JSON — test-contract-bytes §2) · 머리가 없으면 모든 셀이 압축 없음."""
    c, _ = base_of(cell)
    return {"gzip_req": "gzip" if c["compression"] else None, "plain_req": None}


def slot_of(stage, cell, cpus):
    """결과 폴더의 자리 경로(<단계>/ 아래): resource = <셀>/c<앱 CPU> · 그 밖 = <셀>."""
    return f"{cell}/c{cpus:g}" if stage == "resource" else cell


OVER_KEYS = {"rate", "resS", "resWarmS", "steps", "stepS", "stepWarmS", "w", "sampleEvery", "sseConns", "sseWriteS", "sseOpenRate", "decodeSamples", "warmupS"}


def render(stage, cell, rep, cpus=None, over=None):
    over = dict(over or {})
    if set(over) - OVER_KEYS:
        raise SystemExit(f"--over 키는 {sorted(OVER_KEYS)}만")
    if stage not in STAGES or cell not in cells_of(stage) or rep not in range(1, reps_of(stage) + 1):
        raise SystemExit(f"단계 {stage} · 셀 {cell} · 회차 {rep}")
    if stage == "resource":
        if cpus is None:
            raise SystemExit("resource 단계는 --cpus(앱 CPU 계단 값)가 필요하다")
        cpus = float(cpus)
        if cpus not in [float(x) for x in CPU_STEPS]:
            raise SystemExit(f"--cpus {cpus:g}는 앱 CPU 계단 {CPU_STEPS}에 없다")
    else:
        if cpus is not None and float(cpus) != float(cpu_max()):
            raise SystemExit(f"{stage} 단계의 앱 CPU는 최대 계단 {cpu_max()}로 고정(--cpus를 주지 않는다)")
        cpus = float(cpu_max())
    c, push = base_of(cell)
    w = float(over.get("w", W_RATE))
    life_pick = THINK_S[1] + RELEASE_DELAY_S[1] + 3
    if stage == "tfind":
        steps = [float(x) for x in over.get("steps", TFIND_STEPS)]
        step_s, warm_s = float(over.get("stepS", STEP_S)), float(over.get("stepWarmS", STEP_WARM_S))
        sample_every = 0
    elif stage == "resource":
        # 네트워크에 막힌(identity) 셀은 회선 아래 IDENTITY_MEASURE_RATE로 잰다(Q/A 32 — 최대 계단만 · 표에 'T에서는 네트워크에 막힘(계산)')
        steps = [float(over.get("rate", IDENTITY_MEASURE_RATE if net_bound(cell) else T_RATE))]
        step_s, warm_s = float(over.get("resS", RES_S)), float(over.get("resWarmS", RES_WARM_S))
        sample_every = int(over.get("sampleEvery", STALE_SAMPLE_EVERY))
    else:
        steps, warm_s, sample_every = [], 0.0, 0
        w = float(SSE_WRITE_RATE)
        step_s = float(over.get("sseWriteS", SSE_WRITE_S))
    if sorted(steps) != steps or any(not x > 0 for x in steps):
        raise SystemExit("계단은 오름차순 · 양수")
    load_s = step_s * max(1, len(steps))
    k6env = {"STAGE": stage, "CELL": cell, "REP": str(rep), "SCHEDULE": str(SCHEDULE), "SEATS": str(SEATS),
             "ACCEPT_GZIP": "1" if c["accept_gzip"] else "0", "STEPS": ",".join(f"{x:g}" for x in steps), "STEP_S": f"{step_s:g}",
             "STEP_WARM_S": f"{warm_s:g}", "W_RATE": f"{w:g}", "THINK_MIN_S": f"{THINK_S[0]:g}", "THINK_MAX_S": f"{THINK_S[1]:g}",
             "PICK_TOP_K": str(PICK_TOP_K), "RELEASE_FRAC": f"{RELEASE_FRAC:g}", "REL_MIN_S": f"{RELEASE_DELAY_S[0]:g}",
             "REL_MAX_S": f"{RELEASE_DELAY_S[1]:g}", "SAMPLE_EVERY": str(sample_every), "USER_BASE": str(USER_BASE[stage]),
             "SEED": SEED, "GRACE_S": str(GRACE_S), "REQ_TIMEOUT_S": str(K6_REQ_TIMEOUT_S),
             "TMO_EVIDENCE_MS": f"{K6_REQ_TIMEOUT_S * 1000 * TIMEOUT_EVIDENCE_FRAC:g}"}
    vus = {}
    for i, r in enumerate(steps):
        vus[f"view{i}"] = _vus(r, 1.0)   # 고정(2026-11-24) — 응답 1초 가정(넘으면 maxVUs까지 늘고 그 위는 보내지 못한 반복 = 오류율)
    vus["pick"] = _vus(w, life_pick)
    k6env["VIEW_VUS"] = ",".join(f"{vus[f'view{i}'][0]}:{vus[f'view{i}'][1]}" for i in range(len(steps)))
    k6env["PICK_VUS"] = f"{vus['pick'][0]}:{vus['pick'][1]}"
    planned = {"view": [round(r * step_s) for r in steps], "pick": round(w * load_s)}
    sse = None
    if stage == "sse":
        n = int(over.get("sseConns", int(cell[3:])))
        rate = float(over.get("sseOpenRate", SSE_OPEN_RATE))
        sse = {"conns": n, "open_rate": rate, "open_timeout_s": SSE_OPEN_TIMEOUT_S, "write_s": step_s, "settle_s": SSE_SETTLE_S, "mem_win_s": SSE_MEM_WIN_S}
        est = n / rate + step_s + SSE_SETTLE_S + 20
    else:
        est = load_s + GRACE_S
    # Q/A 41: 예열 조회 도착률 = 그 셀이 잴 부하(resource = steps[0] — 스모크 --over rate면 그 값 · sse · tfind = T)
    warm = {"rate": int(steps[0]) if stage == "resource" and float(steps[0]).is_integer() else (steps[0] if stage == "resource" else T_RATE),
            "s": float(over.get("warmupS", WARMUP["s"])), "w": WARMUP["w"]}
    cpus_s = f"{cpus:g}"
    res, res_local = dict(RES, APP_CPUS=cpus_s), dict(RES_LOCAL, APP_CPUS=cpus_s)
    return {
        "adr": "019", "stage": stage, "cell": cell, "rep": rep, "cpus": cpus, "slot": slot_of(stage, cell, cpus), "fixed": FIXED, "cell_spec": c, "push": push,
        "app_env": app_env(cell), "res": res, "res_local": res_local, "expected_config": expected_config(cell, cpus),
        "seed": {"schedules": 1, "seats": SEATS},
        "steps": steps, "step_s": step_s, "warm_s": warm_s, "w_rate": w, "load_s": load_s, "planned": planned,
        "sample_every": sample_every, "decode": {"samples": int(over.get("decodeSamples", DECODE_SAMPLES)) if stage == "resource" else 0, "repeat": DECODE_REPEAT,
                                                 "gap_s": DECODE_GAP_S},
        "judge": {"map_p99_limit_ms": MAP_P99_LIMIT_MS, "hold_p99_limit_ms": HOLD_P99_LIMIT_MS, "err_rate_max": ERR_RATE_MAX,
                  "sample_missing_max": SAMPLE_MISSING_MAX, "pc_mem_run_min_kb": PC_MEM_RUN_MIN_KB,
                  "identity_net_rate": IDENTITY_NET_RATE, "identity_measure_rate": IDENTITY_MEASURE_RATE, "t_rate": T_RATE, "d_rate": D_RATE,
                  "stats_max_gap_s": STATS_MAX_GAP_S, "pc_sample_max_gap_s": PC_SAMPLE_MAX_GAP_S, "server_sat_frac": SERVER_SAT_FRAC,
                  "send_lag_p99_max_ms": SEND_LAG_P99_MAX_MS, "k6_cpu_sat_frac": K6_CPU_SAT_FRAC,
                  "tmo_evidence_ms": K6_REQ_TIMEOUT_S * 1000 * TIMEOUT_EVIDENCE_FRAC, "hold_ttl_ms": HOLD_TTL_S * 1000, "sse_mem_win_s": SSE_MEM_WIN_S,
                  "host_other_cpu_max": HOST_OTHER_CPU_MAX, "pc_other_cpu_max": PC_OTHER_CPU_MAX, "write_ambiguous_max": WRITE_AMBIGUOUS_MAX, "warmup_drop_max": WARMUP_DROP_MAX},
        "sse": sse, "warmup": warm, "consistency_grace_s": CONSISTENCY_GRACE_S, "stats_s": STATS_S, "quiet_max_s": QUIET_MAX_S,
        "k6": {"script": "k6/ADR-019/scenarios/map19.js", "env": k6env, "est_s": round(est)},
        "order": {"seq": next((q for q, rr, cc in order(stage) if (rr, cc) == (rep, cell)), None) if stage in CAMPAIGN_STAGES else None},
        "est_s": round(est + OTHER_S + warm["s"]),
    }


def budget():
    """단계별 회차 수 · 예상 시간(재측정 · 스모크 제외) · 문제 목록. 자원 계단은 계단을 오르는 수가 결과에 달려 최소(모든 방식이 첫 계단에서 통과 → 첫 + 최대) ·
    최대(모든 계단을 다 잼)로 적는다."""
    problems, out = [], {}
    rows = order("resource")
    slots = len(rows)
    nb = [c["name"] for c in CELLS if net_bound(c["name"])]
    nb_slots = sum(1 for _, _, c in rows if c in nb)
    # 자리마다: 네트워크에 막힌 셀 = 최대 계단 1회 · 그 밖 = 최소 2(첫 계단 통과 + 최대) ~ 최대 계단 수
    lo = nb_slots + (slots - nb_slots) * min(2, len(CPU_STEPS))
    hi = nb_slots + (slots - nb_slots) * len(CPU_STEPS)
    try:
        one = render("resource", CELLS[0]["name"], 1, cpus=CPU_STEPS[0])["est_s"]
        est = sum(render("sse", c, r)["est_s"] for _, r, c in order("sse"))
        t = render("tfind", TFIND_CELL, 1)["est_s"]
    except (SystemExit, IndexError, TypeError, ValueError) as e:
        one = est = t = 0
        problems.append(f"회차 렌더 실패: {e}")
    out["resource"] = {"slots": slots, "runs_min": lo, "runs_max": hi, "est_hours_min": round(lo * one / 3600, 2), "est_hours_max": round(hi * one / 3600, 2),
                       "net_bound_cells": nb, "net_bound_slots": nb_slots, "identity_measure_rate": IDENTITY_MEASURE_RATE, "t_rate": T_RATE, "d_rate": D_RATE}
    out["sse"] = {"runs": len(order("sse")), "est_hours": round(est / 3600, 2)}
    out["tfind"] = {"runs": 1, "est_hours": round(t / 3600, 2), "note": "dry-run 도구(캠페인 밖)"}
    if len(CELLS) != 17 or len({c["name"] for c in CELLS}) != 17:
        problems.append(f"셀 수 {len(CELLS)} ≠ 17")
    if not CPU_STEPS or sorted(set(CPU_STEPS)) != CPU_STEPS or any(not (isinstance(x, int) and x > 0) for x in CPU_STEPS):
        problems.append("앱 CPU 계단은 서로 다른 양의 정수 · 오름차순")
    elif CPU_STEPS[-1] > CPU_MAX_ALLOWED:
        problems.append(f"최대 계단 {CPU_STEPS[-1]} > 허용 {CPU_MAX_ALLOWED}(.164 {HOST_THREADS}스레드 − DB {RES['DB_CPUS']} − Redis {RES['REDIS_CPUS']} − 여유 {HOST_RESERVE})")
    if not T_RATE > 0 or not W_RATE > 0:
        problems.append("목표 부하 T · W는 양수")
    elif not D_RATE >= T_RATE:
        problems.append(f"필요 부하 D {D_RATE} < 직접 재는 T {T_RATE}")
    if net_bound(TFIND_CELL) or any(net_bound(c["name"]) for c in CELLS if c["transfer"] != "identity"):
        problems.append("압축(gzip) 셀이 네트워크에 막힘으로 판정됨")
    if nb and not 0 < IDENTITY_MEASURE_RATE < IDENTITY_NET_RATE:
        problems.append(f"IDENTITY_MEASURE_RATE {IDENTITY_MEASURE_RATE}/s가 회선 한도 {IDENTITY_NET_RATE}/s 아래가 아니다(Q/A 32)")
    if not RES_S + GRACE_S < HOLD_TTL_S - 30:
        problems.append(f"자원 계단 부하 {RES_S}초 ≥ 홀드 TTL − 30초(가정 2)")
    tf_load = STEP_S * len(TFIND_STEPS)
    if not tf_load + GRACE_S < HOLD_TTL_S - 30:
        problems.append(f"T 찾기 부하 {tf_load}초 ≥ 홀드 TTL − 30초 — 측정 중 만료 배치가 좌석을 푼다(가정 2)")
    if not SSE_WRITE_S + SSE_SETTLE_S + max(SSE_STEPS) / SSE_OPEN_RATE < HOLD_TTL_S - 30:
        problems.append("SSE 회차 길이 ≥ 홀드 TTL − 30초(가정 2)")
    # 홀드 TTL(하네스 리뷰 루프 2 L1): 첫 선점 ~ k6 끝(위 검사 — 넘으면 하네스 무효) · ~ DB 덤프(+ quiet 상한 + 수집 — 과부하 회차는 넘어도 결과 ·
    # 통과 회차는 무효). 통과 회차가 덤프 전에 쓸 수 있는 quiet 시간(pass_quiet_allow_s)이 0 이하면 통과 회차도 늘 무효가 된다 = 문제
    out["hold_ttl"] = {}
    for name, load, extra in (("resource", RES_S + GRACE_S, 0), ("tfind", tf_load + GRACE_S, 0), ("sse", SSE_WRITE_S + GRACE_S, SSE_SETTLE_S)):
        collect = COLLECT_S + extra   # sse는 k6 끝 뒤 SSE_SETTLE_S를 더 기다린다
        allow = HOLD_TTL_S - load - collect
        out["hold_ttl"][name] = {"load_end_s": load, "dump_worst_s": load + QUIET_MAX_S + collect, "pass_quiet_allow_s": allow, "ttl_s": HOLD_TTL_S}
        if allow <= 0:
            problems.append(f"{name}: 부하 끝 {load}초 + 수집 {collect}초 ≥ 홀드 TTL {HOLD_TTL_S}초 — 통과 회차도 덤프 전에 홀드가 풀린다(가정 2)")
    # 회선 사용(하네스 리뷰 루프 2 L9): 네트워크에 막힌(identity) 셀 회차 = (조회 IDENTITY_MEASURE_RATE + 고르는 사용자 W) × 비압축 맵 + curl 표본(DECODE_GAP_S마다 하나)
    if nb:
        mb = (IDENTITY_MEASURE_RATE + W_RATE) * IDENTITY_BODY_MB + IDENTITY_BODY_MB / DECODE_GAP_S
        out["resource"]["identity_wire"] = {"mb_s": mb, "util_pct": mb / LINK_MB_S * 100, "link_mb_s": LINK_MB_S}
        if mb > LINK_MB_S:
            problems.append(f"identity 회차 회선 사용 {mb:.1f}MB/s > 1Gbps({LINK_MB_S:g}MB/s) — (조회 {IDENTITY_MEASURE_RATE} + W {W_RATE:g}) × {IDENTITY_BODY_MB:g}MB + curl 표본")
    if not STEP_WARM_S < STEP_S or not RES_WARM_S < RES_S:
        problems.append("판정 제외 구간 ≥ 부하 길이")
    if sorted(TFIND_STEPS) != TFIND_STEPS:
        problems.append("T 찾기 계단이 오름차순이 아니다")
    if not RELEASE_DELAY_S[1] + THINK_S[1] < STEP_S:
        problems.append("고르는 사용자 한 반복이 계단보다 길다")
    camp = out["resource"]["est_hours_max"] + out["sse"]["est_hours"]
    hold_ttl = out.pop("hold_ttl")
    return {"fixed": FIXED, "stages": out, "hold_ttl": hold_ttl, "est_hours_max": round(camp, 2),
            "est_hours_min": round(out["resource"]["est_hours_min"] + out["sse"]["est_hours"], 2), "budget_hours": BUDGET_HOURS, "problems": problems}


def main(argv):
    a = argv[1:]
    kv = dict(zip(a[1::2], a[2::2])) if a else {}
    if a[:1] == ["--fixed"]:
        print("FIXED" if FIXED else "NOT-FIXED")
        return 0 if FIXED else 1
    if a[:1] == ["--cells"]:
        print(json.dumps(CELLS, ensure_ascii=False))
        return 0
    if a[:1] == ["--ladder"]:
        print(" ".join(str(x) for x in CPU_STEPS))
        return 0
    if a[:1] == ["--net-bound"] and len(a) == 2:
        if net_bound(a[1]):
            print(net_bound_reason())
            return 0
        return 1
    if a[:1] == ["--order"] and len(a) == 2:
        print("\n".join(f"{s} {r} {c}" for s, r, c in order(a[1])))
        return 0
    if a[:1] == ["--render"]:
        if not {"--stage", "--cell", "--rep"} <= set(kv):
            print(__doc__, file=sys.stderr)
            return 2
        over = json.loads(kv["--over"]) if "--over" in kv else None
        out = render(kv["--stage"], kv["--cell"], int(kv["--rep"]), cpus=kv.get("--cpus"), over=over)
        if over:
            out["over"] = over
        print(json.dumps(out, ensure_ascii=False))
        return 0
    local = "--local" in a
    b = [x for x in a if x != "--local"]
    if b[:1] == ["--expected-config"] and len(b) in (2, 4):
        print(json.dumps(expected_config(b[1], b[3] if len(b) == 4 and b[2] == "--cpus" else None, local), ensure_ascii=False))
        return 0
    if b[:1] == ["--config-check"] and len(b) in (3, 5):
        try:
            cfg = json.loads(Path(b[2]).read_text())
        except (OSError, ValueError):
            cfg = None
        rc, out = config_check(b[1], cfg, b[4] if len(b) == 5 and b[3] == "--cpus" else None, local)
        print(json.dumps(out, ensure_ascii=False))
        return rc
    if a[:1] == ["--budget"]:
        b = budget()
        if "--json" in a:
            print(json.dumps(b, ensure_ascii=False))
        else:
            r = b["stages"]["resource"]
            print(f"resource: 자리 {r['slots']}(17방식 × {REPS}회) · 회차 {r['runs_min']}~{r['runs_max']}(앱 CPU 계단 {CPU_STEPS} — 통과하면 위를 건너뜀 · 최대 계단은 모두) · "
                  f"예상 {r['est_hours_min']}~{r['est_hours_max']}시간 · T {T_RATE}/s · D {D_RATE}/s(D 추정 필요 코어 = c(T) × D ÷ T — 선형 추정)")
            if r["net_bound_cells"]:
                print(f"  네트워크에 막힘(최대 계단 {cpu_max()}만 · 조회 {IDENTITY_MEASURE_RATE}/s로 잼 · 계단 오르기 안 함): {len(r['net_bound_cells'])}방식 × {REPS}회 = 자리 {r['net_bound_slots']} — "
                      f"{' · '.join(r['net_bound_cells'])} · {net_bound_reason()}")
            if r.get("identity_wire"):
                w = r["identity_wire"]
                print(f"  identity 회차 회선 사용률 {w['util_pct']:.1f}%({w['mb_s']:.1f}MB/s ÷ 1Gbps {w['link_mb_s']:g}MB/s — (조회 {IDENTITY_MEASURE_RATE} + W {W_RATE:g}) × "
                      f"{IDENTITY_BODY_MB:g}MB + curl 표본 {IDENTITY_BODY_MB:g}MB ÷ {DECODE_GAP_S}초)")
            for name, h in b["hold_ttl"].items():
                print(f"  홀드 TTL {h['ttl_s']}초 — {name}: 첫 선점 ~ k6 끝 ≤ {h['load_end_s']}초 · ~ 덤프 최악 {h['dump_worst_s']}초(quiet 상한 {QUIET_MAX_S} + 수집) · "
                      f"통과 회차의 부하 뒤 quiet 허용 {h['pass_quiet_allow_s']}초(넘으면 hold-ttl-dump-exceeded — 과부하 회차는 결과)")
            print(f"sse: 회차 {b['stages']['sse']['runs']} · 예상 {b['stages']['sse']['est_hours']}시간")
            print(f"tfind(dry-run 도구): 1벌 예상 {b['stages']['tfind']['est_hours']}시간")
            print(f"캠페인 합 {b['est_hours_min']}~{b['est_hours_max']}시간(재측정 · 스모크 · tfind 제외 · 상한 없음 — Q/A 17) · FIXED={b['fixed']}")
            for p in b["problems"]:
                print(f"  문제: {p}")
        return 1 if b["problems"] else 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
