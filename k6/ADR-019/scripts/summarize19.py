#!/usr/bin/env python3
"""ADR-019 회차 · 캠페인 판정(하네스 설계 §4~§6(재합의 3) · 재합의 4(Q/A 30 · 31) · 계약 INTERFACE.md §4 · §8 · §9). 판정 값의 출처는 plan19.py(plan.json judge)다.

    summarize19.py --rep <회차 폴더>               → <회차>/summary19.json · 마지막 줄 = status(ok · invalid:<사유,…> · defect:<사유>)
    summarize19.py --campaign <단계 폴더>          → <단계>/campaign19.json(resource = 방식별 c(T) · D 추정 필요 코어 · 계단 표 · 최대 계단 비교 · Q/A 31 판정 · 자원 배수 /
                                                     sse = 연결 계단 표) · 사람이 읽는 표 출력
    summarize19.py --plan-check <회차 폴더> <단계> <셀> <rep> [cpus]  → exit 0 = 회차 plan.json · meta.json이 고정 계획과 같음 · 1 = 다름(plan-mismatch — 사유 줄)
    summarize19.py --next <resource 단계 폴더> <회차> <셀>  → 'run <c> <시도>'(다음에 잴 앱 CPU 계단 · 시도 번호) | 'done …'(그 자리 끝 — stuck:<무효로 남은 계단> ·
                                                     skipped:<통과한 계단 위라 측정 안 함> · net_bound:<네트워크에 막혀 재지 않는 계단>)
    summarize19.py --tfind <tfind 회차 폴더>       → T 후보(기준을 겨우 지키는 조회 도착률 — 정수 한 줄) · 못 정하면 exit 1
    summarize19.py --snap <BASE_URL> [지표 …]      → 앱 지표 스냅숏 JSON 한 줄(seat.seatmap.* · JVM 힙 · GC · 프로세스 CPU · JIT 컴파일 시간 · _failed = 조회 실패 지표) · 실패면 exit 1

무효 분류(M4 · ADR-018 규칙): 환경(env — 재측정) = k6-conn-error · pc-mem-low · pc-link-down · k6-send-lag · k6-cpu-saturated · sse-conn-error · host-busy · host-unreadable ·
하네스(harness — 재측정) = 그 밖의 무효 사유 ·
결함(defect — 재측정하지 않음 · 멈추고 보고) = 정합성 위반(M3). 자원 계단 회차의 '기준 어김'(pass = false)은 무효가 아니라 결과다."""
import gzip
import json
import math
import re
import statistics
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import plan19  # noqa: E402
from stale19 import READ_ERRORS, ArtifactCorrupt, false_hold, last_writes, load_rows, pct, stale, write_events  # noqa: E402

ENV_REASONS = {"k6-conn-error", "pc-mem-low", "pc-link-down", "k6-send-lag", "k6-cpu-saturated", "sse-conn-error", "host-busy", "host-unreadable", "pc-busy"}
RETRY_PER_KIND = 2   # 자리마다 환경 2번 · 하네스 2번(따로) 재측정 — campaign19.sh와 같은 규칙


CLIENT_SUM_NOTE = "각 분위수의 합(상한 근사) — 전송 p99와 해제+파싱 p99를 따로 재서 더함 · 합산 시간의 p99가 아님(큰 값이 다른 요청에 있으면 합의 p99가 더 클 수도 있다)"


def kind_of(status):
    """status 문자열 → valid · env · harness · defect(campaign19.sh kind_of와 같은 규칙). 환경 사유가 하나라도 있으면 env(다른 사유와 섞여도)."""
    if not status:
        return "harness"
    if status.startswith("defect:"):
        return "defect"
    if not status.startswith("invalid:"):
        return "valid"
    rs = status[len("invalid:"):].split(",")
    return "env" if any(r in ENV_REASONS for r in rs) else "harness"


