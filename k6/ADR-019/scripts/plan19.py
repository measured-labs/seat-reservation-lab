#!/usr/bin/env python3
"""ADR-019 2단계 측정 계획의 단일 출처(측정 명세 docs/plans/2026-11-22/adr-019-measurement · 하네스 설계 harness-design.md · 계약 k6/ADR-019/INTERFACE.md).
셀 17방식(Q/A 14) · 단계 3(벽 찾기 wall · 공통 고정 부하 fixed · SSE sse) · 회차 순서 · 회차 렌더(앱 손잡이 · k6 환경) · 기대 설정(configprops 대조) · 시간 예산.
run19.sh · campaign19.sh · summarize19.py · stale19.py · sse19.py · selftest19.py가 이 파일을 읽는다.

    plan19.py --cells                                                 → 셀 17개 표(JSON)
    plan19.py --order <wall|fixed|sse>                                → "순번 회차 셀" 줄(campaign19.sh order.txt)
    plan19.py --render --stage <wall|fixed|sse> --cell <셀> --rep k [--fixed-rate R] [--over '<json>']   → 회차 계획 JSON(plan.json)
    plan19.py --expected-config <셀>                                  → 기대 설정 JSON(configprops 접두어 → 키 → 값)
    plan19.py --config-check <셀> <app-config.json>                   → {"reasons":[…],"detail":[…]} · exit 0 일치 · 1 불일치 · 2 판정 불가
    plan19.py --budget [--json]                                       → 단계별 회차 수 · 예상 시간 · 문제(있으면 exit 1)
    plan19.py --fixed                                                 → exit 0 = 측정 전 고정(FIXED = True) · 1 = 잠정 값(본 캠페인 거부)

**FIXED = False — 아래 수치는 잠정값이다(스모크가 돌 만한 값 — dry-run 뒤 측정 전 고정 커밋에서 고정).** 이 상태에서 run19.sh는 --smoke · --dry-run · --simulate만,
campaign19.sh는 --dry-run · --simulate만 허용한다(ADR-018 시작 조건 ⑤와 같은 방식)."""
import json
import math
import sys
from pathlib import Path

FIXED = False   # 잠정 — dry-run 뒤 측정 전 고정 커밋에서 True(M1)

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
STAGES = ("wall", "fixed", "sse")
REPS = 3

# ---- 공통 조건(M2 — 모든 셀 같다) ------------------------------------------------------------------------------------------------
SCHEDULE = 1
SEATS = 10_000                         # Q/A 3
HOLD_TTL_S = 300                       # 앱 기본 5분(가정 2 — 회차 부하 길이 < TTL)
EXPIRY_INTERVAL_S = 10
POOL = 10
TOMCAT_MAX_CONNECTIONS = 20_000
COMPRESSION_MIME = ["application/json"]
MAX_PER_USER = 2
# 자원(ADR-018 run18 RES 기준 · 앱 메모리만 4g — 사용자 Q/A 18 · 22: 캐시 때문에 2g 한도에 붙음(로컬 스모크 2,018~2,048MiB) → 모든 셀 같은 값 4g · ADR-010(2g)과 다름을 결과에 밝힘 · 세대형 ZGC 그대로)
RES = {"APP_CPUS": "4", "DB_CPUS": "4", "APP_MEM": "4g", "APP_JVM_OPTS": "-XX:+UseZGC", "APP_JVM_OPTS2": "-XX:+ZGenerational", "APP_JVM_OPTS3": "",
       "APP_JVM_OPTS4": "", "PG_CHECKPOINT_TIMEOUT": "5min", "PG_MAX_WAL_SIZE": "1GB", "PG_SHARED_BUFFERS": "128MB", "PG_TMPFS_SIZE": "12g", "DB_MEM": "14g",
       "REDIS_CPUS": "1", "REDIS_MEM": "1g"}
# 로컬 검증(run19.sh --local) 전용 — PC 메모리를 덜 잡는다(측정에는 쓰지 않는다)
RES_LOCAL = dict(RES, PG_TMPFS_SIZE="2g", DB_MEM="4g")

# ---- 부하 값(잠정 — dry-run 뒤 고정) --------------------------------------------------------------------------------------------
WALL_STEPS = [50, 100, 200, 400, 800, 1200, 1600, 2000]   # 잠정 — 조회 도착률 계단(/s · 오름차순)
STEP_S = 30                            # 잠정 — 계단 길이(초)
STEP_WARM_S = 10                       # 잠정 — 계단 앞 몇 초는 판정 표본에서 뺀다
W_RATE = 10                            # 잠정 — 고르는 사용자 도착률(/s · 모든 단계 같음)
THINK_S = (0.0, 2.0)                   # Q/A 5 — 생각 시간 ~ U[0, 2]초(시드로 결정적)
PICK_TOP_K = 20                        # 잠정 — 고르는 사용자는 맵에서 빈자리로 본 좌석 중 좌석 번호 앞쪽 K개(인기 구역) 가운데 하나를 고른다
RELEASE_FRAC = 0.5                     # 잠정 — 선점 성공 뒤 해제하는 비율(나머지는 그대로 둔다)
RELEASE_DELAY_S = (1.0, 3.0)           # 잠정 — 해제까지 ~ U초
MAP_P99_LIMIT_MS = 500.0               # 잠정 — 계단 판정: 조회 p99 상한
HOLD_P99_FACTOR = 3.0                  # 잠정 — 계단 판정: 선점 p99 ≤ 베이스라인(같은 회차 첫 계단) × 배율
HOLD_P99_FLOOR_MS = 20.0               # 잠정 — 베이스라인이 이보다 작으면 이 값을 베이스라인으로(표본 적은 첫 계단의 잡음 하한)
ERR_RATE_MAX = 0.01                    # 잠정 — 계단 판정: (5xx + 연결 실패 + 보내지 못한 반복) ÷ 계획 요청 상한
FIXED_S = 120                          # 잠정 — 공통 고정 부하 길이(초)
FIXED_WARM_S = 10                      # 잠정 — 고정 부하 앞 몇 초는 판정 표본에서 뺀다
FIXED_RULE_FRAC = 0.8                  # 잠정 — 고정 조회 도착률 = 셀별 한계(3회 중앙값)의 최솟값 × 이 비율
FIXED_RULE_ROUND = 10                  # 잠정 — 위 값을 이 배수로 내림
STALE_SAMPLE_EVERY = 20                # 잠정 — 화면 나이 표본률: 보는 사용자 응답 N개마다 1개(반복 번호 mod N == 0 — 결정적)
STALE_AHEAD_TOL_MS = 1000.0            # 잠정 — 표본이 쓰기 응답보다 앞서 바뀐 값을 보인 경우(쓰기 응답 시각 > 커밋) 이만큼은 '앞섬'으로 허용(늦음으로 세지 않음)
SAMPLE_MISSING_MAX = 0.05              # 잠정 — 표본 누락 비율 상한(계획 표본 대비) — 넘으면 하네스 무효
DECODE_SAMPLES = 5                     # 잠정 — 셀마다 저장하는 실제 응답 바이트 수(고정 부하 중 · curl 원본)
DECODE_REPEAT = 50                     # 잠정 — decode19.py 반복 측정 횟수(표본마다)
SSE_STEPS = [500, 1000, 2000]          # Q/A 7 — 연결 계단
SSE_OPEN_RATE = 50                     # 잠정 — 초당 여는 연결 수
SSE_OPEN_TIMEOUT_S = 120               # 잠정 — 모든 연결의 첫 맵을 기다리는 상한(넘으면 sse-open-timeout)
SSE_WRITE_RATE = 2                     # 잠정 — SSE 회차의 저속 쓰기 도착률(/s · 고르는 사용자와 같은 흐름)
SSE_WRITE_S = 60                       # 잠정 — 저속 쓰기 길이(초)
SSE_SETTLE_S = 5                       # 잠정 — 쓰기 끝 뒤 마지막 change를 기다리는 시간
SSE_MISS_MAX = 0.05                    # 잠정 — 받지 못한 변경 비율 상한(넘으면 하네스 무효 — 합쳐진 변경은 제외)
WARMUP = {"rate": 50, "s": 20, "w": 5}  # 잠정 — 예열(시드 전 · 조회 50/s · 쓰기 5/s · 20초)
PC_MEM_RUN_MIN_KB = 4 * 1024 * 1024    # ADR-014 plan14 그대로
CONSISTENCY_GRACE_S = 20               # /internal/consistency?graceSeconds — 배치 주기 × 2
STATS_S = 1                            # docker stats 표본 주기(초 — 설계 §3)
# 판정 규칙(Q/A 10 — 잠정 · 결과를 본 뒤 바꾸지 않는다)
DECIDE_FALSE_HOLD_PP = 2.0             # 잠정 — 헛선점 비율이 같은 전송 형태의 none 대비 +X%p 안
DECIDE_HOLD_P99_FACTOR = 1.5           # 잠정 — 선점 p99가 같은 전송 형태의 none 대비 배율 안
DECIDE_DB_CPU_TIE = 0.05               # 잠정 — DB CPU(코어) 차가 이 안이면 동률 → 한계 처리량이 높은 쪽