def _read(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return default


# 요약기가 판정 · 보고에 읽는 JSON 산출물(회차 폴더 기준 — 관측 전용 snap-jit-*는 뺀다: 깨지면 jit 결측 표시만). 있는데 못 읽으면(잘림 · 깨진 JSON · UTF-8 아님)
# 하네스 무효 artifact-corrupt:<파일>(하네스 리뷰 루프 6 codex 2 — 없음 · 손상을 가른다 · 그 파일의 '…-missing' 사유도 함께 남는다)
JSON_ARTIFACTS = ("k6-summary.json", "app-config.json", "k6-window.json", "meta.json", "pc-link.json", "db-dump.json", "consistency.json",
                  "snap-before.json", "snap-after.json", "warmup/k6-summary.json", "decode.json", "sse-opened.json", "sse-window.json", "snap-opened.json")
_BAD = object()


def corrupt_json(d):
    """회차 폴더 → 있는데 JSON으로 못 읽는 판정 산출물 이름 목록(JSON_ARTIFACTS 순)."""
    return [n for n in JSON_ARTIFACTS if (Path(d) / n).exists() and _read(Path(d) / n, _BAD) is _BAD]


def _jsonl(p):
    out = []
    try:
        for line in Path(p).read_text().splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    except OSError:
        pass
    return out


# ---- k6 요약 → 계단 표 -------------------------------------------------------------------------------------------------------------
def _mv(summary, name, field):
    m = (summary or {}).get("metrics", {}).get(name)
    if not m:
        return None
    v = m.get("values", m)
    return v.get(field)


def _failed(s):
    """요청 실패 = 상태 0(연결 실패 · 시간 초과) 또는 5xx."""
    return s == 0 or (isinstance(s, (int, float)) and s >= 500)


def _fin(x):
    return None if x is not None and math.isinf(x) else x


def k6_steps(summary, plan, rows):
    """계단마다 {rate, planned, iterations, dropped, n, ok, s5, conn, oth, judged, gzip, view_p50 · p99 · ttfb_p99(ms · 판정 표본) · cl_p50 · data_received ·
    hold_n · hold_fail · hold_p50 · hold_p99(· hold_p99_inf) · hold_p99_ok · hold_required · pick_n · pick_s5 · pick_conn · pick_dropped}. resource 회차는 계단 하나(T).
    선점(하네스 리뷰 K1): 계단 앞 warm 뒤에 보낸(el) h 행 — 201 · 409는 응답 시간 · 실패(상태 0 · 5xx)는 무한대로 p99에 넣는다(값이 무한대면 hold_p99 = None · hold_p99_inf).
    hold_p99_ok = 성공 응답(201 · 409)만의 p99(연결 실패의 원인 판정용 — 서버가 느렸나). 고르는 사용자 요청 = 그 계단의 m · h · r 행 + 보내지 못한 반복
    (k6 요약은 고르는 사용자의 보내지 못한 반복을 계단별로 나누지 않는다 — 마지막 계단에 넣는다. ponytail: resource는 계단 하나라 정확 · tfind(dry-run 도구)만 근사)."""
    out = []
    step_ms, warm_ms = plan["step_s"] * 1000, plan["warm_s"] * 1000
    pick_drop = _mv(summary, "dropped_iterations{scenario:pick}", "count") or 0
    last = len(plan["steps"]) - 1
    tmo = plan["judge"].get("tmo_evidence_ms", plan19.K6_REQ_TIMEOUT_S * 1000 * plan19.TIMEOUT_EVIDENCE_FRAC)
    for i, r in enumerate(plan["steps"]):
        g = lambda n, f="count": _mv(summary, n, f)  # noqa: E731
        hrows = [x for x in rows if x.get("k") == "h" and x.get("st") == i and x.get("el") is not None and (x["el"] - i * step_ms) >= warm_ms]
        ok_ms = [x["ms"] for x in hrows if x.get("s") in (201, 409)]
        nfail = sum(1 for x in hrows if _failed(x.get("s")))
        hs = ok_ms + [math.inf] * nfail
        prow = [x for x in rows if x.get("k") in ("m", "h", "r") and x.get("st") == i]
        pd = pick_drop if i == last else 0
        p99 = pct(hs, 99)
        out.append({"step": i, "rate": r, "planned": plan["planned"]["view"][i],
                    "iterations": g(f"iterations{{scenario:view{i}}}") or 0, "dropped": g(f"dropped_iterations{{scenario:view{i}}}") or 0,
                    "n": g(f"view_n_{i}") or 0, "ok": g(f"view_ok_{i}") or 0, "s5": g(f"view_5xx_{i}") or 0, "conn": g(f"view_conn_{i}") or 0,
                    "oth": g(f"view_oth_{i}") or 0, "judged": g(f"view_judged_{i}") or 0, "gzip": g(f"view_gzip_{i}") or 0,
                    "view_p50": g(f"view_ms_{i}", "p(50)"), "view_p99": g(f"view_ms_{i}", "p(99)"), "ttfb_p99": g(f"view_ttfb_{i}", "p(99)"),
                    "cl_p50": g(f"view_cl_{i}", "p(50)"), "data_received": g(f"data_received{{scenario:view{i}}}"),
                    "hold_n": len(hs), "hold_fail": nfail, "hold_p50": _fin(pct(hs, 50)), "hold_p99": _fin(p99), "hold_p99_inf": p99 is not None and math.isinf(p99),
                    "hold_p99_ok": pct(ok_ms, 99), "hold_required": bool(plan["planned"]["pick"]),
                    "pick_n": len(prow) + pd, "pick_s5": sum(1 for x in prow if isinstance(x.get("s"), (int, float)) and x["s"] >= 500),
                    "pick_conn": sum(1 for x in prow if x.get("s") == 0), "pick_dropped": pd,
                    # 시간 초과 상태 0(조회 = k6 view_tmo_<i> · 고르는 사용자 = 행의 t1 − t0 ≥ tmo) — 서버 쪽 근거(메인 판정)
                    "conn_tmo": (g(f"view_tmo_{i}") or 0) + sum(1 for x in prow if x.get("s") == 0 and x.get("t0") is not None and x.get("t1") is not None
                                                                and x["t1"] - x["t0"] >= tmo)})
    return out


def judge_step(s, judge):
    """계단(또는 resource 회차의 부하 하나) 판정(Q/A 9 — 값은 plan19): 조회 p99 ≤ MAP_P99_LIMIT_MS · 선점 p99 ≤ HOLD_P99_LIMIT_MS(실패한 선점 = 무한대) ·
    오류율 ≤ ERR_RATE_MAX. 오류율(하네스 리뷰 K1) = (조회 5xx + 연결 실패 + 보내지 못한 반복 + 고르는 사용자 요청의 5xx + 상태 0 + 보내지 못한 반복)
    ÷ (계획 조회 수 + 고르는 사용자 요청 수). 판정 표본 없음 = 어김(no-sample) · 판정 구간 선점 표본 0 = 어김(no-hold-sample — 고르는 사용자가 있는 회차).
    → (어긴 이유 목록, 오류율)."""
    why = []
    if s.get("view_p99") is None:
        why.append("no-sample")
    elif s["view_p99"] > judge["map_p99_limit_ms"]:
        why.append("map-p99")
    if s.get("hold_p99_inf") or (s.get("hold_p99") is not None and s["hold_p99"] > judge["hold_p99_limit_ms"]):
        why.append("hold-p99")
    if s.get("hold_required") and not s.get("hold_n"):
        why.append("no-hold-sample")
    denom = (s.get("planned") or 0) + s.get("pick_n", 0)
    errs = s.get("s5", 0) + s.get("conn", 0) + s.get("dropped", 0) + s.get("pick_s5", 0) + s.get("pick_conn", 0) + s.get("pick_dropped", 0)
    err = errs / denom if denom else 1.0
    if err > judge["err_rate_max"]:
        why.append("errors")
    return why, err


def ladder_verdict(steps, judge):
    """계단마다 judge_step. 한계 = 처음 어긴 계단 바로 아래 계단의 도착률(첫 계단부터 어기면 0 · 다 지키면 마지막 계단) — T 찾기의 T 후보."""
    out, first_fail = [], None
    for s in steps:
        why, err = judge_step(s, judge)
        out.append({**s, "err_rate": err, "pass": not why, "why": why})
        if why and first_fail is None:
            first_fail = s["step"]
    if first_fail is None:
        limit = steps[-1]["rate"] if steps else None
    else:
        limit = steps[first_fail - 1]["rate"] if first_fail > 0 else 0
    return {"steps": out, "first_fail": first_fail, "limit": limit}


def conn_error_env(stage, verdict_steps, first_fail, judge=None, app_cpu=None, cpus=None):
    """연결 실패(조회 + 고르는 사용자 상태 0)가 환경 무효인가 — SSE는 연결 실패 하나라도. resource · tfind는 (처음 어긴 계단까지 중) 연결 실패가 있는 계단마다
    서버 쪽 근거가 있으면 결과(오류율로 센다) · 없으면 환경 무효:
      · 시간 초과 상태 0(걸린 시간 ≥ TIMEOUT_EVIDENCE_FRAC × K6_REQ_TIMEOUT_S — conn_tmo > 0)이 있음(모든 계단 · 조회 · 고르는 사용자) ·
      · 서버 쪽 근거 = 성공 응답이 느림(조회 p99 > 상한 · 성공한 선점 p99 > 상한 — judge가 없으면 why의 map-p99 · hold-p99) ·
      · 판정 표본 0(no-sample — 조회가 모두 실패)이면 그 판정 구간 앱 CPU 평균 ≥ SERVER_SAT_FRAC × c(하네스 리뷰 K10 — 서버 과부하와 PC 쪽 장애를 가르는 근거).
    app_cpu = 계단마다 판정 구간 앱 CPU 평균(코어) 목록 · cpus = 앱 CPU 계단 c."""
    if stage == "sse":
        return any(s.get("conn", 0) + s.get("pick_conn", 0) > 0 for s in verdict_steps)
    last = first_fail if first_fail is not None else len(verdict_steps) - 1
    for i, s in enumerate(verdict_steps[:last + 1]):
        if s.get("conn", 0) + s.get("pick_conn", 0) == 0:
            continue
        why = set(s.get("why", []))
        hold_ok = s.get("hold_p99_ok", s.get("hold_p99"))
        slow = "map-p99" in why or (hold_ok is not None and hold_ok > judge["hold_p99_limit_ms"] if judge else "hold-p99" in why)
        if slow or s.get("conn_tmo", 0) > 0:   # 시간 초과 상태 0 = 서버가 답하지 않음(서버 쪽 근거 — 모든 계단 · 메인 판정)
            continue
        if s.get("view_p99") is None:
            cpu = app_cpu[i] if app_cpu and i < len(app_cpu) else None
            frac = (judge or {}).get("server_sat_frac")
            if cpu is not None and cpus and frac is not None and cpu >= frac * float(cpus):
                continue
        return True
    return False


# ---- 자원 표본 --------------------------------------------------------------------------------------------------------------------
_UNIT = {"B": 1, "KiB": 1024, "MiB": 1024 ** 2, "GiB": 1024 ** 3, "TiB": 1024 ** 4, "kB": 1000, "MB": 1000 ** 2, "GB": 1000 ** 3}


def _mem(s):
    m = re.match(r"\s*([\d.]+)\s*([A-Za-z]+)", s or "")
    return float(m.group(1)) * _UNIT.get(m.group(2), 1) if m else None


def stats_rows(lines):
    """timeline-stats.jsonl 줄 {t_ms, Name, CPUPerc, MemUsage …} → [(t_ms, 역할 app|db|redis, cpu 코어, mem 바이트)]."""
    out = []
    for x in lines:
        name = x.get("Name", "")
        role = next((r for r in ("app", "db", "redis") if name.endswith(f"-{r}-1")), None)
        try:
            cpu = float(str(x.get("CPUPerc", "")).rstrip("%")) / 100
        except ValueError:
            cpu = None
        if role and x.get("t_ms") is not None:
            out.append((x["t_ms"], role, cpu, _mem(str(x.get("MemUsage", "")).split("/")[0])))
    return out


def window_stats(rows, t0, t1):
    """[t0, t1] 안 역할별 CPU 평균(코어) · 메모리 최대(MiB) · 표본 수."""
    out = {}
    for role in ("app", "db", "redis"):
        xs = [r for r in rows if r[1] == role and t0 <= r[0] <= t1]
        cpus = [r[2] for r in xs if r[2] is not None]
        mems = [r[3] for r in xs if r[3] is not None]
        out[role] = {"n": len(xs), "n_cpu": len(cpus), "n_mem": len(mems), "cpu_mean": statistics.fmean(cpus) if cpus else None,
                     "mem_max_mib": max(mems) / 2 ** 20 if mems else None, "mem_p50_mib": statistics.median(mems) / 2 ** 20 if mems else None}
    return out


def _gap(ts, a, b):
    """[a, b] 안 표본 시각 → (표본 수, 최대 간격 ms — 구간 앞뒤 끝 포함 · 표본 0이면 None)."""
    xs = sorted(t for t in ts if a <= t <= b)
    if not xs:
        return 0, None
    pts = [a] + xs + [b]
    return len(xs), max(y - x for x, y in zip(pts, pts[1:]))


def _pc_ms(t):
    try:
        from datetime import datetime
        return datetime.fromisoformat(str(t)).timestamp() * 1000
    except (TypeError, ValueError):
        return None


def coverage(srows, client, windows, k6win, judge):
    """표본 덮개(하네스 리뷰 K4): 판정 구간마다 app · db · redis docker stats와 부하 창 PC 표본의 수 · 최대 간격(앞뒤 끝 포함).
    표본 = **파싱 가능한 CPU · 메모리 값을 가진 행**(하네스 리뷰 루프 2 L4 — docker stats CPUPerc · MemUsage가 '--'인 행 · PC의 k6_pcpu · mem_avail_kb가 없는 행은
    시각만 있어 판정 근거가 아니다).
    → ({stats: [{app|db|redis: {n, max_gap_ms}}], pc: {n, max_gap_ms}}, 사유 목록 — stats-sparse · pc-sample-sparse(하네스 무효))."""
    gmax = judge.get("stats_max_gap_s", plan19.STATS_MAX_GAP_S) * 1000
    pmax = judge.get("pc_sample_max_gap_s", plan19.PC_SAMPLE_MAX_GAP_S) * 1000
    stats, reasons = [], []
    for a, b in windows:
        per = {}
        for role in ("app", "db", "redis"):
            n, g = _gap([r[0] for r in srows if r[1] == role and r[2] is not None and r[3] is not None], a, b)
            per[role] = {"n": n, "max_gap_ms": g}
            if not n or g > gmax:
                reasons.append("stats-sparse")
        stats.append(per)
    n, g = _gap([t for t in (_pc_ms(x.get("t")) for x in client if isinstance(x.get("mem_avail_kb"), int) and isinstance(x.get("k6_pcpu"), (int, float)))
                 if t is not None], *k6win)
    if not n or g > pmax:
        reasons.append("pc-sample-sparse")
    return {"stats": stats, "pc": {"n": n, "max_gap_ms": g}}, sorted(set(reasons))


def _cpu_perc(v):
    try:
        return float(str(v).strip().rstrip("%")) / 100
    except ValueError:
        return None


def host_check(lines, windows, project, judge):
    """.164 호스트 감시(Q/A 37 · 하네스 리뷰 루프 3 — 읽기만): timeline-host.jsonl 줄 {t_ms(PC), stat('/proc/stat' cpu 줄), ncpu, ctrs:[{Name, CPUPerc}](docker stats 전체)}.
    표본 = stat · 컨테이너 목록이 읽히고 이 프로젝트 앱 컨테이너(<project>-app-1)가 들어 있는 줄(docker stats가 실제로 돌았다는 근거).
    측정 밖 CPU = 이름이 '<project>-'로 시작하지 않는 컨테이너의 CPU 합(코어) — 판정 구간 평균 > HOST_OTHER_CPU_MAX = 환경 무효 host-busy.
    CPU 값을 못 읽은 컨테이너(CPUPerc '--' 등 — 루프 4 P7): 측정 밖이면 그 컨테이너만 빼고 창마다 unreadable(못 읽은 값 수) · unreadable_samples로 기록 ·
    이 프로젝트 컨테이너면 그 표본을 버린다(표본 결손 규칙으로). 판정 구간 동안 측정 밖 컨테이너 CPU를 하나도 못 읽음(other_readable 0 · unreadable > 0) =
    상한 판정 불가 → 환경 무효 host-unreadable(재측정 — 하네스 리뷰 루프 5 codex 2 · OQ4). 측정 밖 컨테이너가 없으면(로컬) 읽을 것이 없어 판정 그대로.
    호스트 전체 바쁨(/proc/stat 앞 표본과의 차분 × CPU 수) · 그중 이 프로젝트 밖(호스트 − 이 프로젝트 컨테이너 — 표본기 · dockerd · OS 포함)은 기록만.
    표본 결손 = stats-sparse와 같은 규칙(판정 구간 표본 0 또는 최대 간격 > STATS_MAX_GAP_S) → host-sample-sparse(하네스).
    측정 밖 컨테이너가 있는데 하나도 못 읽은 표본(nread 0)은 측정 밖 CPU 결측 — 0으로 평균에 넣지 않고(창 평균 = 읽은 표본만) 결측 표본을 뺀 표본으로
    간격 규칙을 다시 적용(host-sample-sparse — 하네스 리뷰 루프 6 Opus 1 · 창에 n_other · max_gap_other_ms · other_missing_samples 기록).
    측정 밖 컨테이너가 아예 없는 표본(로컬)은 0.
    → ({windows:[{n, max_gap_ms, other_cpu_mean, host_busy_mean, host_minus_project_mean}], limit, project}, 사유 목록)."""
    pre = f"{project}-"
    samples, prev = [], None
    for x in sorted((x for x in lines if isinstance(x.get("t_ms"), (int, float))), key=lambda x: x["t_ms"]):
        ctrs = x.get("ctrs")
        st = str(x.get("stat") or "").split()
        if not isinstance(ctrs, list) or len(st) < 5 or st[0] != "cpu" or not any(isinstance(c, dict) and c.get("Name") == f"{pre}app-1" for c in ctrs):
            continue
        try:
            jif = [int(v) for v in st[1:]]
            ncpu = int(str(x.get("ncpu")).strip())
        except ValueError:
            continue
        cpus = [(str(c.get("Name", "")), _cpu_perc(c.get("CPUPerc"))) for c in ctrs if isinstance(c, dict)]
        if any(v is None for n, v in cpus if n.startswith(pre)):
            continue   # 이 프로젝트 컨테이너를 못 읽음 = 표본 버림(루프 4 P7)
        unread = sum(1 for n, v in cpus if v is None)   # 측정 밖 컨테이너만 못 읽음 — 그 컨테이너만 빼고 수를 기록(표본은 쓴다)
        cpus = [(n, v) for n, v in cpus if v is not None]
        nread = sum(1 for n, v in cpus if not n.startswith(pre))   # 읽은 측정 밖 컨테이너 값 수(루프 5 — 0이면 그 표본의 측정 밖 CPU는 모른다)
        total, idle = sum(jif[:8]), jif[3] + (jif[4] if len(jif) > 4 else 0)
        busy = None
        if prev is not None and total > prev[0]:
            busy = (1 - (idle - prev[1]) / (total - prev[0])) * ncpu
        prev = (total, idle)
        # 측정 밖 컨테이너가 있는데 하나도 못 읽은 표본(nread 0 · unread > 0) = 그 표본의 측정 밖 CPU 결측(None — 0으로 평균에 넣지 않는다 · 루프 6 Opus 1) ·
        # 측정 밖 컨테이너가 아예 없는 표본(로컬)은 0
        other = None if unread and not nread else sum(v for n, v in cpus if not n.startswith(pre))
        mine = sum(v for n, v in cpus if n.startswith(pre))
        samples.append((x["t_ms"], other, busy, None if busy is None else busy - mine, unread, nread))
    gmax = judge.get("stats_max_gap_s", plan19.STATS_MAX_GAP_S) * 1000
    lim = judge.get("host_other_cpu_max", plan19.HOST_OTHER_CPU_MAX)
    out, reasons = [], []
    for a, b in windows:
        xs = [s for s in samples if a <= s[0] <= b]
        n, g = _gap([s[0] for s in xs], a, b)
        mean = lambda i: statistics.fmean(v) if (v := [s[i] for s in xs if s[i] is not None]) else None  # noqa: E731
        n_o, g_o = _gap([s[0] for s in xs if s[1] is not None], a, b)   # 측정 밖 CPU를 읽은 표본만(결측 표본을 뺀 간격 — 루프 6 Opus 1)
        w = {"n": n, "max_gap_ms": g, "other_cpu_mean": mean(1), "host_busy_mean": mean(2), "host_minus_project_mean": mean(3),
             "unreadable": sum(s[4] for s in xs), "unreadable_samples": sum(1 for s in xs if s[4]), "other_readable": sum(s[5] for s in xs),
             "n_other": n_o, "max_gap_other_ms": g_o, "other_missing_samples": sum(1 for s in xs if s[1] is None)}
        out.append(w)
        if not n or g > gmax:
            reasons.append("host-sample-sparse")
        elif w["unreadable"] and not w["other_readable"]:
            reasons.append("host-unreadable")   # 측정 밖 CPU를 전부 못 읽음 — 상한 판정 불가(0으로 두고 통과시키지 않는다)
        elif not n_o or g_o > gmax:
            reasons.append("host-sample-sparse")   # 측정 밖 CPU를 읽은 표본이 성김 — 결측 표본 사이의 CPU를 모른다(하네스)
        elif w["other_cpu_mean"] > lim:
            reasons.append("host-busy")
    return {"windows": out, "limit": lim, "project": project}, sorted(set(reasons))


PC_NEG_TOL = 0.25   # 측정 밖 몫 음수 허용(코어 — 재점검 PC 2): 이 이상의 작은 음수는 읽는 순간 어긋남으로 보고 0 · 그보다 작으면 믿을 수 없는 구간


def _may_live(life, a, b):
    """측정 프로세스(실행기가 띄운 k6 · sse19)가 PC 표본 시각 a ~ b 사이 어느 때든 살아 있을(PID 파일이 있을) 수 있는가(재점검 PC 1 · 2).
    life = (띄우기 직전 PC ms, 끝나고 wait한 뒤 PC ms) — run19가 PID 파일을 적고 지우는 시점이 이 둘 사이(k6 = k6-window.json t0_ms · t1_ms ·
    sse19 = sse-window.json t_start_ms · t_stop_ms) · None = 이 단계에 그 프로세스가 없음. 표본 시각(date -Is)은 1초 해상도라 실제 시각은 [t, t + 1초)."""
    return life is not None and a <= life[1] and life[0] < b + 1000


def _ticks_delta(prev, cur, key, life, t0, t1):
    """측정 프로세스 누적 CPU(utime + stime jiffies — run19 k6pid_line19의 k6_ticks · sse_ticks) 두 표본(t0 · t1) 사이 차분 · 믿을 수 없으면 None(결측 — 재점검 PC 1 · 2 · 5).
    · 앞뒤 모두 값: 시작 시각 칸(k6_start · sse_start — /proc/<pid>/stat 22번째)이 다르면(PID 재사용 · 다른 프로세스) 결측 · 양쪽 다 없고 살아 있을 수 있으면
      같은 프로세스인지 모른다(결측 — 재점검 PC 2-5) · 누적값이 줄면(되감김) 결측 · 아니면 차분.
    · 앞만 없음: 앞 표본 때 아직 안 떴음이 분명할 때만(앞 표본 시각 + 1초 < 띄운 시각) 뒤 값 전체(그 사이에 시작) · 아니면 결측(앞 표본 때 살아 있었는데 못 읽음 —
      뒤 값 전체를 빼면 과거 몫까지 뺀다).
    · 뒤만 없음: 그 사이에 끝났거나 못 읽음 — 마지막 몫을 모른다(결측 · 0으로 빼지 않는다).
    · 둘 다 없음: 구간 내내 안 떴거나 끝난 뒤가 분명하면 0 · 살아 있을 수 있으면 결측."""
    c, p = cur.get(key), prev.get(key)
    ci, pi = isinstance(c, int) and not isinstance(c, bool), isinstance(p, int) and not isinstance(p, bool)
    if ci and pi:
        sk = key.replace("_ticks", "_start")
        if cur.get(sk) is None and prev.get(sk) is None and _may_live(life, t0, t1):
            return None
        return c - p if cur.get(sk) == prev.get(sk) and c >= p else None
    if ci:
        return None if _may_live(life, t0, t0) else c
    if pi:
        return None
    return None if _may_live(life, t0, t1) else 0


def pc_check(client, windows, k6win, judge, sse_life=None):
    """PC 감시(Q/A 44 — Q/A 37의 PC 쪽 짝 · 읽기만): timeline-client.jsonl 표본(5초)의 stat('/proc/stat' 첫 cpu 줄) · ncpu · k6_ticks · k6_start · sse_ticks · sse_start.
    구간(이웃한 두 표본 사이) PC 전체 바쁨 코어 = (1 − Δidle ÷ Δtotal) × ncpu · 측정 프로세스 코어 = Δ누적 CPU ÷ (Δtotal ÷ ncpu)(k6 · sse19 — 시계 대신 같은 /proc/stat의
    코어당 jiffies를 시간 축으로 쓴다 · date -Is는 1초 해상도). 측정 밖 = 바쁨 − k6 − sse19(표본기 · ssh · OS 포함).
    믿을 수 없는 구간: Δtotal ≤ 0 · 앞뒤 ncpu 다름 · 측정 프로세스 누적 CPU를 믿을 수 없음(_ticks_delta — k6 수명 = k6win · sse19 수명 = sse_life · None = 그 프로세스 없음) ·
    측정 밖 몫 < −PC_NEG_TOL(−0.25코어 — 그 이상의 작은 음수는 0으로 자른다).
    판정 구간 = host_check와 같은 창(resource · tfind 계단마다 · sse 쓰기 창 + 열기 창). 창마다(재점검 PC 2 — 결측을 메우지 않고 단순 · 엄격하게):
    · 창과 겹치는 구간 중 믿을 수 없는 구간이 하나라도 있으면 하네스 무효 pc-sample-sparse(결측 구간을 평균에서 빼고 통과시키면 그 안에 몰린 측정 밖 부하를 놓친다).
      예외 하나: 창 경계에 걸친 구간이 측정 프로세스 누적 CPU만 모르고 그 프로세스가 그 구간 안에서 뜨거나 끝났으면(수명 경계가 구간 안 — 실행기가 k6를 창 시작에 띄우고
      창 끝 뒤에 거둔다 · sse 쓰기 창은 k6 수명 그 자체라 꼬리 구간은 늘 뒤 값이 없다) 그 구간의 창 안 시간은 덮이지 않은 시간(아래 간격 규칙).
    · 창 경계에 걸친 구간(재점검 PC 3 새 결함 2 — 보수 계산): 측정 밖 몫은 그 구간의 측정 밖 코어·초 전부가 창 안에 있었다고 보고 물리 상한(창 안 초 × ncpu)으로
      자른다 — 창 안 몫 = min(구간 측정 밖 코어·초, 창 안 초 × ncpu) · 평균 분모 = 창 안 시간. 구간 안 어디에 몰렸는지 모르므로 의심되면 pc-busy(재측정) 쪽으로 틀린다
      (구간 평균 × 창 안 비율 — 균등 가정 — 이면 창 안쪽에 몰린 부하를 과소 계산해 통과시킨다). 조용한 PC도 경계 구간 몫이 짧은 창 안 시간에 몰려 평균이 조금 오른다.
      busy · k6 · sse 평균은 참고 값이라 창 안 시간 비율만큼(균등 가정) 그대로.
    · 덮지 못한 시간(창 머리 · 꼬리 · 덮은 구간 사이)의 최대 또는 창과 겹치는 한 구간의 길이 > PC_SAMPLE_MAX_GAP_S 또는 덮은 구간 0 = 하네스 무효 pc-sample-sparse
      (coverage와 같은 사유 — 한 구간이 길면 그 안 부하를 고르게 펴 버린다).
    · 측정 밖 시간 가중 평균(창 안 측정 밖 코어·초 합(경계 구간은 위 보수 계산) ÷ 창 안 시간 합 — 시간 = 코어당 jiffies × 창 안 비율) > PC_OTHER_CPU_MAX = 환경 무효 pc-busy
      (계단 통과 여부와 무관 — 과부하 허용 대상 아님)
    · 파일 전체에 읽히는 /proc/stat 칸이 없으면(164i까지의 형식 포함) 하네스 무효 pc-stat-missing(판정하지 않는다).
    → ({windows:[{n, n_missing, max_gap_ms, other_cpu_mean, busy_mean, k6_mean, sse_mean}], other_cpu_mean(창 최대), limit}, 사유 목록).
    n = 평균에 넣은 구간 수 · n_missing = 창과 겹치는 믿을 수 없는 구간 수(경계 예외 포함)."""
    lim = judge.get("pc_other_cpu_max", plan19.PC_OTHER_CPU_MAX)
    pmax = judge.get("pc_sample_max_gap_s", plan19.PC_SAMPLE_MAX_GAP_S) * 1000
    pts = []
    for x in client:
        st = str(x.get("stat") or "").split()
        t = _pc_ms(x.get("t"))
        if t is None or len(st) < 5 or st[0] != "cpu":
            continue
        try:
            jif = [int(v) for v in st[1:]]
            ncpu = int(str(x.get("ncpu")).strip())
        except ValueError:
            continue
        if ncpu > 0:
            pts.append((t, sum(jif[:8]), jif[3] + (jif[4] if len(jif) > 4 else 0), ncpu, x))   # idle + iowait(host_check와 같은 식)
    if not pts:
        return {"windows": [], "other_cpu_mean": None, "limit": lim}, ["pc-stat-missing"]
    pts.sort(key=lambda p: p[0])

    def edge(life, t0, t1):   # 측정 프로세스가 이 구간 안에서 뜨거나 끝났을 수 있다(수명 경계가 구간 안 — 표본 시각 1초 해상도)
        return life is not None and any(t0 <= e < t1 + 1000 for e in life)

    ivs = []   # (t0, t1, 길이(코어당 jiffies), 바쁨, k6, sse, 측정 밖, 경계 예외 가능, ncpu) — 믿을 수 없는 구간은 측정 밖 None
    for (t0, tot0, idle0, nc0, x0), (t1, tot, idle, ncpu, x) in zip(pts, pts[1:]):
        if t1 <= t0:
            continue
        if tot <= tot0 or ncpu != nc0:
            ivs.append((t0, t1, 0, None, None, None, None, False, ncpu))   # 시간 축을 못 세움 · CPU 수가 바뀜(재점검 PC 5) = 믿을 수 없음
            continue
        per = (tot - tot0) / ncpu   # 구간 동안 코어 하나의 jiffies
        busy = (1 - (idle - idle0) / (tot - tot0)) * ncpu
        kd = _ticks_delta(x0, x, "k6_ticks", k6win, t0, t1)
        sd = _ticks_delta(x0, x, "sse_ticks", sse_life, t0, t1)
        k6, sse = (None if kd is None else kd / per), (None if sd is None else sd / per)
        other = None if k6 is None or sse is None else busy - k6 - sse
        if other is not None and other < 0:
            # 작은 음수 = 같은 순간에 읽지 못한 카운터(/proc/stat · /proc/<pid>/stat을 차례로 읽는다 · 틱 반올림)의 어긋남 → 0 · 그보다 크면 차분이 서로 맞지 않는다(믿을 수 없음)
            other = 0.0 if other >= -PC_NEG_TOL else None
        # 경계 예외 가능 = 모르는 것이 측정 프로세스 누적 CPU뿐이고 모르는 프로세스마다 수명 경계가 이 구간 안(측정 밖 음수 · 시간 축 · ncpu 문제는 해당 없음)
        ok_edge = (k6 is None or sse is None) and (k6 is not None or edge(k6win, t0, t1)) and (sse is not None or edge(sse_life, t0, t1))
        ivs.append((t0, t1, per, busy, k6, sse, other, ok_edge, ncpu))
    out, reasons = [], []
    for a, b in windows:
        over = [v for v in ivs if v[0] < b and a < v[1]]   # 창과 겹치는 구간(시각 순 · 서로 겹치지 않음)
        bad = [v for v in over if v[6] is None and not (v[7] and (v[0] < a or b < v[1]))]   # 경계 예외가 아닌 믿을 수 없는 구간
        xs = [v for v in over if v[6] is not None and v[1] - v[0] <= pmax]
        g, cur = max([v[1] - v[0] for v in over if v[1] - v[0] > pmax], default=0), a
        for v in xs:
            g, cur = max(g, max(v[0], a) - cur), min(v[1], b)
        g = max(g, b - cur)
        wt = [(v, v[2] * (min(v[1], b) - max(v[0], a)) / (v[1] - v[0])) for v in xs]   # 창 안 시간(코어당 jiffies) — busy · k6 · sse 평균은 이 비율만큼(균등 가정)
        tw = sum(f for _, f in wt)
        mean = lambda i: sum(v[i] * f for v, f in wt) / tw if tw else None  # noqa: E731
        # 측정 밖(판정 값)만 보수 계산: 창 안 몫 = min(구간 측정 밖 코어·초, 창 안 시간 × ncpu) — 경계 구간 안 몰림을 모르니 전부 창 안으로(의심 = pc-busy 쪽) ·
        # 창 안에 다 든 구간은 f = 길이라 그대로
        oc = sum(min(v[6] * v[2], f * v[8]) for v, f in wt) / tw if tw else None
        w = {"n": len(xs), "n_missing": sum(1 for v in over if v[6] is None), "max_gap_ms": g, "other_cpu_mean": oc, "busy_mean": mean(3), "k6_mean": mean(4),
             "sse_mean": mean(5)}
        out.append(w)
        if bad or not xs or g > pmax:
            reasons.append("pc-sample-sparse")
        elif w["other_cpu_mean"] > lim:
            reasons.append("pc-busy")
    om = [w["other_cpu_mean"] for w in out if w["other_cpu_mean"] is not None]
    return {"windows": out, "other_cpu_mean": max(om) if om else None, "limit": lim}, sorted(set(reasons))


def send_check(stage, rows, steps, plan, judge, client, k6win, pc_cpus, pick_drop):
    """PC 쪽 송신 지연의 자체 증거(하네스 리뷰 K12 — 서버 지연과의 상관만으로 PC 원인이라 하지 않는다):
      · 송신 지연 = 실제 송신(t0) − 예정 송신(ss + it × 1000 ÷ 도착률) — 조회 표본 v(그 계단 도착률) · 고르는 사용자 맵 m(W). 보내지 못한 반복이 있는
        시나리오는 k6 반복 번호가 밀려(보내지 못한 반복은 번호를 받지 않는다 — 로컬 k6 실측) 재지 않는다(skipped).
        서버가 버틴 계단(조회 p99 · 성공한 선점 p99 ≤ 상한 — sse는 계단 없음)에서 p99 > SEND_LAG_P99_MAX_MS = 환경 무효 k6-send-lag.
        서버가 느린 계단의 송신 지연(VU가 응답을 기다려 모자람)은 결과다.
      · k6 프로세스 CPU 최대 ≥ K6_CPU_SAT_FRAC × PC 코어 수 × 100% = 환경 무효 k6-cpu-saturated(서버와 무관 — PC가 부하를 못 만든다).
      · PC 코어 수(k6-window.json pc_cpus)가 없으면 하네스 무효 pc-cpus-missing · 잴 행이 있는데 송신 지연을 하나도 못 재면 send-lag-missing."""
    reasons, skipped, by_step = [], [], {}
    elig = 0
    view_ok = {i: not s.get("dropped") for i, s in enumerate(steps)}
    for i, ok in view_ok.items():
        if not ok:
            skipped.append(f"view{i}")
    if pick_drop:
        skipped.append("pick")
    w = plan.get("w_rate")
    for r in rows:
        k, st = r.get("k"), r.get("st", 0)
        if k == "v" and view_ok.get(st):
            rate = steps[st]["rate"]
        elif k == "m" and not pick_drop and w:
            rate = w
        else:
            continue
        elig += 1
        if r.get("ss") is None or r.get("it") is None or r.get("t0") is None or not rate:
            continue
        by_step.setdefault(st, []).append(r["t0"] - (r["ss"] + r["it"] * 1000.0 / rate))
    lags = [x for v in by_step.values() for x in v]
    lim = judge.get("send_lag_p99_max_ms", plan19.SEND_LAG_P99_MAX_MS)
    over = []
    for st, xs in sorted(by_step.items()):
        s = steps[st] if st < len(steps) else None
        held = stage == "sse" or (s is not None and s.get("view_p99") is not None and s["view_p99"] <= judge["map_p99_limit_ms"]
                                  and (s.get("hold_p99_ok") is None or s["hold_p99_ok"] <= judge["hold_p99_limit_ms"]))
        if held and pct(xs, 99) > lim:
            over.append(st)
    if over:
        reasons.append("k6-send-lag")
    if elig and not lags:
        reasons.append("send-lag-missing")
    a, b = k6win
    pcpu = [x["k6_pcpu"] for x in client if isinstance(x.get("k6_pcpu"), (int, float)) and (t := _pc_ms(x.get("t"))) is not None and a <= t <= b]
    if not isinstance(pc_cpus, (int, float)) or pc_cpus <= 0:
        reasons.append("pc-cpus-missing")
    elif pcpu and max(pcpu) >= judge.get("k6_cpu_sat_frac", plan19.K6_CPU_SAT_FRAC) * pc_cpus * 100:
        reasons.append("k6-cpu-saturated")
    return {"lag_n": len(lags), "lag_ms_p50": pct(lags, 50), "lag_ms_p99": pct(lags, 99), "lag_ms_max": max(lags) if lags else None, "skipped": skipped,
            "over_steps": over, "k6_pcpu_max": max(pcpu) if pcpu else None, "pc_cpus": pc_cpus}, reasons


# ---- 회차 판정 --------------------------------------------------------------------------------------------------------------------
def consistency_violations(c):
    """정합성 응답 → 위반(숫자 > 0인 v_* 칸) · 응답이 객체가 아니면 None. 읽을 수 없는 칸(누락 · null · 형식 오류)은 consistency_unreadable이 본다."""
    if not isinstance(c, dict):
        return None
    return {k: v for k, v in c.items() if k.startswith("v_") and _num(v) and v != 0}


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def consistency_unreadable(c):
    """'모든 위반 0'을 확인할 수 없는 칸(하네스 리뷰 루프 3 codex 3): 필수 키(plan19.CONSISTENCY_KEYS — 앱 consistency의 v_* 전부) 누락 · null · 숫자 아님 ·
    그 밖 v_* 칸의 숫자 아님 → 사유 목록(비면 읽음). 있으면 하네스 무효 consistency-unreadable(위반이 함께 있으면 결함이 앞선다)."""
    if not isinstance(c, dict):
        return ["응답 객체 아님"]
    out = [f"{k}: 없음" for k in plan19.CONSISTENCY_KEYS if k not in c]
    out += [f"{k}: {c[k]!r}" for k in c if k.startswith("v_") and not _num(c[k])]
    return out


def write_record_check(rows, dump, amb_max=None):
    """DB에 HELD인 좌석 = k6 쓰기 기록상 마지막이 선점인 좌석(가정 2 — 모든 좌석 쓰기는 k6에서 · 측정 중 만료 없음).
    마지막 쓰기(하네스 리뷰 루프 3 codex 4): 쓰기 A가 마지막으로 커밋됐을 수 있다 = 같은 좌석의 다른 쓰기 중 A 응답(t1) 뒤에 보낸(t0) 것이 없다.
    그런 쓰기들의 결과(선점 · 해제)가 갈리면 그 좌석은 커밋 순서가 모호 — 대조에서 빼고 '모호'로 센다(불일치로 보지 않는다).
    → {seats(쓴 좌석), ambiguous, ambiguous_frac, k6_kept, db_held, only_k6, only_db, ok(모호 아닌 좌석의 대조), ambiguous_over(모호 비율 > amb_max)}."""
    if not isinstance(dump, dict) or not isinstance(dump.get("held"), list):
        return None
    ws = write_events(rows)   # 좌석 → [(t1, 빔 여부, t0)] — 마지막 쓰기 규칙은 stale19.last_writes(화면 나이의 모호 제외와 같은 규칙 · 루프 4 P3)
    kept, amb = set(), set()
    for seat, w in ws.items():
        last = last_writes(w)
        if len(last) > 1:
            amb.add(seat)
        elif last == {False}:
            kept.add(seat)
    held = set(dump["held"]) - amb
    frac = len(amb) / len(ws) if ws else 0.0
    return {"seats": len(ws), "ambiguous": len(amb), "ambiguous_frac": frac, "ambiguous_seats": sorted(amb)[:20],
            "k6_kept": len(kept), "db_held": len(held), "only_k6": sorted(kept - held)[:20], "only_db": sorted(held - kept)[:20], "ok": kept == held,
            "ambiguous_over": amb_max is not None and frac > amb_max}

def hold_rows_missing(rows):
    """고르는 사용자 반복 ID(it)로 선점 기록 대조(하네스 리뷰 루프 4 P2 · codex 2): 맵 응답 200 · 선점 후보(cand) > 0인 m 행의 반복은 h 행이 하나 있어야 한다
    (map19 pick — 후보가 있으면 반드시 선점을 보내고 응답 뒤 h 행을 남긴다). cand가 없는 200 m 행도 대조 대상(기록 형식 이상을 조용히 넘기지 않는다).
    → (h 행이 없는 반복 ID 목록, 그중 해제 행 r이 있어 반복이 끝났음이 확인된 ID 목록)."""
    h_its = {r.get("it") for r in rows if r.get("k") == "h"}
    r_its = {r.get("it") for r in rows if r.get("k") == "r"}
    want = sorted({r.get("it") for r in rows if r.get("k") == "m" and r.get("s") == 200 and not (_num(r.get("cand")) and r["cand"] == 0)},
                  key=lambda x: (x is None, x if isinstance(x, (int, float)) else 0))
    miss = [it for it in want if it is None or it not in h_its]
    proven = sorted(it for it in r_its - h_its if isinstance(it, (int, float)))
    return sorted(set(miss) | set(proven), key=lambda x: (x is None, x if isinstance(x, (int, float)) else 0)), proven


def sse_windows(win, sse_win, judge):
    """SSE 회차의 표본 덮개 · 호스트 감시 창(하네스 리뷰 루프 4 P6): 쓰기 창(k6-window) + 연결 여는 구간과 열기 전 · 뒤 메모리 창
    [t_start_ms − SSE_MEM_WIN_S, t_opened_ms + SSE_MEM_WIN_S](sse-window.json — PC ms · 따로 판정). sse-window가 없거나 시각이 틀리면 쓰기 창만(sse-window-missing이 따로 무효)."""
    out = [(win["t0_ms"], win["t1_ms"])]
    sw = sse_win if isinstance(sse_win, dict) else {}
    if not sse_window_problems(sw):
        wms = judge.get("sse_mem_win_s", plan19.SSE_MEM_WIN_S) * 1000
        out.append((sw["t_start_ms"] - wms, sw["t_opened_ms"] + wms))
    return out


def sse_life(stage, sse_win):
    """PC 감시의 sse19 수명(재점검 PC 1 · 2 — _may_live): sse 단계 = sse-window.json [t_start_ms, t_stop_ms](run19가 sse19를 띄우기 직전 · wait 뒤) ·
    그 파일이 없거나 틀리면 수명을 모른다 = 언제든 살아 있을 수 있음(못 읽은 sse_ticks를 0으로 빼지 않는다) · 그 밖 단계 = sse19 없음(None)."""
    if stage != "sse":
        return None
    sw = sse_win if isinstance(sse_win, dict) else {}
    if all(isinstance(sw.get(k), (int, float)) for k in ("t_start_ms", "t_stop_ms")) and sw["t_start_ms"] <= sw["t_stop_ms"]:
        return (sw["t_start_ms"], sw["t_stop_ms"])
    return (-math.inf, math.inf)


def rep_summary(d):
    d = Path(d)
    plan = _read(d / "plan.json")
    if not isinstance(plan, dict):
        return {"status": "invalid:plan-missing"}, "invalid:plan-missing"
    stage, judge = plan["stage"], plan["judge"]
    reasons = [x for x in (d / "harness-reasons.txt").read_text().split("\n") if x] if (d / "harness-reasons.txt").exists() else []
    rows, bad = ([], 0)
    if (d / "rows19.log.gz").exists() or (d / "rows19.log").exists():
        try:
            rows, bad = load_rows(d / "rows19.log")
        except ArtifactCorrupt as e:   # 잘린 · 깨진 기록 = 하네스 무효(재측정 — 루프 6 codex 2) · 요약기 예외(summarize-failed — 캠페인 멈춤)가 아니다
            reasons.append(f"artifact-corrupt:{e.args[0]}")
    else:
        reasons.append("rows-missing")
    summary = _read(d / "k6-summary.json")
    if summary is None:
        reasons.append("k6-summary-missing")
    cfg_rc, cfg = plan19.config_check(plan["cell"], _read(d / "app-config.json"), plan.get("cpus"), bool(plan.get("local")))
    reasons += cfg["reasons"]
    out = {"stage": stage, "cell": plan["cell"], "rep": plan["rep"], "cpus": plan.get("cpus"), "slot": plan.get("slot"), "fixed": plan["fixed"],
           "config": cfg, "bad_rows": bad}
    if bad:
        reasons.append("rows-broken")
    # 계획 대 기록(고르는 사용자: 맵 행 + 보내지 못한 반복 = 계획)
    picks = sum(1 for r in rows if r.get("k") == "m")
    pick_drop = _mv(summary, "dropped_iterations{scenario:pick}", "count") or 0
    out["pick"] = {"planned": plan["planned"]["pick"], "rows": picks, "dropped": pick_drop}
    hold_miss, hold_miss_hard = hold_rows_missing(rows)
    out["pick"].update({"hold_rows_missing": hold_miss[:20], "hold_rows_missing_n": len(hold_miss), "hold_rows_missing_proven": hold_miss_hard[:20]})
    steps = k6_steps(summary, plan, rows) if summary is not None else []
    verdict = ladder_verdict(steps, judge) if steps else None
    # 과부하(기준을 어긴 계단이 있음 — resource · tfind): k6 gracefulStop이 끝나지 않은 반복을 끊어 '보낸 + 보내지 못한 = 계획'과 쓰기 기록 대조가 맞지 않는다.
    # 그 어김은 결과(그 앱 CPU · 도착률로 못 버팀)이지 하네스 결함이 아니므로, 처음 어긴 계단부터는 이 대조를 무효 사유가 아니라 overload_tolerated에 적는다.
    ff = verdict["first_fail"] if verdict and stage in ("resource", "tfind") else None
    tolerated = []

    def soft(reason, overloaded):
        (tolerated if overloaded else reasons).append(reason)
    if "quiet-timeout-load" in reasons:   # 부하 뒤 밀린 요청이 상한 안에 다 처리되지 않음 — 기준을 어긴(과부하) 회차에서는 결과의 일부(하네스 리뷰 K6)
        reasons.remove("quiet-timeout-load")
        soft("quiet-timeout-load", ff is not None)
    if summary is not None and plan["planned"]["pick"] and abs(picks + pick_drop - plan["planned"]["pick"]) > 1:
        soft("request-count-mismatch", ff is not None)
    if hold_miss_hard:
        reasons.append("hold-rows-missing")   # 해제 행(r)이 있는데 선점 행(h)이 없음 = 끝난 반복의 기록 누락(과부하와 무관 — 루프 4 P2)
    elif hold_miss:
        soft("hold-rows-missing", ff is not None)   # 선점 후보가 있었던 반복의 h 행 없음 — 과부하 회차는 gracefulStop이 끊은 반복일 수 있다(결과)
    for s in steps:
        if abs(s["iterations"] + s["dropped"] - s["planned"]) > 1 or s["n"] != s["iterations"]:
            soft("request-count-mismatch", ff is not None and s["step"] >= ff)
        gz_cell = plan["cell_spec"]["accept_gzip"]
        if s["ok"] and ((gz_cell and s["gzip"] != s["ok"]) or (not gz_cell and s["gzip"] != 0)):
            reasons.append("accept-encoding-mismatch")
    out["steps"] = verdict["steps"] if verdict else []
    if stage == "tfind" and verdict:
        out["tfind"] = {"first_fail": verdict["first_fail"], "limit": verdict["limit"], "cpus": plan.get("cpus")}
    out["false_hold"] = false_hold(rows)
    out["false_hold_by_step"] = [false_hold(rows, i) for i in range(len(steps))]
    if stage != "sse" and plan["planned"]["pick"] and out["false_hold"]["attempts"] == 0:
        reasons.append("no-holds")
    holds_all = [r["ms"] for r in rows if r.get("k") == "h" and r.get("s") in (201, 409)]
    out["hold_all"] = {"n": len(holds_all), "p50": pct(holds_all, 50), "p99": pct(holds_all, 99)}
    # 자원 · 표본 덮개(K4)
    win = _read(d / "k6-window.json") or {}
    client = _jsonl(d / "timeline-client.jsonl")
    srows = stats_rows(_jsonl(d / "timeline-stats.jsonl"))
    has_win = win.get("t0_ms") is not None and win.get("t1_ms") is not None
    if has_win:
        jwin = [(win["t0_ms"] + (i * plan["step_s"] + plan["warm_s"]) * 1000, win["t0_ms"] + (i + 1) * plan["step_s"] * 1000) for i in range(len(steps))]
        out["resources"] = window_stats(srows, win["t0_ms"], win["t1_ms"])
        out["resources_by_step"] = [window_stats(srows, a, b) for a, b in jwin]
        if not srows:
            reasons.append("stats-missing")
        cwin = jwin if stage != "sse" else sse_windows(win, _read(d / "sse-window.json"), judge)
        out["coverage"], cov_r = coverage(srows, client, cwin, (win["t0_ms"], win["t1_ms"]), judge)
        out["coverage"]["windows"] = [list(w) for w in cwin]
        reasons += cov_r
        if stage != "sse" and jwin:
            out["warm_ratio"] = warm_ratio(srows, *jwin[0])   # 관측(Q/A 41 — 판정에 쓰지 않음): 첫 판정 구간(resource = 부하 하나)
        hl = _jsonl(d / "timeline-host.jsonl")
        if not (d / "timeline-host.jsonl").exists():
            reasons.append("host-stats-missing")
        else:
            proj = (_read(d / "meta.json") or {}).get("project") or ("seatlab19local" if plan.get("local") else "seatlab")
            out["host"], host_r = host_check(hl, cwin, proj, judge)
            reasons += host_r
        out["pc"], pc_r = pc_check(client, cwin, (win["t0_ms"], win["t1_ms"]), judge, sse_life(stage, _read(d / "sse-window.json")))   # PC 감시(Q/A 44) — resource · tfind · sse 모두
        reasons += pc_r
        out["send"], send_r = send_check(stage, rows, out["steps"], plan, judge, client, (win["t0_ms"], win["t1_ms"]), win.get("pc_cpus"), pick_drop)
        reasons += send_r
    else:
        reasons.append("k6-window-missing")
    # 환경
    app_cpu = [(x.get("app") or {}).get("cpu_mean") for x in out.get("resources_by_step", [])]
    if verdict and conn_error_env(stage, verdict["steps"], verdict["first_fail"], judge, app_cpu, plan.get("cpus")):
        reasons.append("k6-conn-error")
    if stage == "sse" and any(r.get("k") in ("m", "h", "r") and r.get("s") == 0 for r in rows):
        reasons.append("k6-conn-error")
    # PC 메모리 하한은 부하 창(k6-window) 안 표본에만(하네스 리뷰 루프 3 codex 6 — 부하 밖 표본으로 무효화하지 않는다)
    cl = [x for x in client if isinstance(x.get("mem_avail_kb"), int)
          and (not has_win or ((t := _pc_ms(x.get("t"))) is not None and win["t0_ms"] <= t <= win["t1_ms"]))]
    if any(x["mem_avail_kb"] < judge["pc_mem_run_min_kb"] for x in cl):
        reasons.append("pc-mem-low")
    link = _read(d / "pc-link.json")
    if not isinstance(link, dict) or link.get("readable") is not True:
        reasons.append("pc-link-missing")
    elif link.get("down", 0) >= 1:
        reasons.append("pc-link-down")
    # 쓰기 기록 대조 · 정합성
    dump = _read(d / "db-dump.json")
    wr = write_record_check(rows, dump, judge.get("write_ambiguous_max", plan19.WRITE_AMBIGUOUS_MAX))
    out["write_record"] = wr
    if wr is None:
        reasons.append("db-dump-missing")
    else:
        if not wr["ok"]:
            soft("write-record-mismatch", ff is not None)
        if wr["ambiguous_over"]:
            soft("write-record-ambiguous", ff is not None)   # 모호 좌석 비율 > WRITE_AMBIGUOUS_MAX(codex 4) — 과부하 회차는 응답이 늦어 겹침이 결과의 일부
    # 가정 2(하네스 리뷰 K6 · 루프 2 L1): 첫 선점 성공(보낸 시각)부터 홀드 TTL 안이어야 만료 배치가 좌석을 풀지 않는다. 두 구간으로 나눈다 —
    #   · ~ k6 끝(부하 창 끝 PC ms + 시계 차 = 서버 ms): 화면 나이 · 쓰기 기록의 전제 — 넘으면 하네스 무효(hold-ttl-load-exceeded · 과부하여도)
    #   · ~ DB 덤프 완료(now_ms): 최종 상태 대조(쓰기 기록 = DB HELD)의 전제 — 과부하 회차는 quiet(부하 뒤 밀린 요청 · 상한 QUIET_MAX_S)가 길어
    #     넘을 수 있어 결과(overload_tolerated — 그 회차의 쓰기 기록 대조도 이미 허용) · 통과 회차는 무효(hold-ttl-dump-exceeded)
    first_hold = min((r["t0"] for r in rows if r.get("k") == "h" and r.get("s") == 201 and r.get("t0") is not None), default=None)
    if first_hold is not None and isinstance(dump, dict):
        now = dump.get("now_ms")
        ttl = judge.get("hold_ttl_ms", plan19.HOLD_TTL_S * 1000)
        k6_end = win["t1_ms"] + (win.get("clock_offset_ms_given") or 0) if has_win else None
        out["hold_ttl_check"] = {"first_hold_t0": first_hold, "k6_end_ms": k6_end, "dump_now_ms": now, "ttl_ms": ttl}
        if not isinstance(now, (int, float)) or k6_end is None:
            reasons.append("hold-ttl-unknown")
        if k6_end is not None and k6_end - first_hold >= ttl:
            reasons.append("hold-ttl-load-exceeded")
        if isinstance(now, (int, float)) and now - first_hold >= ttl:
            soft("hold-ttl-dump-exceeded", ff is not None)
    cons = _read(d / "consistency.json")
    viol = consistency_violations(cons)
    unread = consistency_unreadable(cons) if cons is not None else None
    out["consistency"] = {"violations": viol, "unreadable": unread, "max_per_user": (cons or {}).get("max_per_user") if isinstance(cons, dict) else None}
    if cons is None:
        reasons.append("consistency-missing")
    elif unread:
        reasons.append("consistency-unreadable")   # 필수 위반 키 누락 · null · 형식 오류(codex 3) — '모든 위반 0'을 확인하지 못함
    out["app_metrics"] = app_metric_delta(_read(d / "snap-before.json"), _read(d / "snap-after.json"))
    if out["app_metrics"] is not None and out["app_metrics"]["_missing"]:
        # 판정 · 보고에 쓰는 앱 지표 조회 실패(루프 4 P4) — 0으로 두지 않는다 · 과부하 회차는 actuator 조회가 시간 초과될 수 있어 결과(루프 5 Opus OQ2)
        soft("metrics-missing", ff is not None)
    # 관측(판정에 쓰지 않음 — Q/A 41 JVM 예열 기초 자료): JIT 컴파일 시간 구간별 증가 · 판정 구간 첫 30초 앱 CPU ÷ 나머지
    out["jit"] = jit_delta({k: _read(d / f) for k, f in (("prewarm", "snap-jit-prewarm.json"), ("warmed", "snap-jit-warmed.json"),
                                                         ("before", "snap-before.json"), ("after", "snap-after.json"))})
    # 예열 실제 부하(하네스 리뷰 루프 5 codex 1 · Q/A 41): 예열 k6 요약의 계획 대비 반복 · 누락 — 최대 계단 회차만 판정(plan19 WARMUP_DROP_MAX 주석)
    out["warmup"] = warmup_check(_read(d / "warmup" / "k6-summary.json"), plan)
    if out["warmup"]["missing"]:
        reasons.append("warmup-summary-missing")
    elif out["warmup"]["short"]:
        soft("warmup-short", ff is not None)   # 통과 회차 = 하네스 무효(재측정 — 예열이 셀마다 달라 M2) · 기준을 어긴 과부하 회차 = 결과
    # 관측(Q/A 42 · CS-1 — 판정에 쓰지 않음 · 없으면 결측 표시만): GC 로그(서버 시각 — PC ms + 시계 차) · 앱 · DB cgroup cpu.stat 스로틀
    off = win.get("clock_offset_ms_given") or 0
    gwin = (out.get("coverage") or {}).get("windows") or []
    out["gc"] = gc_summary(_gz_lines(d / "gc.log.gz"), [(a + off, b + off) for a, b in gwin])
    out["throttle"] = throttle_summary(_jsonl(d / "timeline-throttle.jsonl"), [tuple(w) for w in gwin],
                                       (win["t0_ms"], win["t1_ms"]) if has_win else None)
    # 단계별
    if stage == "resource":
        samples = [r for r in rows if r.get("k") == "v"]
        good = [r for r in samples if r.get("sold") is not None and r.get("n") == plan["seed"]["seats"]]
        want = sum(s["iterations"] for s in steps) / plan["sample_every"] if plan["sample_every"] else 0
        out["stale"] = stale(good, write_events(rows)) if good else None
        out["stale_samples"] = {"rows": len(samples), "good": len(good), "expected": want}
        if (out["stale"] or {}).get("unexplained"):
            # 쓰기 기록으로 설명할 수 없는 화면 값(한 번도 바뀌지 않은 좌석이 팔림 — 하네스 리뷰 루프 2 L3 · M5): 맵 값 · 쓰기 기록 중 하나가 틀렸다 → 하네스 무효
            # (재측정 · 반복되면 stuck으로 사람이 본다). 과부하 회차는 gracefulStop이 끊은 쓰기(응답 기록 없음)가 원인일 수 있어 결과로 두되 화면 나이는 비교에서 뺀다
            soft("stale-unexplained", ff is not None)
        if want and len(good) < want * (1 - judge["sample_missing_max"]):
            soft("sample-missing", ff is not None)   # 과부하 회차는 시간 초과 응답(좌석 목록 없음)이 표본에 섞인다
        dec = _read(d / "decode.json")
        out["decode"] = {k: v for k, v in (dec or {}).items() if k != "per_sample"} if dec else None
        if not dec or dec.get("samples", 0) < plan["decode"]["samples"]:
            soft("decode-missing", ff is not None)   # 과부하 회차는 curl 표본이 시간 초과로 빠질 수 있다(클라이언트 시간은 통과 계단에서만 비교)
        if dec and dec.get("shape_errors", ["shape_errors 없음"]):
            reasons.append("decode-shape-mismatch")   # 표본 좌석 수 · 형태 ≠ 시드(하네스 리뷰 루프 2 L6) — 클라이언트 지표(바이트 · 해제 · 파싱) 오염 · 과부하와 무관
        s0 = out["steps"][0] if out["steps"] else {}
        if dec and s0.get("view_p50") is not None and dec.get("decode_ms_p50") is not None and s0.get("view_p99") is not None \
                and dec.get("decode_ms_p99") is not None:
            # 각 분위수의 합(상한 근사) — 전송(조회) · 해제+파싱을 따로 재서 더한 값이라 합산 시간의 분위수가 아니다(codex 8 · INTERFACE §4)
            out["client_ms"] = {"p50_sum": s0["view_p50"] + dec["decode_ms_p50"], "p99_sum": s0["view_p99"] + dec["decode_ms_p99"], "note": CLIENT_SUM_NOTE}
        out["resource"] = resource_row(plan, out)
    if stage == "sse":
        out.update(sse_summary(d, plan, rows, srows, reasons))
    reasons += [f"artifact-corrupt:{n}" for n in corrupt_json(d)]
    status = "ok"
    if viol:
        status = "defect:consistency"
    elif reasons:
        status = "invalid:" + ",".join(sorted(set(reasons)))
    out["status"] = status
    out["reasons"] = sorted(set(reasons))
    out["overload_tolerated"] = sorted(set(tolerated))
    return out, status


def redis_failures(app_metrics):
    """앱 지표 seat.seatmap.redis.failures의 회차 증가(op 합). 스냅숏이 없거나 그 지표가 결측(조회 실패 — 루프 4 P4)이면 None ·
    카운터가 등록되지 않았으면(부하 전 · 뒤 모두 404 — 실패 0) 0."""
    if app_metrics is None or "seat.seatmap.redis.failures" in (app_metrics.get("_missing") or []):
        return None
    return (app_metrics.get("seat.seatmap.redis.failures") or {}).get("COUNT", 0)


def resource_row(plan, out):
    """resource 회차 한 줄(계단마다 같은 지표 — 설계 §4): 판정(pass · why) · 조회(전송) p50 · p99 · 해제+파싱 p50 · p99 · 그 합(client_p50_sum · p99_sum —
    각 분위수의 합 = 상한 근사 · 합산 시간의 분위수 아님) · 응답 바이트(본문) ·
    헛선점 · 화면 나이 · 선점 p99 · 앱 CPU · 앱 메모리 · DB CPU · Redis 실패 수. 자원은 판정 구간(앞 warm 제외)."""
    s0 = out["steps"][0] if out["steps"] else {}
    rs = (out.get("resources_by_step") or [{}])[0] or {}
    g = lambda role, k: (rs.get(role) or {}).get(k)  # noqa: E731
    st = out.get("stale") or {}
    excl = "unexplained" if st.get("unexplained") else None   # 설명 안 되는 화면 값이 있는 회차의 화면 나이는 비교에서 뺀다(L3 — 과부하 회차)
    if excl:
        st = {}
    dec = out.get("decode") or {}
    cm = out.get("client_ms") or {}
    rate = s0.get("rate")
    identity = plan["cell_spec"]["transfer"] == "identity"
    return {"stale_excluded": excl,"cpus": plan.get("cpus"), "rate": rate, "pass": bool(s0.get("pass")), "why": s0.get("why", ["no-sample"]),
            "view_p50": s0.get("view_p50"), "view_p99": s0.get("view_p99"), "hold_p99": s0.get("hold_p99"), "err_rate": s0.get("err_rate"),
            "client_p50_sum": cm.get("p50_sum"), "client_p99_sum": cm.get("p99_sum"), "decode_p50": dec.get("decode_ms_p50"), "decode_p99": dec.get("decode_ms_p99"),
            "wire_bytes": dec.get("wire_bytes_p50"), "false_hold": (out.get("false_hold") or {}).get("ratio"),
            "stale_late_p50": st.get("late_ms_p50"), "stale_late_p99": st.get("late_ms_p99"), "stale_late_frac": st.get("late_frac"),
            "app_cpu": g("app", "cpu_mean"), "app_mem_max_mib": g("app", "mem_max_mib"), "db_cpu": g("db", "cpu_mean"), "redis_cpu": g("redis", "cpu_mean"),
            "redis_failures": redis_failures(out.get("app_metrics")),
            "network_bound": bool(identity and rate is not None and rate > plan["judge"]["identity_net_rate"])}


def sse_open(conns, opened, want):
    """열기 단계(하네스 리뷰 루프 2 L2 · INTERFACE §7): sse-opened.json을 쓸 때(t_ms) 준비되지 않은 연결 = 첫 맵이 없거나 그 전에 닫힘. 닫힌 사유로 나눈다 —
    서버 쪽(http 상태 · eof · end · IncompleteRead — sse_side 'server') = 결과(준비 수 · 서버 쪽 수로 보고) · 클라이언트 · 환경 쪽 = sse_hold가 무효로 ·
    첫 맵도 종료도 없음(시한 초과 — err 없음) = 하네스 무효(sse-open-timeout). 기록 연결 수 ≠ 계획 = sse-missing.
    → ({conns, ready, server_side, client_side, waiting, timeout}, 사유 목록)."""
    t = opened.get("t_ms")
    nr = [c for c in conns if c.get("t_snap") is None or (c.get("t_close") is not None and t is not None and c["t_close"] <= t)]
    sides = [sse_side(c.get("err")) for c in nr]
    o = {"conns": len(conns), "ready": len(conns) - len(nr), "server_side": sides.count("server"),
         "client_side": sum(1 for x in sides if x in ("conn", "client")), "waiting": sides.count(None), "timeout": bool(opened.get("timeout"))}
    reasons = []
    if o["timeout"] or o["waiting"]:
        reasons.append("sse-open-timeout")
    if len(conns) != want or opened.get("conns", want) != want:
        reasons.append("sse-missing")
    return o, reasons


SSE_WINDOW_KEYS = ("t_start_ms", "t_opened_ms", "t_write0_ms", "t_write1_ms")


def sse_window_problems(win):
    """sse-window.json 검증(하네스 리뷰 루프 5 codex 3): 필수 시각(t_start ≤ t_opened ≤ t_write0 ≤ t_write1 — PC ms 숫자)이 없거나 순서가 틀리면 문제 목록.
    비면 쓸 수 있다 — 문제가 있으면 rep_summary가 하네스 무효 sse-window-missing(연결당 메모리 · 쓰기 창 CPU · 연결 유지 시각이 틀리거나 빠진다)."""
    if not isinstance(win, dict):
        return ["sse-window.json 없음 · 깨짐"]
    out = [f"{k}: {win.get(k)!r}" for k in SSE_WINDOW_KEYS if not _num(win.get(k))]
    if not out:
        out += [f"{a} > {b}" for a, b in zip(SSE_WINDOW_KEYS, SSE_WINDOW_KEYS[1:]) if win[a] > win[b]]
    return out


def sse_summary(d, plan, rows, srows, reasons):
    import sse19
    o = {}
    opened = _read(d / "sse-opened.json")
    win = _read(d / "sse-window.json")
    o["sse_window_problems"] = sse_window_problems(win)
    if o["sse_window_problems"]:
        reasons.append("sse-window-missing")
        win = {}   # 틀린 시각으로 연결당 메모리 · 쓰기 창 CPU · 연결 유지를 계산하지 않는다(그 칸은 null — 회차는 무효)
    if not opened or not (d / "sse-conns.jsonl").exists() or not (d / "sse-frames.jsonl.gz").exists():
        reasons.append("sse-missing")
        return {"sse": None, "sse_window_problems": o["sse_window_problems"]}
    try:
        conns, frames = sse19.load_sse(d)
    except ArtifactCorrupt as e:   # 잘린 · 깨진 SSE 기록 = 하네스 무효(루프 6 codex 2)
        reasons.append(f"artifact-corrupt:{e.args[0]}")
        return {"sse": None, "sse_window_problems": o["sse_window_problems"]}
    op, opr = sse_open(conns, opened, plan["sse"]["conns"])
    reasons += opr
    ready = [c for c in conns if c.get("t_snap") is not None]
    writes = sse19.writes_of(rows)
    prop = sse19.propagation(conns, frames, writes)
    no_recv = False
    if not writes:   # 쓰기 자체가 없었음 — 전파를 잴 수 없다(하네스 — L2 · 감사 4)
        reasons.append("sse-no-writes")
    elif prop["expected"] == 0:
        # 받아야 할 변경 0 — 모든 연결이 서버 쪽에서 거절 · 종료됐으면 '받을 연결이 없었음'(결과 · 놓친 비율 없음) · 아니면 하네스(sse-no-receivers)
        if conns and all(sse_side(c.get("err")) == "server" for c in conns):
            no_recv = True
        else:
            reasons.append("sse-no-receivers")
    off = (_read(d / "k6-window.json") or {}).get("clock_offset_ms_given") or 0
    hold, hr = sse_hold(conns, ready, win, off)
    reasons += hr
    snap = [c["t_snap"] - c["t_open"] for c in ready]
    mem = None
    if win.get("t_start_ms") and win.get("t_opened_ms"):
        # 연결당 메모리(L10): 열기 전 창 · 모든 연결이 첫 맵을 받은 뒤 창(SSE_MEM_WIN_S — 표본 간격의 2배 이상) — 창 안 앱 메모리 표본 0 = stats-sparse
        wms = plan["judge"].get("sse_mem_win_s", plan19.SSE_MEM_WIN_S) * 1000
        bw = window_stats(srows, win["t_start_ms"] - wms, win["t_start_ms"])["app"]
        aw = window_stats(srows, win["t_opened_ms"], win["t_opened_ms"] + wms)["app"]
        if not bw["n_mem"] or not aw["n_mem"]:
            reasons.append("stats-sparse")
        before, after = bw["mem_p50_mib"], aw["mem_p50_mib"]
        if before is not None and after is not None:
            mem = {"before_mib": before, "after_mib": after, "per_conn_kib": (after - before) * 1024 / op["ready"] if op["ready"] else None,
                   "win_s": wms / 1000, "n_before": bw["n_mem"], "n_after": aw["n_mem"]}
        if win.get("t_write0_ms") and win.get("t_write1_ms"):
            o["resources_write"] = window_stats(srows, win["t_write0_ms"], win["t_write1_ms"])
    sb, so = _read(d / "snap-before.json"), _read(d / "snap-opened.json")
    heap = None
    if isinstance(sb, dict) and isinstance(so, dict) and op["ready"]:
        hb, ha = (sb.get("jvm.memory.used{area:heap}") or {}).get("VALUE"), (so.get("jvm.memory.used{area:heap}") or {}).get("VALUE")
        if hb is not None and ha is not None:
            heap = {"before_mib": hb / 2 ** 20, "after_mib": ha / 2 ** 20, "per_conn_kib": (ha - hb) / 1024 / op["ready"]}
    o["sse"] = {"conns": len(conns), "ready": op["ready"], "open": op, "no_receivers": no_recv, "snap_ms_p50": pct(snap, 50), "snap_ms_p99": pct(snap, 99),
                "snap_bytes_p50": pct([c["snap_bytes"] for c in ready], 50), "container_mem": mem, "heap": heap, "propagation": prop, "hold": hold}
    return o


_SERVER_CLOSE = ("eof", "end", "http ", "IncompleteReadError")


def sse_side(err):
    """SSE 연결이 닫힌 사유(sse19 Conn.err) → None(멈춤 파일로 닫음) · 'server'(서버가 스트림을 닫음 — eof · end(chunked 끝) · IncompleteReadError(조각 도중 EOF) ·
    'http <상태>'(200 아닌 응답)) · 'conn'(OSError 계열 — 연결 실패 · 리셋 · 시간 초과 · 이름 풀이: PC · 링크와 가를 수 없어 환경) · 'client'(그 밖 — 파싱 등 클라이언트)."""
    if not err:
        return None
    e = str(err)
    if e in ("eof", "end") or e.startswith(_SERVER_CLOSE[2:]):
        return "server"
    import builtins
    name = e.split(":", 1)[0].strip()
    t = getattr(builtins, name, None)
    if name == "gaierror" or (isinstance(t, type) and issubclass(t, OSError)):
        return "conn"
    return "client"


def sse_hold(conns, ready, win, off):
    """쓰기 창 동안의 연결 유지(하네스 리뷰 K8): 서버 쪽 종료는 결과(유지 연결 수 · 종료 수로 보고) · 클라이언트 · 환경 쪽 오류만 무효
    (conn = sse-conn-error 환경 · client = sse-client-error 하네스). 시각: sse-window(PC ms) + 시계 차 = 연결 기록(서버 ms)."""
    w0 = (win.get("t_write0_ms") or 0) + off
    w1 = (win.get("t_write1_ms") or 0) + off
    alive = lambda c, t: c["t_snap"] <= t and (c.get("t_close") is None or c["t_close"] >= t)  # noqa: E731
    sides = [(c, sse_side(c.get("err"))) for c in conns]
    inw = lambda c: c.get("t_close") is not None and w0 <= c["t_close"] <= w1  # noqa: E731
    out = {"ready": len(ready), "alive_write0": sum(1 for c in ready if alive(c, w0)), "alive_write1": sum(1 for c in ready if alive(c, w1)),
           "closed_server": sum(1 for _, s in sides if s == "server"), "closed_client": sum(1 for _, s in sides if s in ("conn", "client")),
           "closed_server_in_write": sum(1 for c, s in sides if s == "server" and inw(c)), "closed_client_in_write": sum(1 for c, s in sides if s in ("conn", "client") and inw(c))}
    reasons = (["sse-conn-error"] if any(s == "conn" for _, s in sides) else []) + (["sse-client-error"] if any(s == "client" for _, s in sides) else [])
    return out, reasons


def warmup_check(summary, plan):
    """예열 k6 요약(warmup/k6-summary.json) ↔ 계획(plan.warmup 도착률 × 길이 — 하네스 리뷰 루프 5 codex 1): 조회 반복(iterations{scenario:view0}) ·
    보내지 못한 반복(dropped_iterations{scenario:view0}) · 모자란 비율(short_frac = max(누락, 계획 − 실행) ÷ 계획 · 음수 0 — 루프 6 재점검: k6 iterations는
    끝난 반복만 세고 gracefulStop에 중단된 반복은 실행에도 누락에도 없어, 누락만 보면 실행 0 · 누락 0이 통과한다. 정상 회차는 실행 = 계획 또는 계획 + 1(0초에 1회) ·
    누락 0 → 0 · smoke19-164h 실측). 판정(checked)은 최대 계단 회차만(앱 CPU = plan19.cpu_max() — sse · tfind 포함): 모자란 비율 > WARMUP_DROP_MAX = short.
    그 아래 계단은 기록만(작은 앱 CPU는 JIT 컴파일이 예열 CPU를 먹어 누락이 정상 — plan19 주석의 실측).
    고르는 사용자(pick — 예열 쓰기 w/s × 길이 · 하네스 리뷰 루프 6 codex 1)도 같은 대조 · 같은 상한(pick 칸): 모자란 비율 > 상한이거나 계획이 있는데 pick 반복 ·
    누락 지표가 둘 다 없으면(실행을 확인하지 못함) short — 선점 · 해제 · 캐시 무효화 경로를 데우지 않은 셀을 다른 셀과 같은 조건으로 집계하지 않는다(M2).
    요약이 없거나 조회 반복 수가 없으면 missing."""
    def short_frac(planned, it, drop):   # 계획 대비 모자란 몫 — 실행 지표가 없으면 실행 0으로 본다
        return max(drop or 0, planned - (it or 0), 0) / planned if planned else None

    w = plan.get("warmup") or {}
    planned = round(float(w.get("rate") or 0) * float(w.get("s") or 0))
    it = _mv(summary, "iterations{scenario:view0}", "count")
    drop = _mv(summary, "dropped_iterations{scenario:view0}", "count") or 0
    lim = plan["judge"].get("warmup_drop_max", plan19.WARMUP_DROP_MAX)
    cpus = plan.get("cpus")
    checked = cpus is not None and float(cpus) >= float(plan19.cpu_max())
    frac = drop / planned if planned else None
    sfrac = short_frac(planned, it, drop)
    p_planned = round(float(w.get("w") or 0) * float(w.get("s") or 0))
    p_it = _mv(summary, "iterations{scenario:pick}", "count")
    p_drop = _mv(summary, "dropped_iterations{scenario:pick}", "count")
    p_frac = (p_drop or 0) / p_planned if p_planned else None
    p_sfrac = short_frac(p_planned, p_it, p_drop)
    p_bad = bool(p_planned) and ((p_it is None and p_drop is None) or p_sfrac > lim)
    pick = {"planned": p_planned, "iterations": p_it, "dropped": p_drop, "drop_frac": p_frac, "short_frac": p_sfrac,
            "short": bool(checked and isinstance(summary, dict) and p_bad)}
    view_short = bool(checked and it is not None and sfrac is not None and sfrac > lim)
    return {"planned": planned, "iterations": it, "dropped": drop, "drop_frac": frac, "short_frac": sfrac, "limit": lim, "checked": checked,
            "missing": not isinstance(summary, dict) or it is None, "short": view_short or pick["short"], "pick": pick}


def _gz_lines(p):
    """gzip 텍스트 파일의 줄 목록 — 없거나 깨지면 []."""
    try:
        with gzip.open(p, "rt", errors="replace") as f:
            return f.read().splitlines()
    except READ_ERRORS:   # 관측(GC 로그 — 판정 무관): 깨진 gzip(zlib.error 포함 — 루프 6 codex 2)도 결측
        return []


_GC_TIME = re.compile(r"^\[(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d+[+-]\d{4})\]")
_GC_CYCLE = re.compile(r"GC\((\d+)\) (Minor|Major|Garbage) Collection \(([^)]*)\)(.*)$")
_GC_PAUSE = re.compile(r"GC\(\d+\) .*\bPause\b.*?([\d.]+)ms\s*$")


def _gc_ms(line):
    m = _GC_TIME.match(line)
    if not m:
        return None
    from datetime import datetime
    try:
        return datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S.%f%z").timestamp() * 1000
    except ValueError:
        return None


def gc_summary(lines, windows, cap=500):
    """관측(Q/A 42 · CS-1 — 판정에 쓰지 않음): 앱 GC 로그(-Xlog:gc*,safepoint:…:time,uptime,level,tags — ADR-009 compose · 세대형 ZGC) →
    주기(끝 줄 'GC(n) Minor|Major Collection (원인) … 크기 … <초>s' — 시작 = [gc,start] 줄 시각 · 없으면 끝 − 걸린 시간) · 멈춤('… Pause … <ms>ms').
    windows = 판정 구간 [(시작, 끝)] 서버 ms(PC ms + 시계 차). → {missing, log_cycles{minor, major, other}(로그 전체), cycles(판정 구간과 겹친 주기),
    max_pause_ms(판정 구간 안 멈춤 최대), in_window[[시작 ms, 끝 ms, 종류, 원인, 걸린 ms]](cap개까지 · 잘렸으면 truncated)}."""
    starts, cycles, pauses = {}, [], []
    for line in lines:
        t = _gc_ms(line)
        if t is None:
            continue
        m = _GC_CYCLE.search(line)
        if m:
            n, kind, cause, tail = m.groups()
            kind = {"Minor": "minor", "Major": "major"}.get(kind, "other")
            dur = re.search(r"([\d.]+)s\s*$", tail)
            if "->" in tail and dur:
                d_ms = float(dur.group(1)) * 1000
                cycles.append([starts.get(n, t - d_ms), t, kind, cause, d_ms])
            else:
                starts[n] = t
            continue
        m = _GC_PAUSE.search(line)
        if m:
            pauses.append((t, float(m.group(1))))
    inw = lambda a, b: any(a <= y and b >= x for x, y in windows)  # noqa: E731
    win_cycles = [c for c in cycles if inw(c[0], c[1])]
    cnt = lambda xs: {k: sum(1 for c in xs if c[2] == k) for k in ("minor", "major", "other")}  # noqa: E731
    wp = [v for t, v in pauses if inw(t, t)]
    return {"missing": not cycles and not pauses, "log_cycles": cnt(cycles), "cycles": cnt(win_cycles), "max_pause_ms": max(wp) if wp else None,
            "pauses_in_window": len(wp), "in_window": win_cycles[:cap], "truncated": len(win_cycles) > cap}


THROTTLE_KEYS = ("usage_usec", "nr_periods", "nr_throttled", "throttled_usec")


def throttle_parse(raw):
    """timeline-throttle.jsonl 한 줄의 raw(run19 throttle_line19 — '== <역할>' · 'path <cpu.stat 경로>' · cgroup v2 cpu.stat '키 값' 줄) → {역할: {키: 정수, path}}.
    경로를 못 찾은 역할(cpu.stat 없음 · 읽기 불가)은 빠진다."""
    out, cur = {}, None
    for line in str(raw or "").splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] == "==":
            cur = parts[1]
            continue
        if cur is None or len(parts) != 2:
            continue
        if parts[0] == "path":
            out.setdefault(cur, {})["path"] = parts[1]
        elif parts[0] in THROTTLE_KEYS and parts[1].isdigit():
            out.setdefault(cur, {})[parts[0]] = int(parts[1])
    return {r: v for r, v in out.items() if all(k in v for k in THROTTLE_KEYS)}


def throttle_summary(lines, windows, load_win, roles=("app", "db"), cap=300):
    """관측(Q/A 42 · CS-1 — 판정에 쓰지 않음): 앱 · DB 컨테이너 cgroup cpu.stat 표본(PC ms) → 역할마다 {missing, path, 부하 창 증가(nr_periods_delta ·
    nr_throttled_delta · throttled_ms_delta · usage_cores_mean), by_window[판정 구간마다 같은 칸], increments[[t_ms, d_nr_throttled, d_throttled_ms]](스로틀이 늘어난
    표본 간격 — 부하 창 안 · cap개까지)}. 증가 = 구간 안 마지막 표본 − 처음 표본(표본 2개 미만이면 None). missing = 표본이 없는 역할 목록."""
    xs = sorted(((x["t_ms"], throttle_parse(x.get("raw"))) for x in lines if _num(x.get("t_ms"))), key=lambda v: v[0])

    def delta(series, a, b):
        ps = [(t, v) for t, v in series if a <= t <= b]
        if len(ps) < 2:
            return {"n": len(ps), "nr_periods_delta": None, "nr_throttled_delta": None, "throttled_ms_delta": None, "usage_cores_mean": None}
        (t0, v0), (t1, v1) = ps[0], ps[-1]
        return {"n": len(ps), "nr_periods_delta": v1["nr_periods"] - v0["nr_periods"], "nr_throttled_delta": v1["nr_throttled"] - v0["nr_throttled"],
                "throttled_ms_delta": (v1["throttled_usec"] - v0["throttled_usec"]) / 1000,
                "usage_cores_mean": (v1["usage_usec"] - v0["usage_usec"]) / 1000 / (t1 - t0) if t1 > t0 else None}
    out, missing = {}, []
    for r in roles:
        series = [(t, v[r]) for t, v in xs if r in v]
        if not series:
            out[r] = {"missing": True}
            missing.append(r)
            continue
        a, b = load_win if load_win else (series[0][0], series[-1][0])
        inc = [[t1, v1["nr_throttled"] - v0["nr_throttled"], (v1["throttled_usec"] - v0["throttled_usec"]) / 1000]
               for (t0, v0), (t1, v1) in zip(series, series[1:]) if a <= t1 <= b and v1["nr_throttled"] > v0["nr_throttled"]]
        out[r] = {"missing": False, "path": series[-1][1].get("path"), **delta(series, a, b),
                  "by_window": [{"t0": wa, "t1": wb, **delta(series, wa, wb)} for wa, wb in windows], "increments": inc[:cap], "truncated": len(inc) > cap}
    out["missing"] = missing
    return out