# ---- 하네스 상수 -----------------------------------------------------------------------------------------------------------------
USER_BASE = {"warmup": 9_000_000, "wall": 1_000_000, "fixed": 3_000_000, "sse": 5_000_000}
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


def sse_cell(n):
    return f"sse{n}"


def cells_of(stage):
    return [sse_cell(n) for n in SSE_STEPS] if stage == "sse" else [c["name"] for c in CELLS]


def reps_of(stage):
    return 1 if stage == "sse" else REPS


def order(stage):
    """단계의 회차 순서 [(순번, 회차, 셀)] — 회차 우선(rep 1 → 3) · 회차 r은 셀 목록을 (r − 1) × ORDER_ROT칸 회전. SSE는 연결 계단 오름차순 1회씩."""
    if stage not in STAGES:
        raise SystemExit(f"단계 {stage}")
    rows, seq = [], 0
    for r in range(1, reps_of(stage) + 1):
        names = cells_of(stage)
        k = ((r - 1) * ORDER_ROT) % len(names)
        for c in names[k:] + names[:k]:
            seq += 1
            rows.append((seq, r, c))
    return rows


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


def expected_config(cell):
    c, push = base_of(cell)
    return {
        "seat.seat-map": {"mode": c["mode"].upper(), "ttl": f"PT{c['ttl_s']}S", "cacheForm": c["cache_form"].upper(),
                          "bytesEncoding": c["bytes_encoding"].upper(), "push.enabled": push},
        "server": {"compression.enabled": c["compression"], "compression.mimeTypes": COMPRESSION_MIME,
                   "tomcat.maxConnections": TOMCAT_MAX_CONNECTIONS},
        "seat.hold": {"expiryMode": "SWEEP", "ttl": f"PT{HOLD_TTL_S // 60}M" if HOLD_TTL_S % 60 == 0 else f"PT{HOLD_TTL_S}S",
                      "maxPerUser": MAX_PER_USER, "strategy": "PESSIMISTIC_NOWAIT"},
        "spring.datasource.hikari": {"maximumPoolSize": POOL},
    }


def _get(props, prefix, dotted):
    for b in props:
        if b.get("prefix") == prefix:
            cur = b.get("properties")
            for part in dotted.split("."):
                cur = cur.get(part) if isinstance(cur, dict) else None
            return cur
    return None