DELTA_METRICS = ("seat.seatmap.requests", "seat.seatmap.redis.failures", "seat.seatmap.signal.failures", "jvm.gc.pause")   # 증가량을 내는 지표
JUDGED_METRICS = ("seat.seatmap.requests", "seat.seatmap.redis.failures", "seat.seatmap.signal.failures")   # 판정 · 보고에 쓰는 지표 — 조회 실패 = metrics-missing
#   (smoke19-164f 뒤: jvm.gc.pause · jvm.memory.used · jvm.compilation.time은 관측 — 조회 실패는 _observe_missing에 표시만 · 무효 아님)


def app_metric_delta(before, after):
    """앱 지표 스냅숏 차(after − before) — 좌석 맵 요청 수(mode · source 태그) · Redis 실패(op) · 푸시 신호 실패 · GC 멈춤 수 · 시간.
    결측(하네스 리뷰 루프 4 P4 · codex 4) = 스냅숏의 _failed(조회 실패 — 404 '등록되지 않음'이 아닌 오류)에 든 지표 · 부하 전에 값이 있었는데 부하 뒤 값이
    없는 지표(카운터는 등록 해제되지 않는다). 부하 전에 없던 태그(부하 뒤에만 생긴 값)는 0에서의 증가로 본다(결측 아님).
    → _missing = 그중 JUDGED_METRICS(판정 · 보고 — rep_summary가 metrics-missing으로 · 그 지표는 증가량을 내지 않는다) ·
      _observe_missing = 그 밖(gc · memory · compilation 등 관측 — 표시만 · 무효 아님 · smoke19-164f 오탐 뒤)."""
    if not isinstance(before, dict) or not isinstance(after, dict):
        return None
    failed = set(before.get("_failed") or []) | set(after.get("_failed") or [])
    failed |= {k for k, v in before.items() if not k.startswith("_") and isinstance(v, dict) and not isinstance(after.get(k), dict)}
    missing = {k for k in failed if k.startswith(JUDGED_METRICS)}
    out = {}
    for k, v in after.items():
        if not isinstance(v, dict) or not k.startswith(DELTA_METRICS) or k in failed:
            continue
        b = before.get(k) if isinstance(before.get(k), dict) else {}
        out[k] = {s: round(x - (b.get(s) or 0), 6) for s, x in v.items() if s in ("COUNT", "TOTAL_TIME")}
    out["_missing"] = sorted(missing)
    out["_observe_missing"] = sorted(failed - missing)
    return out