def config_check(cell, cfg):
    """app-config.json(dict — configprops) ↔ 기대 설정. 사유 cond-config-mismatch(값 다름) · cond-config-missing(파일 없음 · 깨짐)."""
    try:
        want = expected_config(cell)
    except SystemExit as e:
        return 2, {"reasons": ["cond-config-missing"], "detail": [str(e)]}
    if not isinstance(cfg, dict) or not isinstance(cfg.get("configprops"), list):
        return 2, {"reasons": ["cond-config-missing"], "detail": ["app-config.json 없음·깨짐"]}
    props, detail, notes = cfg["configprops"], [], []
    for prefix, kv in want.items():
        for key, w in kv.items():
            got = _get(props, prefix, key)
            if got is None and prefix == "server" and key.startswith("compression."):
                # Spring Boot 3.5 configprops의 server 빈은 compression을 드러내지 않는다(로컬 스모크 실측) — 아래 행동 대조(encoding_probe)가 실효 값이다
                notes.append(f"{prefix}.{key}: configprops에 없음 — 응답 압축은 encoding_probe로 대조")
                continue
            ok = (got is w) if isinstance(w, bool) or isinstance(got, bool) else (list(got) == list(w) if isinstance(w, list) and isinstance(got, list) else got == w)
            if not ok:
                detail.append(f"{prefix}.{key}: 기대 {w!r} · 실제 {got!r}")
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


OVER_KEYS = {"steps", "stepS", "stepWarmS", "w", "fixedS", "fixedWarmS", "sampleEvery", "sseConns", "sseWriteS", "sseOpenRate", "decodeSamples", "warmupS"}


def render(stage, cell, rep, fixed_rate=None, over=None):
    over = dict(over or {})
    if set(over) - OVER_KEYS:
        raise SystemExit(f"--over 키는 {sorted(OVER_KEYS)}만")
    if stage not in STAGES or cell not in cells_of(stage) or rep not in range(1, reps_of(stage) + 1):
        raise SystemExit(f"단계 {stage} · 셀 {cell} · 회차 {rep}")
    c, push = base_of(cell)
    w = float(over.get("w", W_RATE))
    life_pick = THINK_S[1] + RELEASE_DELAY_S[1] + 3
    if stage == "wall":
        steps = [float(x) for x in over.get("steps", WALL_STEPS)]
        step_s, warm_s = float(over.get("stepS", STEP_S)), float(over.get("stepWarmS", STEP_WARM_S))
        sample_every = 0
    elif stage == "fixed":
        if fixed_rate is None or not float(fixed_rate) > 0:
            raise SystemExit("fixed 단계는 --fixed-rate(> 0 — 벽 찾기 결과의 규칙 · summarize19.py --fixed-rate)가 필요하다")
        steps = [float(fixed_rate)]
        step_s, warm_s = float(over.get("fixedS", FIXED_S)), float(over.get("fixedWarmS", FIXED_WARM_S))
        sample_every = int(over.get("sampleEvery", STALE_SAMPLE_EVERY))
    else:
        steps, warm_s, sample_every = [], 0.0, 0
        w = float(SSE_WRITE_RATE)
        step_s = float(over.get("sseWriteS", SSE_WRITE_S))
    if sorted(steps) != steps:
        raise SystemExit("계단은 오름차순")
    load_s = step_s * max(1, len(steps))
    k6env = {"STAGE": stage, "CELL": cell, "REP": str(rep), "SCHEDULE": str(SCHEDULE), "SEATS": str(SEATS),
             "ACCEPT_GZIP": "1" if c["accept_gzip"] else "0", "STEPS": ",".join(f"{x:g}" for x in steps), "STEP_S": f"{step_s:g}",
             "STEP_WARM_S": f"{warm_s:g}", "W_RATE": f"{w:g}", "THINK_MIN_S": f"{THINK_S[0]:g}", "THINK_MAX_S": f"{THINK_S[1]:g}",
             "PICK_TOP_K": str(PICK_TOP_K), "RELEASE_FRAC": f"{RELEASE_FRAC:g}", "REL_MIN_S": f"{RELEASE_DELAY_S[0]:g}",
             "REL_MAX_S": f"{RELEASE_DELAY_S[1]:g}", "SAMPLE_EVERY": str(sample_every), "USER_BASE": str(USER_BASE[stage]),
             "SEED": SEED, "GRACE_S": str(GRACE_S)}
    vus = {}
    for i, r in enumerate(steps):
        vus[f"view{i}"] = _vus(r, 1.0)   # 잠정 — 응답 1초 가정(넘으면 maxVUs까지 늘고 그 위는 보내지 못한 반복 = 오류율)
    vus["pick"] = _vus(w, life_pick)
    k6env["VIEW_VUS"] = ",".join(f"{vus[f'view{i}'][0]}:{vus[f'view{i}'][1]}" for i in range(len(steps)))
    k6env["PICK_VUS"] = f"{vus['pick'][0]}:{vus['pick'][1]}"
    planned = {"view": [round(r * step_s) for r in steps], "pick": round(w * load_s)}
    sse = None
    if stage == "sse":
        n = int(over.get("sseConns", int(cell[3:])))
        rate = float(over.get("sseOpenRate", SSE_OPEN_RATE))
        sse = {"conns": n, "open_rate": rate, "open_timeout_s": SSE_OPEN_TIMEOUT_S, "write_s": step_s, "settle_s": SSE_SETTLE_S, "miss_max": SSE_MISS_MAX}
        est = n / rate + step_s + SSE_SETTLE_S + 20
    else:
        est = load_s + GRACE_S
    warm = {"rate": WARMUP["rate"], "s": float(over.get("warmupS", WARMUP["s"])), "w": WARMUP["w"]}
    return {
        "adr": "019", "stage": stage, "cell": cell, "rep": rep, "fixed": FIXED, "cell_spec": c, "push": push,
        "app_env": app_env(cell), "res": RES, "res_local": RES_LOCAL, "expected_config": expected_config(cell),
        "seed": {"schedules": 1, "seats": SEATS},
        "steps": steps, "step_s": step_s, "warm_s": warm_s, "w_rate": w, "load_s": load_s, "planned": planned,
        "sample_every": sample_every, "decode": {"samples": int(over.get("decodeSamples", DECODE_SAMPLES)) if stage == "fixed" else 0, "repeat": DECODE_REPEAT},
        "judge": {"map_p99_limit_ms": MAP_P99_LIMIT_MS, "hold_p99_factor": HOLD_P99_FACTOR, "hold_p99_floor_ms": HOLD_P99_FLOOR_MS,
                  "err_rate_max": ERR_RATE_MAX, "sample_missing_max": SAMPLE_MISSING_MAX, "stale_ahead_tol_ms": STALE_AHEAD_TOL_MS,
                  "pc_mem_run_min_kb": PC_MEM_RUN_MIN_KB},
        "sse": sse, "warmup": warm, "consistency_grace_s": CONSISTENCY_GRACE_S, "stats_s": STATS_S,
        "k6": {"script": "k6/ADR-019/scenarios/map19.js", "env": k6env, "est_s": round(est)},
        "order": {"seq": next((q for q, rr, cc in order(stage) if (rr, cc) == (rep, cell)), None)},
        "est_s": round(est + OTHER_S + warm["s"]),
    }


def fixed_rate_rule(limits_by_cell):
    """공통 고정 부하의 조회 도착률 = (셀별 한계 — 3회 중앙값)의 최솟값 × FIXED_RULE_FRAC을 FIXED_RULE_ROUND 배수로 내림. 한계가 0이거나 셀이 빠지면 None."""
    names = [c["name"] for c in CELLS]
    if any(limits_by_cell.get(n) is None for n in names):
        return None
    m = min(limits_by_cell[n] for n in names)
    r = math.floor(m * FIXED_RULE_FRAC / FIXED_RULE_ROUND) * FIXED_RULE_ROUND
    return r if r > 0 else None