# ---- 캠페인 -----------------------------------------------------------------------------------------------------------------------
def _med(xs):
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else None


def _med_inf(xs):
    """순위 중앙값 — None(무한대: 실패한 선점 · 판정 표본 없음)을 무한대로 둔 채(하네스 리뷰 루프 2 L7 — 조용히 빼지 않는다). → (값 또는 None, 무한대인가)."""
    if not xs:
        return None, False
    m = statistics.median([math.inf if x is None else x for x in xs])
    return (None, True) if math.isinf(m) else (m, False)


def _rng(xs):
    xs = [x for x in xs if x is not None]
    return [min(xs), max(xs)] if xs else None


def _status(p):
    try:
        return (Path(p) / "status").read_text().strip()
    except OSError:
        return ""


def attempts_of(rep_dir):
    """자리 폴더 rep<k>의 시도 status 목록(시도 순서 — rep<k>.attempt<n>들 다음 rep<k>). 폴더가 없으면 []."""
    d = Path(rep_dir)
    olds = sorted(d.parent.glob(d.name + ".attempt*"), key=lambda p: int(p.name.rsplit("attempt", 1)[1]) if p.name.rsplit("attempt", 1)[1].isdigit() else 0)
    hist = [_status(p) for p in olds]
    if d.is_dir():
        hist.append(_status(d))
    return hist