def budget(fixed_rate_guess=None):
    """단계별 회차 수 · 예상 시간(재측정 · 스모크 제외) · 문제 목록."""
    problems, out = [], {}
    fr = fixed_rate_guess or WALL_STEPS[0]
    for st in STAGES:
        rows = order(st)
        est = sum(render(st, c, r, fixed_rate=fr if st == "fixed" else None)["est_s"] for _, r, c in rows)
        out[st] = {"runs": len(rows), "est_hours": round(est / 3600, 2)}
    if len(CELLS) != 17 or len({c["name"] for c in CELLS}) != 17:
        problems.append(f"셀 수 {len(CELLS)} ≠ 17")
    wall_load = STEP_S * len(WALL_STEPS)
    if not wall_load + GRACE_S < HOLD_TTL_S - 30:
        problems.append(f"벽 찾기 부하 {wall_load}초 ≥ 홀드 TTL − 30초 — 측정 중 만료 배치가 좌석을 푼다(가정 2)")
    if not FIXED_S + GRACE_S < HOLD_TTL_S - 30:
        problems.append(f"고정 부하 {FIXED_S}초 ≥ 홀드 TTL − 30초(가정 2)")
    if not SSE_WRITE_S + SSE_SETTLE_S + max(SSE_STEPS) / SSE_OPEN_RATE < HOLD_TTL_S - 30:
        problems.append("SSE 회차 길이 ≥ 홀드 TTL − 30초(가정 2)")
    if not STEP_WARM_S < STEP_S or not FIXED_WARM_S < FIXED_S:
        problems.append("판정 제외 구간 ≥ 계단 길이")
    if sorted(WALL_STEPS) != WALL_STEPS:
        problems.append("벽 찾기 계단이 오름차순이 아니다")
    if not RELEASE_DELAY_S[1] + THINK_S[1] < STEP_S:
        problems.append("고르는 사용자 한 반복이 계단보다 길다")
    total = sum(v["est_hours"] for v in out.values())
    return {"fixed": FIXED, "stages": out, "est_hours": round(total, 2), "budget_hours": BUDGET_HOURS, "problems": problems}


def main(argv):
    a = argv[1:]
    if a[:1] == ["--fixed"]:
        print("FIXED" if FIXED else "NOT-FIXED")
        return 0 if FIXED else 1
    if a[:1] == ["--cells"]:
        print(json.dumps(CELLS, ensure_ascii=False))
        return 0
    if a[:1] == ["--order"] and len(a) == 2:
        print("\n".join(f"{s} {r} {c}" for s, r, c in order(a[1])))
        return 0
    if a[:1] == ["--render"]:
        kv = dict(zip(a[1::2], a[2::2]))
        if not {"--stage", "--cell", "--rep"} <= set(kv):
            print(__doc__, file=sys.stderr)
            return 2
        over = json.loads(kv["--over"]) if "--over" in kv else None
        out = render(kv["--stage"], kv["--cell"], int(kv["--rep"]), fixed_rate=kv.get("--fixed-rate"), over=over)
        if over:
            out["over"] = over
        print(json.dumps(out, ensure_ascii=False))
        return 0
    if a[:1] == ["--expected-config"] and len(a) == 2:
        print(json.dumps(expected_config(a[1]), ensure_ascii=False))
        return 0
    if a[:1] == ["--config-check"] and len(a) == 3:
        try:
            cfg = json.loads(Path(a[2]).read_text())
        except (OSError, ValueError):
            cfg = None
        rc, out = config_check(a[1], cfg)
        print(json.dumps(out, ensure_ascii=False))
        return rc
    if a[:1] == ["--budget"]:
        b = budget()
        if "--json" in a:
            print(json.dumps(b, ensure_ascii=False))
        else:
            for st, v in b["stages"].items():
                print(f"{st}: 회차 {v['runs']} · 예상 {v['est_hours']}시간")
            print(f"합 {b['est_hours']}시간(재측정 · 스모크 제외 · 상한 없음 — Q/A 17) · FIXED={b['fixed']}")
            for p in b["problems"]:
                print(f"  문제: {p}")
        return 1 if b["problems"] else 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