def plan_mismatch(rep_dir, stage, cell, rep, cpus=None):
    """회차 계획 대조(하네스 리뷰 루프 3 codex 1 — 계단 상태 · 캠페인 재개 전): 그 회차 폴더의 plan.json = plan19.render(단계, 셀, rep, cpus) 그대로
    (smoke · over · local 칸 없음 · 거짓)이고 meta.json의 단계 · 셀 · rep · 앱 CPU(· 자리)가 같고 smoke · local이 참이 아니어야 한다.
    → 어긋난 칸 목록(비면 고정 계획과 같음) — 스모크 · 다른 부하 · 길이 · 셀 · CPU · rep 회차가 본 캠페인 결과에 섞이지 않게(하네스 무효 plan-mismatch)."""
    d = Path(rep_dir)
    plan, meta = _read(d / "plan.json"), _read(d / "meta.json")
    out = []
    if not isinstance(plan, dict):
        return ["plan.json 없음 · 깨짐"]
    if not isinstance(meta, dict):
        out.append("meta.json 없음 · 깨짐")
        meta = {}
    try:
        want = json.loads(json.dumps(plan19.render(stage, cell, int(rep), cpus=cpus if stage == "resource" else None)))
    except (SystemExit, ValueError, TypeError) as e:
        return [f"고정 계획을 렌더하지 못함: {e}"]
    for k in ("smoke", "over", "local"):
        if plan.get(k):
            out.append(f"plan.{k} = {plan[k]!r}")
    for k in sorted(set(want) | set(plan) - {"smoke", "over", "local"}):
        if plan.get(k) != want.get(k):
            out.append(f"plan.{k}: 기대 {str(want.get(k))[:60]} · 실제 {str(plan.get(k))[:60]}")
    for k in ("smoke", "local"):
        if meta.get(k):
            out.append(f"meta.{k} = {meta[k]!r}")
    for k, w in (("stage", stage), ("cell", cell), ("rep", int(rep)), ("slot", want["slot"])):
        if k in meta and meta[k] != w or (k != "slot" and k not in meta and meta):
            out.append(f"meta.{k}: 기대 {w!r} · 실제 {meta.get(k)!r}")
    mc = meta.get("app_cpus", meta.get("cpus"))
    try:
        if meta and float(mc) != float(want["cpus"]):
            out.append(f"meta.app_cpus: 기대 {want['cpus']:g} · 실제 {mc!r}")
    except (TypeError, ValueError):
        out.append(f"meta.app_cpus: 기대 {want['cpus']:g} · 실제 {mc!r}")
    return out


def _slot_args(rep_dir):
    """resource 자리 폴더 <셀>/c<앱 CPU>/rep<k> → (셀, rep, cpus) · 모양이 다르면 None."""
    d = Path(rep_dir)
    try:
        return d.parent.parent.name, int(d.name[3:]), float(d.parent.name[1:])
    except ValueError:
        return None


def stair_state(rep_dir):
    """자리(셀 · 앱 CPU · 회차)의 상태: None(아직 안 잼) · 'pass' · 'fail'(유효 회차의 판정) · 'retry'(무효 — 재측정 남음) · 'stuck'(재측정 상한 소진) · 'defect'.
    status ok여도 plan.json · meta.json이 고정 계획과 다르면(plan_mismatch) 하네스 무효로 센다(하네스 리뷰 루프 3 codex 1).
    재측정 규칙 = campaign19.sh와 같다: 마지막 시도의 분류(env · harness)가 앞 시도들에서 RETRY_PER_KIND번 미만이면 재측정."""
    hist = attempts_of(rep_dir)
    if not hist:
        return None
    last = hist[-1]
    k = kind_of(last)
    sa = _slot_args(rep_dir)
    if k == "valid" and sa is not None and plan_mismatch(rep_dir, "resource", sa[0], sa[1], sa[2]):
        k = "harness"   # 고정 계획과 다른 회차(스모크 · 다른 부하 · 길이 · 셀 · CPU · rep — codex 1) = 하네스 무효 plan-mismatch(재측정 · 결과에 넣지 않음)
    if k == "valid":
        s = _read(Path(rep_dir) / "summary19.json")
        p = (s.get("resource") or {}).get("pass") if isinstance(s, dict) else None
        if isinstance(p, bool):
            return "pass" if p else "fail"
        k = "harness"   # status ok인데 요약이 없거나 깨짐 = 하네스 무효(하네스 리뷰 K5 — 재측정)
    if k == "defect":
        return "defect"
    # 앞 시도 중 status ok는 요약 결손으로 재측정된 것(하네스 무효로 센다)
    used = sum(1 for x in hist[:-1] if (kind_of(x) if kind_of(x) != "valid" else "harness") == k)
    return "retry" if used < RETRY_PER_KIND else "stuck"


def rep_dir_of(root, cell, cpus, rep):
    return Path(root) / plan19.slot_of("resource", cell, float(cpus)) / f"rep{rep}"


def climb_state(root, rep, cell, ladder=None):
    """자원 계단 자리(회차, 셀)의 오르기 상태 — plan19.climb에 유효 결과(pass · fail)와 stuck만 넣는다. 다음 계단이 'retry'면 같은 계단 재측정.
    네트워크에 막힌 셀(plan19.net_bound — Q/A 31)은 최대 계단 하나만 오른다(plan19.ladder_of)."""
    ladder = plan19.ladder_of(cell, ladder)
    states = {c: stair_state(rep_dir_of(root, cell, c, rep)) for c in ladder}
    final = {c: s for c, s in states.items() if s in ("pass", "fail", "stuck")}
    cl = plan19.climb(final, ladder)
    return {**cl, "states": states}


def next_action(root, rep, cell, ladder=None):
    """'run <c> <시도>' | 'done defect:<c>' | 'done[ stuck:<c,…>][ skipped:<c,…>][ skipped_stuck:<c,…>][ net_bound:<c,…>]'
    (skipped = 통과한 계단 위라 측정 안 함 · net_bound = 네트워크에 막혀 최대 계단만 재고 재지 않는 계단 — Q/A 31)."""
    cs = climb_state(root, rep, cell, ladder)
    full = list(ladder or plan19.CPU_STEPS)
    nb = [c for c in full if c not in plan19.ladder_of(cell, full)]
    defect = [c for c, s in cs["states"].items() if s == "defect"]
    if defect:
        return f"done defect:{defect[0]:g}"
    c = cs["next"]
    if c is not None:
        return f"run {c:g} {len(attempts_of(rep_dir_of(root, cell, c, rep))) + 1}"
    stuck = [c for c, s in cs["states"].items() if s == "stuck"]
    j = lambda xs: ",".join(f"{x:g}" for x in xs)  # noqa: E731
    return " ".join(["done"] + ([f"stuck:{j(stuck)}"] if stuck else []) + ([f"skipped:{j(cs['skipped'])}"] if cs["skipped"] else [])
                    + ([f"skipped_stuck:{j(cs['skipped_stuck'])}"] if cs["skipped_stuck"] else []) + ([f"net_bound:{j(nb)}"] if nb else []))


RES_KEYS = ("view_p50", "view_p99", "client_p50_sum", "client_p99_sum", "decode_p50", "decode_p99", "wire_bytes", "false_hold", "stale_late_p50", "stale_late_p99",
            "stale_late_frac", "hold_p99", "err_rate", "app_cpu", "app_mem_max_mib", "db_cpu", "redis_cpu", "redis_failures")
# 화면 나이 · 클라이언트 시간은 판정 실패(pass = false) 회차를 빼고 중앙값 · 범위를 낸다 — 실패 회차 값은 <키>_failed에 따로(하네스 리뷰 K11 · INTERFACE §4)
PASS_ONLY_KEYS = ("client_p50_sum", "client_p99_sum", "decode_p50", "decode_p99", "stale_late_p50", "stale_late_p99", "stale_late_frac")
# 값 없음(None) = 무한대인 지표(실패한 선점 = 무한대 p99 · 판정 표본 없음) — 중앙값에서 무한대로 유지한다(하네스 리뷰 루프 2 L7). 그 밖 지표는 값 없는 회차 수를 <키>_none에
INF_KEYS = ("view_p50", "view_p99", "hold_p99")
SKIP_NOTE = "통과한 계단 위라 측정 안 함"
SKIP_STUCK_NOTE = "무효로 남은 계단 위라 측정 안 함"
NET_NOTE = "네트워크에 막혀 측정 안 함(최대 계단만)"
EST_NOTE = "추정(선형 — c(T) × D ÷ T · 캐시 방식은 실제로 선형보다 유리할 수 있음 · 앱 한 대가 아니라 총 코어)"
CT_STATUS = {"ok": "ok", "incomplete": "계단 미완", "stuck": "무효로 남은 계단 있음", "max-fail": "최대 계단 실패 — D 추정 불가",
             "no-common-pass": "3회 모두 통과한 계단 없음 — D 추정 불가",
             "net-bound": "네트워크에 막힘"}


def cell_estimate(state, needed, rate, net_bound, all_top_fail=None):
    """방식 한 줄의 c(T) · D 추정 필요 코어(Q/A 30 · 31). c(T) = needed(3회 모두 통과한 가장 작은 계단) — 계단을 다 잰(state ok) 방식만 ·
    네트워크에 막힌 셀은 c(T) · D 추정 없음 · 최대 계단 실패(needed 없음)도 D 추정 불가. T = 잰 부하(rate — 없으면 plan19.T_RATE).
    D 추정 필요 코어 = c(T) × D ÷ T(선형 추정). → {c_t, d_est_cores, ct_status, ct_status_text, t_rate, d_rate, est_note?}."""
    t = rate if rate is not None else plan19.T_RATE
    if net_bound:
        st = "net-bound"
    elif state != "ok":
        st = state if state in ("stuck", "incomplete") else "incomplete"
    elif needed is None:
        # 모든 회차가 최대 계단에서 어김 = max-fail(Q/A 36) · 일부 회차만 어겼는데 3회 모두 통과한 계단이 없음 = no-common-pass(Q/A 29 — D 추정 불가)
        st = "no-common-pass" if all_top_fail is False else "max-fail"
    else:
        st = "ok"
    c_t = needed if st == "ok" else None
    out = {"c_t": c_t, "d_est_cores": (c_t * plan19.D_RATE / t) if c_t is not None and t else None, "ct_status": st, "ct_status_text": CT_STATUS[st],
           "t_rate": t, "d_rate": plan19.D_RATE}
    if out["d_est_cores"] is not None:
        out["est_note"] = EST_NOTE
    return out


def needed_rule(needed_by_rep):
    """3회의 필요 자원(회차마다 처음 통과한 계단 · 못 찾으면 None) → 방식의 필요 자원.
    needed = 3회 모두 통과한 가장 작은 계단(= 회차별 값의 최댓값 — '문제없이 처리'의 보수 기준 · 위 계단은 통과로 본다(계단을 건너뛴 전제와 같다)) ·
    한 회차라도 최대 계단에서도 못 지키면 None('이 서버로 불가'). needed_median = 3회 중앙값(참고 — None은 무한대로) · agree = 3회가 같은가."""
    vals = list(needed_by_rep)
    inf = float("inf")
    srt = sorted(inf if v is None else v for v in vals)
    med = srt[len(srt) // 2] if srt else None
    return {"needed": None if (not vals or any(v is None for v in vals)) else max(vals),
            "needed_median": None if med in (None, inf) else med, "agree": len(set(vals)) <= 1}


def resource_table(root, reps=None, ladder=None):
    """<resource 단계 폴더> → 방식별 {state, rate, needed_by_rep, needed, needed_median, agree, nonmonotonic, per_c{c: 계단 칸}, at_max{지표 중앙값 · _range}}.
    계단 칸 = {measured(유효 회차 수), pass, fail, skipped_reps(SKIP_NOTE), skipped_stuck_reps, stuck_reps, 지표 중앙값 · _range}."""
    root = Path(root)
    ladder = list(ladder or plan19.CPU_STEPS)
    reps = reps or plan19.REPS
    top = ladder[-1]
    table = {}
    for cell in [c["name"] for c in plan19.CELLS]:
        nb = plan19.net_bound(cell)
        per_c = {c: {"measured": 0, "pass": 0, "fail": 0, "skipped_reps": [], "skipped_stuck_reps": [], "stuck_reps": [], "plan_mismatch_reps": [], "_rows": []}
                 for c in ladder}
        needed_by_rep, rep_done, done, any_run, nonmono, top_fail = [], [], True, False, [], []
        for k in range(1, reps + 1):
            cs = climb_state(root, k, cell, ladder)   # 네트워크에 막힌 셀은 최대 계단만(plan19.ladder_of)
            any_run = any_run or any(s is not None for s in cs["states"].values())
            k_done = cs["next"] is None and not any(s == "defect" for s in cs["states"].values())
            done = done and k_done
            rep_done.append(k_done)
            needed_by_rep.append(cs["needed"])
            for c in cs["skipped"]:
                per_c[c]["skipped_reps"].append(k)
            for c in cs["skipped_stuck"]:
                per_c[c]["skipped_stuck_reps"].append(k)
            for c, s in cs["states"].items():
                rd = rep_dir_of(root, cell, c, k)
                if s is not None and kind_of(_status(rd)) == "valid" and plan_mismatch(rd, "resource", cell, k, c):
                    per_c[c]["plan_mismatch_reps"].append(k)   # 마지막 시도가 고정 계획과 다름(codex 1) — 결과에 넣지 않음
                if s == "stuck":
                    per_c[c]["stuck_reps"].append(k)
                if s in ("pass", "fail"):
                    per_c[c]["measured"] += 1
                    per_c[c][s] += 1
                    row = (_read(rep_dir_of(root, cell, c, k) / "summary19.json") or {}).get("resource") or {}
                    per_c[c]["_rows"].append(row)
            if cs["states"].get(top) == "fail":
                top_fail.append(k)  # 최대 계단 어김(Q/A 36 — 모든 회차면 max-fail · 일부면 '단조 아님' 표지)
            if cs["needed"] is not None and cs["needed"] != top and cs["states"].get(top) == "fail":
                nonmono.append(k)   # 아래 계단에서 통과했는데 최대 계단에서 어김 — 단조 가정이 깨진 회차(표에 '단조 아님')
        if not any_run:
            continue
        rate = None
        for c in ladder:
            rows = per_c[c].pop("_rows")
            for key in RES_KEYS:
                use = [r for r in rows if r.get("pass") is True] if key in PASS_ONLY_KEYS else rows
                xs = [r.get(key) for r in use]
                per_c[c][key], per_c[c][key + "_range"] = _med(xs), _rng(xs)
                per_c[c][key + "_none"] = sum(1 for x in xs if x is None)   # 값 없는 회차 수(조용히 빼지 않는다 — L7)
                if key in INF_KEYS:
                    per_c[c][key], per_c[c][key + "_inf"] = _med_inf(xs)
                if key in PASS_ONLY_KEYS:
                    per_c[c][key + "_failed"] = _med([r.get(key) for r in rows if r.get("pass") is not True])
            per_c[c]["network_bound"] = any(r.get("network_bound") for r in rows)
            rate = rate if rate is not None else next((r.get("rate") for r in rows if r.get("rate") is not None), None)
            if nb and c != top:
                per_c[c]["note"] = NET_NOTE
            elif per_c[c]["skipped_reps"]:
                per_c[c]["note"] = SKIP_NOTE
            elif per_c[c]["skipped_stuck_reps"]:
                per_c[c]["note"] = SKIP_STUCK_NOTE
        stuck = any(per_c[c]["stuck_reps"] for c in ladder)
        rule = needed_rule(needed_by_rep)   # Q/A 29 · 36: 필요 자원 = 3회 모두 통과한 가장 작은 계단
        all_top_fail = len(top_fail) == reps
        if all_top_fail:
            rule["needed"] = None   # 모든 회차가 최대 계단에서 어김 → max-fail(c(T) · D 추정 없음 · 후보 제외 — Q/A 31 · 36)
        row = {"state": "ok" if done and not stuck else ("stuck" if done else "incomplete"), "rate": rate, "needed_by_rep": needed_by_rep, "rep_done": rep_done,
               **rule, "nonmonotonic_reps": nonmono, "top_fail_reps": top_fail, "max_fail_reps": top_fail if all_top_fail else [],
               "max_step_flag": f"최대 계단 어김 — 단조 아님(rep {top_fail})" if top_fail and not all_top_fail else None,
               "network_bound": nb, "per_c": {f"{c:g}": v for c, v in per_c.items()},
               "at_max": {k: v for k, v in per_c[top].items() if k in RES_KEYS or k.endswith(("_range", "_failed", "_none", "_inf"))
                          or k in ("measured", "pass", "fail", "network_bound")}}
        row.update(cell_estimate(row["state"], row["needed"], rate, nb, all_top_fail))
        if nb:   # Q/A 32 — 회선 아래 부하로 잰 값 · T에서의 판정은 계산
            row["rate_note"] = (f"잰 부하 {rate:g}/s(Q/A 32 — 회선 아래 · 최대 계단만)" if rate is not None else f"잰 부하 없음(계획 {plan19.IDENTITY_MEASURE_RATE}/s)") + \
                f" · T {plan19.T_RATE}/s에서는 네트워크에 막힘(계산 — {plan19.T_RATE} × 약 {plan19.IDENTITY_BODY_MB:g}MB ≈ {plan19.T_RATE * plan19.IDENTITY_BODY_MB:g}MB/s > 125MB/s)"
        elif rate is not None and rate != plan19.T_RATE:
            row["rate_note"] = f"잰 부하 {rate:g}/s ≠ 계획 T {plan19.T_RATE}/s(스모크 등 — D 추정은 잰 부하로 나눔)"
        if nb:
            row["verdict"] = plan19.net_bound_reason()   # 계획 T 기준(네트워크에 막힘은 계획 단계 판정 — 잰 부하는 rate_note)
        elif row["ct_status"] == "max-fail" and any(v is not None for v in needed_by_rep):
            # 모든 회차가 최대 계단만 어기고 아래 계단에서는 처음 통과가 있음(하네스 리뷰 루프 5 Opus 1) — 후보 제외(Q/A 36)는 유지 · verdict는 사실대로 ·
            # 회차별 처음 통과로 계산한 D 추정(partial_pass — 최소 c)이 고른 방식 이하이면 decide_resource가 사람 확인(P5와 같은 처리)
            low = " · ".join(f"c{v:g}" if v is not None else "없음" for v in needed_by_rep)
            row["verdict"] = f"최대 계단 {len(top_fail)}회 어김 — 아래 계단 {low} 통과(회차별 처음 통과) · 단조 아님 · D 추정 불가 · 후보 제외"
            row["partial_pass"] = partial_pass(row)
            pp = row["partial_pass"]
            row["partial_flag"] = (f"아래 계단 통과(rep {pp['reps']} — 최소 c(T) {pp['min_c']:g} · D 추정 {_cores(pp['d_est_cores'])}(추정)) — 고른 방식 이하면 사람 확인")
        elif row["ct_status"] == "max-fail":
            row["verdict"] = f"최대 계단 실패(모든 회차 rep {top_fail}) — 이 서버로 T를 못 버팀 · D 추정 불가 · 후보 제외"
        elif row["ct_status"] == "no-common-pass":
            row["verdict"] = f"3회 모두 통과한 계단 없음(회차별 {needed_by_rep}) — D 추정 불가"
            row["partial_pass"] = partial_pass(row)   # 루프 4 P5(Q/A 36 취지) — 통과한 회차들의 최소 c(T) · 그 D 추정(판정이 사람 확인으로 갈지 decide_resource가 본다)
            if row["partial_pass"]:
                row["partial_flag"] = (f"일부 회차 통과(rep {row['partial_pass']['reps']} — 최소 c(T) {row['partial_pass']['min_c']:g} · "
                                       f"D 추정 {_cores(row['partial_pass']['d_est_cores'])}(추정)) — 고른 방식 이하면 사람 확인")
        table[cell] = row
    return table


def _cores(x):
    """D 추정 필요 코어 표시(T 300 — c × 40000 ÷ 300은 대개 나누어떨어지지 않는다): 소수 첫째 자리(정수면 정수) · 값은 JSON에 그대로."""
    return "-" if x is None else f"{round(x, 1):g}"


def partial_pass(row):
    """회차별 처음 통과가 있는데 후보에서 빠진 방식 — no-common-pass(한 회차 이상이 어느 계단으로도 못 지킴) · 모든 회차가 최대 계단만 어긴 max-fail(루프 5 Opus 1)의
    '통과한 회차들'의 최소 c(T) ·
    그 D 추정 필요 코어(c × D ÷ T — 선형 추정) · 통과 회차 목록(하네스 리뷰 루프 4 P5). 통과 회차가 없으면 None."""
    by = row.get("needed_by_rep") or []
    reps = [i + 1 for i, v in enumerate(by) if v is not None]
    if not reps:
        return None
    c = min(v for v in by if v is not None)
    t = row.get("rate") if row.get("rate") is not None else plan19.T_RATE
    return {"min_c": c, "d_est_cores": c * plan19.D_RATE / t if t else None, "reps": reps}


def _rank(name):
    c = plan19.CELL[name]
    return (plan19.MODE_RANK[c["mode"]], 0 if c["mode"] == "none" else plan19.FORM_RANK[c["cache_form"]])


def _multiple(table, name):
    """자원 배수(Q/A 31) = 같은 전송 형태 캐시 없음(none-<전송>)의 D 추정 필요 코어 ÷ 그 방식의 D 추정 필요 코어. 캐시 없음이 D 추정 불가(최대 계단 실패 ·
    네트워크에 막힘 · 계단 미완)면 '캐시 없음 불가'."""
    ref = "none-" + plan19.CELL[name]["transfer"]
    rd, d = (table.get(ref) or {}).get("d_est_cores"), table[name].get("d_est_cores")
    if rd is None:
        return {"ref": ref, "value": None, "text": f"캐시 없음 불가({ref}: {(table.get(ref) or {}).get('ct_status_text', '없음')})"}
    return {"ref": ref, "value": rd / d, "text": f"{rd / d:.2f}배({ref} {_cores(rd)} ÷ {name} {_cores(d)} — 추정)"}


def decide_resource(table):
    """Q/A 31 판정(Q/A 26을 바꿈 · 값은 plan19 — 결과를 본 뒤 바꾸지 않는다):
    · 방식이 빠졌거나 계단을 다 못 잰 방식(state ≠ ok)이 있으면 판정하지 않는다(incomplete). 단 판정 후보가 될 수 없는 셀(네트워크에 막힌 identity — 계획 단계에서
      제외)만 stuck이면 판정을 잠정(provisional)으로 계산하되 캠페인 상태는 미완(campaign_state incomplete — 그 셀도 최대 계단 3회를 재야 한다 · 감사 2 · L11).
    · D 추정 필요 코어(c(T) × D ÷ T)가 있는 방식만 후보 — 네트워크에 막힌 셀(network-bound) · 최대 계단 실패(max-step-fail — D 추정 불가)는 뺀다.
      캐시 없음(none)도 같은 후보다('캐시 없음이 통과하면 캐시 불필요' 규칙은 없앴다).
    · 최대 계단의 헛선점이 같은 전송 형태 none 대비 +DECIDE_FALSE_HOLD_PP%p 안 → D 추정 필요 코어 최소 → 동률이면 더 단순한 쪽
      (none < ttl < event < redis · bytes와 objects 동률이면 objects 아님). 그래도 여럿이면 best = None(사람이 정함 — tied · simplest에 남김).
    · 자원 배수(multiple) = 캐시 없음의 D 추정 필요 코어 ÷ 고른 방식의 그것(캐시 없음이 D 추정 불가면 '캐시 없음 불가').
    · 헛선점 값이 없거나 결측 회차가 있으면(기준 none 포함) 그 방식은 '판정 불가'(undecided) — 그런 방식이 후보 최소 이하의 D 추정 코어면 결론을 내지 않는다(codex 2).
    · 고른 방식에 '최대 계단 어김 — 단조 아님' 표지가 있으면 best = None · flagged_best · rule needs-human(Q/A 36).
    · 일부 회차만 통과한 방식(no-common-pass — 후보 제외) · 모든 회차가 최대 계단만 어기고 아래 계단 통과가 있는 방식(max-fail — 후보 제외 · 루프 5 Opus 1)의
      통과 회차 최소 c(T) D 추정이 후보 최소 이하(후보가 없으면 언제나)이고 헛선점이 상한 밖이 아니면
      best = None · flagged_partial · rule needs-human(하네스 리뷰 루프 4 P5 — 조용히 빼지 않는다).
    rule: incomplete · least-d-cores · needs-human(사람 확인) · undecidable(헛선점 결측으로 판정 불가) · no-candidate(헛선점 상한을 실제로 모두 넘음) ·
    impossible(D 추정이 되는 방식 없음)."""
    names = [c["name"] for c in plan19.CELLS]
    out = {"rule": None, "best": None, "candidates": [], "rejected": {}, "tied": [], "simplest": [], "t_rate": plan19.T_RATE, "d_rate": plan19.D_RATE,
           "est_note": EST_NOTE, "provisional": False, "campaign_state": "complete"}
    missing = [n for n in names if n not in table]
    bad = [n for n in names if n in table and table[n]["state"] != "ok"]
    if missing or bad:
        out.update({"campaign_state": "incomplete", "missing": missing, "not_ok": bad})
        if missing or any(not (plan19.net_bound(n) and table[n]["state"] == "stuck") for n in bad):
            out["rule"] = "incomplete"
            return out
        out["provisional"] = True   # 후보 아닌 셀만 stuck — 판정은 잠정 · 캠페인은 미완
    est, partial = [], []

    def flag_partial(n, pp):
        """후보 제외 방식의 회차별 처음 통과 D 추정(partial_pass)을 사람 확인 후보로 — 헛선점 상한 밖이면 이길 수 없어 빼고."""
        fh, rfh = (table[n].get("at_max") or {}).get("false_hold"), ((table.get("none-" + plan19.CELL[n]["transfer"]) or {}).get("at_max") or {}).get("false_hold")
        over = fh is not None and rfh is not None and (fh - rfh) * 100 > plan19.DECIDE_FALSE_HOLD_PP + 1e-9
        if pp and pp.get("d_est_cores") is not None and not over:
            partial.append((n, pp["d_est_cores"]))
    for n in names:
        if table[n].get("network_bound"):
            out["rejected"][n] = "network-bound(네트워크에 막힘 — 최대 계단만 잼)"
        elif table[n].get("ct_status") == "no-common-pass":
            out["rejected"][n] = "no-common-pass(3회 모두 통과한 계단 없음 — D 추정 불가)"
            flag_partial(n, table[n].get("partial_pass") or partial_pass(table[n]))
        elif table[n].get("d_est_cores") is None:
            out["rejected"][n] = "max-step-fail(최대 계단 실패 — D 추정 불가)"
            if table[n].get("ct_status") == "max-fail":   # 모든 회차가 최대 계단만 어기고 아래 계단 통과가 있으면(루프 5 Opus 1) — 표에 partial_pass
                flag_partial(n, table[n].get("partial_pass"))
        else:
            est.append(n)
    def needs_human_partial(ref_cores):
        """일부 회차만 통과한 방식(no-common-pass)의 통과 회차 최소 c(T) D 추정이 기준(고른 방식 · 후보 최소 — 없으면 무한대) 이하 → 사람 확인(루프 4 P5)."""
        hit = sorted(n for n, dc in partial if ref_cores is None or dc <= ref_cores * (1 + 1e-9))
        if not hit:
            return False
        out.update({"rule": "needs-human", "flagged_partial": hit, "best": None,
                    "note": f"후보에서 빠졌지만 회차별 처음 통과가 있는 방식 {hit}(일부 회차만 통과 · 최대 계단만 모두 어김)의 통과 회차 최소 c(T) D 추정이 "
                            + (f"고른 방식 · 후보 최소({_cores(ref_cores)}) 이하" if ref_cores is not None else "후보가 없는 판정에서 남음") + " — 사람 확인(Q/A 36 취지)"})
        return True
    if not est:
        if needs_human_partial(None):
            return out
        out.update({"rule": "impossible", "note": "D 추정이 되는 방식 없음 — 모든 방식이 최대 계단 실패 또는 네트워크에 막힘"})
        return out
    undecided = []
    for n in est:
        ref = table["none-" + plan19.CELL[n]["transfer"]]
        am, ram = table[n].get("at_max") or {}, ref.get("at_max") or {}
        fh, rfh = am.get("false_hold"), ram.get("false_hold")
        miss, rmiss = am.get("false_hold_none") or 0, ram.get("false_hold_none") or 0
        if fh is None or rfh is None or miss or rmiss:
            # 기준(none) · 후보의 최대 계단 헛선점이 없거나 결측 회차가 있음 = 상한 통과 여부 판정 불가(codex 2 — 남은 값만으로 고르지 않는다)
            out["rejected"][n] = f"판정 불가(최대 계단 헛선점 결측 {miss if fh is not None else '전부'} · 기준 {ref.get('cell', 'none-' + plan19.CELL[n]['transfer'])} 결측 {rmiss if rfh is not None else '전부'})"
            undecided.append(n)
        elif (fh - rfh) * 100 > plan19.DECIDE_FALSE_HOLD_PP + 1e-9:   # +X%p 그 값은 상한 안(부동소수 오차로 떨어뜨리지 않는다)
            out["rejected"][n] = "false-hold"
        else:
            out["candidates"].append(n)
    out["undecided"] = undecided
    if not out["candidates"]:
        if needs_human_partial(None):
            return out
        if undecided:
            out.update({"rule": "undecidable", "note": f"헛선점 값 결측으로 상한 통과 여부를 판정할 수 없는 방식 {undecided} — 나머지는 상한을 넘음"})
        else:
            out.update({"rule": "no-candidate", "note": "D 추정이 되는 방식이 모두 헛선점 상한을 넘음"})
        return out
    low = min(table[n]["d_est_cores"] for n in out["candidates"])
    blocking = [n for n in undecided if table[n]["d_est_cores"] <= low * (1 + 1e-9)]
    if blocking:   # 판정 불가 방식이 D 추정 코어가 같거나 더 적다 — 그 방식이 이길 수 있어 결론을 내지 않는다
        out.update({"rule": "undecidable", "note": f"헛선점 값 결측으로 판정할 수 없는 방식 {blocking}의 D 추정 코어가 후보 최소({_cores(low)}) 이하"})
        return out
    out["tied"] = sorted(n for n in out["candidates"] if math.isclose(table[n]["d_est_cores"], low, rel_tol=1e-9))
    best_rank = min(_rank(n) for n in out["tied"])
    out["simplest"] = [n for n in out["tied"] if _rank(n) == best_rank]
    out["rule"] = "least-d-cores"
    out["d_est_cores"] = low
    out["c_t"] = table[out["tied"][0]]["c_t"]
    out["best"] = out["simplest"][0] if len(out["simplest"]) == 1 else None
    out["multiples"] = {n: _multiple(table, n) for n in out["simplest"]}
    out["multiple"] = out["multiples"][out["best"]] if out["best"] else None
    if needs_human_partial(low):
        return out
    if out["best"] and table[out["best"]].get("max_step_flag"):
        # Q/A 36: 고른 방식이 일부 회차에서 최대 계단을 어김(단조 아님) — 판정을 사람 확인으로
        out.update({"rule": "needs-human", "flagged_best": out["best"], "best": None,
                    "note": f"고른 방식 {out['best']}: {table[out['best']]['max_step_flag']} — 사람 확인(Q/A 36)"})
    return out


def _f(x, nd=1):
    return "-" if x is None else (f"{x:.{nd}f}" if isinstance(x, float) else str(x))


def table_text(out):
    """campaign19.json(resource) → 사람이 읽는 표(줄 목록). D 추정 칸은 '추정'으로 적는다(Q/A 30)."""
    t, d = out["table"], out["decision"]
    lines = [f"# 자원 계단 결과 — T {plan19.T_RATE}/s(직접 잼) · D {plan19.D_RATE}/s(필요 부하 — 직접 재지 않음) · 앱 CPU 계단 {out['ladder']}",
             f"# D 추정 필요 코어 = c(T) × D ÷ T — {EST_NOTE}",
             "| 방식 | 상태 | 회차별 처음 통과 | c(T) | D 추정 필요 코어(추정) | 최대 계단: 조회 p99 ms · 헛선점 · 앱 CPU · DB CPU | 비고 |",
             "|---|---|---|---|---|---|---|"]
    for c in plan19.CELLS:
        n = c["name"]
        r = t.get(n)
        if r is None:
            lines.append(f"| {n} | 잰 것 없음 | - | - | - | - | 계단 미완 |")
            continue
        m = r.get("at_max") or {}
        fh = m.get("false_hold")
        note = " · ".join(x for x in (r.get("verdict"), r.get("rate_note"), r.get("max_step_flag"), r.get("partial_flag"),
                                      f"단조 아님 rep {r['nonmonotonic_reps']}" if r.get("nonmonotonic_reps") and not r.get("max_step_flag") else None) if x)
        byrep = ",".join(f"{x:g}" if x is not None else ("실패" if dn else "미완")
                         for x, dn in zip(r.get("needed_by_rep", []), r.get("rep_done") or [True] * len(r.get("needed_by_rep", []))))
        dtxt = "-" if r.get("d_est_cores") is None else f"{_cores(r['d_est_cores'])}(추정)"
        vp = "∞" if m.get("view_p99_inf") else _f(m.get("view_p99"))
        if m.get("view_p99_none"):
            note = " · ".join(x for x in (note, f"조회 p99 표본 없는 회차 {m['view_p99_none']}(∞로 중앙값)") if x)
        lines.append(f"| {n} | {r['state']} | {byrep} | {_f(r.get('c_t')) if r.get('c_t') is not None else r.get('ct_status_text')} | {dtxt} | "
                     f"{vp} · {'-' if fh is None else f'{fh * 100:.1f}%'} · {_f(m.get('app_cpu'), 2)} · {_f(m.get('db_cpu'), 2)} | {note} |")
    lines.append(f"# 판정(Q/A 31): rule = {d['rule']} · best = {d.get('best')}"
                 + (f" · 사람 확인(Q/A 36 — 고른 방식 {d['flagged_best']}: 최대 계단 어김 — 단조 아님)" if d.get("flagged_best") else "")
                 + (f" · 사람 확인(일부 회차 통과 방식 {d['flagged_partial']})" if d.get("flagged_partial") else "")
                 + (f" · 잠정(캠페인 미완 — 후보 아닌 셀 무효로 남음 {d.get('not_ok', [])})" if d.get("provisional") else ""))
    if d["rule"] == "incomplete":
        lines.append(f"  판정하지 않음 — 빠진 방식 {len(d.get('missing', []))}개 · 계단 미완 · 무효 {d.get('not_ok', [])}")
    else:
        if d.get("multiples"):
            for n, mm in d["multiples"].items():
                lines.append(f"  자원 배수 {n}: {mm['text']}")
        if d.get("d_est_cores") is not None:
            lines.append(f"  D 추정 필요 코어 최소 {_cores(d['d_est_cores'])}(추정 · c(T) {d.get('c_t')}) · 동률 {d['tied']} · 가장 단순 {d['simplest']}"
                         + ("" if d.get("best") else " → 동률 규칙으로 하나로 줄지 않음 — 사람이 정함"))
        for n, why in d["rejected"].items():
            lines.append(f"  제외 {n}: {why}")
        if d.get("note"):
            lines.append(f"  {d['note']}")
    return lines


def sse_table(root):
    """<sse 단계 폴더>/<셀>/rep1/summary19.json(status ok만) → 연결 계단별 표."""
    table = {}
    for f in sorted(Path(root).glob("*/rep*/summary19.json")):
        if ".attempt" in f.parent.name:
            continue
        s = _read(f)
        if not (isinstance(s, dict) and s.get("status") == "ok" and s.get("stage") == "sse"):
            continue
        if plan_mismatch(f.parent, "sse", s.get("cell"), s.get("rep", 1)):
            continue   # 고정 계획과 다른 회차(스모크 등 — codex 1)는 표에 넣지 않는다
        sse = s.get("sse") or {}
        table[s["cell"]] = {"ready": sse.get("ready"), "snap_ms_p99": sse.get("snap_ms_p99"), "prop_p50": (sse.get("propagation") or {}).get("lat_ms_p50"),
                            "prop_p99": (sse.get("propagation") or {}).get("lat_ms_p99"),
                            "per_conn_kib": (sse.get("container_mem") or {}).get("per_conn_kib"),
                            "app_cpu_write": ((s.get("resources_write") or {}).get("app") or {}).get("cpu_mean"),
                            "miss_frac": (sse.get("propagation") or {}).get("miss_frac"),   # 놓친 비율 = 결과(K15)
                            **{k: (sse.get("hold") or {}).get(k) for k in ("alive_write0", "alive_write1", "closed_server", "closed_server_in_write")}}
    return table


def campaign(root):
    root = Path(root)
    stage = (_read(root / "plan.json") or {}).get("stage")
    if stage is None:
        stage = "sse" if any(root.glob("sse*/rep*")) else "resource"
    if stage == "resource":
        t = resource_table(root)
        out = {"root": str(root), "stage": stage, "ladder": plan19.CPU_STEPS, "table": t, "decision": decide_resource(t)}
    else:
        out = {"root": str(root), "stage": stage, "table": sse_table(root)}
    (root / "campaign19.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    return out


def tfind_limit(rep_dir):
    s = _read(Path(rep_dir) / "summary19.json")
    if not isinstance(s, dict):
        s, _ = rep_summary(rep_dir)
    return s.get("status"), (s.get("tfind") or {}).get("limit")


# ---- 앱 지표 스냅숏 ---------------------------------------------------------------------------------------------------------------
SNAP_METRICS = ["seat.seatmap.requests", "seat.seatmap.age", "seat.seatmap.redis.failures", "seat.seatmap.push.connections",
                "seat.seatmap.signal.failures", "jvm.memory.used", "jvm.gc.pause", "process.cpu.usage", "jvm.threads.live", "jvm.compilation.time"]


def snap(base, names=None):
    """앱 지표 스냅숏. 지표마다 {statistic: value} · 태그 값마다 '<이름>{<태그>:<값>}'. 등록되지 않은 지표(actuator 404 — 쓰기 전 카운터 등) = None ·
    그 밖 조회 실패(시간 초과 · 5xx · 깨진 응답 — 하네스 리뷰 루프 4 P4) = None + _failed 목록(태그 조회 실패는 '<이름>{<태그>:<값>}')."""
    import urllib.error
    from urllib.parse import quote

    def get(path):
        with urllib.request.urlopen(f"{base}/actuator/metrics/{path}", timeout=10) as r:
            return json.loads(r.read())
    out, failed = {}, []
    for name in names or SNAP_METRICS:
        try:
            m = get(name)
        except urllib.error.HTTPError as e:
            out[name] = None
            if e.code != 404:
                failed.append(name)
            continue
        except Exception:   # noqa: BLE001 — 시간 초과 · 연결 실패 · 깨진 응답 = 조회 실패(등록되지 않음과 다르다)
            out[name] = None
            failed.append(name)
            continue
        out[name] = {x["statistic"]: x["value"] for x in m.get("measurements", [])}
        for tag in m.get("availableTags", []):
            for v in tag.get("values", []):
                key = f"{name}{{{tag['tag']}:{v}}}"
                try:
                    # 태그 키 · 값을 URL 인코딩(smoke19-164f — 'end of GC pause' · "CodeHeap 'profiled nmethods'"의 공백 · 따옴표로 조회 실패하던 오탐)
                    mm = get(f"{name}?tag={quote(str(tag['tag']), safe='')}:{quote(str(v), safe='')}")
                    out[key] = {x["statistic"]: x["value"] for x in mm.get("measurements", [])}
                except Exception:   # noqa: BLE001
                    out[key] = None
                    failed.append(key)
    out["_failed"] = failed
    return out


JIT_METRIC = "jvm.compilation.time"   # Micrometer JvmCompilationMetrics(FunctionCounter · ms) — 없으면 결측 표시만(관측 · 무효 아님)


def jit_delta(snaps):
    """관측(Q/A 41 — 판정에 쓰지 않음): snaps = {prewarm(예열 전), warmed(예열 뒤 · 시드 전), before(부하 전), after(부하 뒤)} 스냅숏 →
    구간별 JIT 컴파일 시간 증가(ms — warmup = prewarm→warmed · seed = warmed→before · load = before→after) · 값을 못 읽은 스냅숏 = missing."""
    val, missing = {}, []
    for k in ("prewarm", "warmed", "before", "after"):
        v = ((snaps.get(k) or {}).get(JIT_METRIC) or {}).get("COUNT") if isinstance(snaps.get(k), dict) else None
        val[k] = v if _num(v) else None
        if val[k] is None:
            missing.append(k)
    d = lambda a, b: round(val[b] - val[a], 3) if val[a] is not None and val[b] is not None else None  # noqa: E731
    return {"warmup_ms": d("prewarm", "warmed"), "seed_ms": d("warmed", "before"), "load_ms": d("before", "after"), "missing": missing}


WARM_RATIO_FIRST_S = 30   # 관측(Q/A 41) — 판정 구간 첫 30초


def warm_ratio(srows, a, b, first_s=WARM_RATIO_FIRST_S):
    """관측(Q/A 41 — 판정에 쓰지 않음): 판정 구간 [a, b]의 앱 CPU 평균 — 첫 first_s초 ÷ 나머지(예열 부족이면 첫 구간이 높다). 한쪽 표본이 없으면 ratio None."""
    m = a + first_s * 1000
    f = [r[2] for r in srows if r[1] == "app" and r[2] is not None and a <= r[0] < m]
    rest = [r[2] for r in srows if r[1] == "app" and r[2] is not None and m <= r[0] <= b]
    fm, rm = (statistics.fmean(f) if f else None), (statistics.fmean(rest) if rest else None)
    return {"first_s": first_s, "first_mean": fm, "rest_mean": rm, "n_first": len(f), "n_rest": len(rest),
            "ratio": fm / rm if fm is not None and rm else None}



def main(argv):
    a = argv[1:]
    if a[:1] == ["--rep"] and len(a) == 2:
        try:
            out, st = rep_summary(a[1])
        except Exception as e:   # noqa: BLE001 — 요약기 예외는 run19.sh가 summarize-failed로(캠페인 멈춤)
            print(f"요약기 예외: {type(e).__name__}: {e}", file=sys.stderr)
            return 3
        Path(a[1], "summary19.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
        print(st)
        return 0
    if a[:1] == ["--campaign"] and len(a) == 2:
        out = campaign(a[1])
        if out["stage"] == "resource":
            print("\n".join(table_text(out)))
            print(f"(전체 = {Path(a[1]) / 'campaign19.json'})")
        else:
            print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0
    if a[:1] == ["--plan-check"] and len(a) in (5, 6):   # <회차 폴더> <단계> <셀> <rep> [cpus] → exit 0 고정 계획과 같음 · 1 다름(사유 출력)
        bad = plan_mismatch(a[1], a[2], a[3], int(a[4]), float(a[5]) if len(a) == 6 else None)
        print("\n".join(bad) if bad else "plan ok")
        return 1 if bad else 0
    if a[:1] == ["--next"] and len(a) == 4:
        print(next_action(a[1], int(a[2]), a[3]))
        return 0
    if a[:1] == ["--tfind"] and len(a) == 2:
        st, lim = tfind_limit(a[1])
        if st != "ok" or not lim:
            print(f"T 후보를 정하지 못함(status {st} · 한계 {lim})", file=sys.stderr)
            return 1
        print(f"{lim:g}")
        return 0
    if a[:1] == ["--snap"] and len(a) >= 2:   # --snap <BASE_URL> [지표 …](지표를 주면 그것만 — run19 JIT 관측 스냅숏)
        try:
            print(json.dumps(snap(a[1], a[2:] or None)))
            return 0
        except Exception as e:   # noqa: BLE001
            print(f"snap 실패: {e}", file=sys.stderr)
            return 1
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
