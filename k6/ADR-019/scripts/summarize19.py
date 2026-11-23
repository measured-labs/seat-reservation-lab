#!/usr/bin/env python3
"""ADR-019 회차 · 캠페인 판정(하네스 설계 §4~§6 · 계약 INTERFACE.md §8~§10). 판정 값의 출처는 plan19.py(plan.json judge)다.

    summarize19.py --rep <회차 폴더>          → <회차>/summary19.json · 마지막 줄 = status(ok · invalid:<사유,…> · defect:<사유>)
    summarize19.py --campaign <단계 폴더>     → <단계>/campaign19.json(셀별 3회 표 · 고정 부하면 판정 규칙 적용 후보) · 표 출력
    summarize19.py --fixed-rate <wall 단계 폴더> → 공통 고정 부하 조회 도착률(정수 한 줄 · plan19.fixed_rate_rule) · 못 정하면 exit 1
    summarize19.py --snap <BASE_URL>          → 앱 지표 스냅숏 JSON 한 줄(seat.seatmap.* · JVM 힙 · GC · 프로세스 CPU) · 실패면 exit 1

무효 분류(M4 · ADR-018 규칙): 환경(env — 재측정) = k6-conn-error · pc-mem-low · pc-link-down · 하네스(harness — 재측정) = 그 밖의 무효 사유 ·
결함(defect — 재측정하지 않음 · 멈추고 보고) = 정합성 위반(M3)."""
import json
import re
import statistics
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import plan19  # noqa: E402
from stale19 import false_hold, load_rows, pct, stale, write_events  # noqa: E402

ENV_REASONS = {"k6-conn-error", "pc-mem-low", "pc-link-down"}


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


def k6_steps(summary, plan, rows):
    """계단마다 {rate, planned, iterations, dropped, n, ok, s5, conn, oth, judged, gzip, view_p50 · p99 · ttfb_p99(ms · 판정 표본) · cl_p50 ·
    hold_n · hold_p50 · hold_p99(계단 앞 warm 제외 · 선점 응답 시간) · data_received}."""
    out = []
    step_ms, warm_ms = plan["step_s"] * 1000, plan["warm_s"] * 1000
    for i, r in enumerate(plan["steps"]):
        g = lambda n, f="count": _mv(summary, n, f)  # noqa: E731
        hs = [x["ms"] for x in rows if x.get("k") == "h" and x.get("st") == i and x.get("el") is not None
              and (x["el"] - i * step_ms) >= warm_ms and x.get("s") in (201, 409)]
        out.append({"step": i, "rate": r, "planned": plan["planned"]["view"][i],
                    "iterations": g(f"iterations{{scenario:view{i}}}") or 0, "dropped": g(f"dropped_iterations{{scenario:view{i}}}") or 0,
                    "n": g(f"view_n_{i}") or 0, "ok": g(f"view_ok_{i}") or 0, "s5": g(f"view_5xx_{i}") or 0, "conn": g(f"view_conn_{i}") or 0,
                    "oth": g(f"view_oth_{i}") or 0, "judged": g(f"view_judged_{i}") or 0, "gzip": g(f"view_gzip_{i}") or 0,
                    "view_p50": g(f"view_ms_{i}", "p(50)"), "view_p99": g(f"view_ms_{i}", "p(99)"), "ttfb_p99": g(f"view_ttfb_{i}", "p(99)"),
                    "cl_p50": g(f"view_cl_{i}", "p(50)"), "data_received": g(f"data_received{{scenario:view{i}}}"),
                    "hold_n": len(hs), "hold_p50": pct(hs, 50), "hold_p99": pct(hs, 99)})
    return out


def wall_verdict(steps, judge):
    """계단 판정(Q/A 9): 조회 p99 ≤ 상한 · 선점 p99 ≤ 베이스라인 × 배율(베이스라인 = 첫 계단 선점 p99 — 하한 floor) ·
    오류율 (5xx + 연결 실패 + 보내지 못한 반복) ÷ 계획 ≤ 상한. 한계 = 처음 어긴 계단 바로 아래 계단의 도착률(첫 계단부터 어기면 0 · 다 지키면 마지막 계단)."""
    base = steps[0].get("hold_p99") if steps else None
    base_eff = max(base if base is not None else 0.0, judge["hold_p99_floor_ms"])
    out, limit, first_fail = [], None, None
    for s in steps:
        why = []
        if s.get("view_p99") is None:
            why.append("no-sample")
        elif s["view_p99"] > judge["map_p99_limit_ms"]:
            why.append("map-p99")
        if s.get("hold_p99") is not None and s["hold_p99"] > base_eff * judge["hold_p99_factor"]:
            why.append("hold-p99")
        err = (s.get("s5", 0) + s.get("conn", 0) + s.get("dropped", 0)) / s["planned"] if s.get("planned") else 1.0
        if err > judge["err_rate_max"]:
            why.append("errors")
        out.append({**s, "err_rate": err, "pass": not why, "why": why})
        if why and first_fail is None:
            first_fail = s["step"]
    if first_fail is None:
        limit = steps[-1]["rate"] if steps else None
    else:
        limit = steps[first_fail - 1]["rate"] if first_fail > 0 else 0
    return {"baseline_hold_p99": base, "baseline_eff_ms": base_eff, "steps": out, "first_fail": first_fail, "limit": limit}


def conn_error_env(stage, verdict_steps, first_fail):
    """연결 실패가 환경 무효인가 — 고정 부하 · SSE는 연결 실패 하나라도 · 벽 찾기는 처음 어긴 계단까지 중 연결 실패가 있으면서
    조회 p99 · 선점 p99는 지킨 계단(서버가 버티는데 연결이 끊김 = 측정기 쪽)."""
    if stage != "wall":
        return any(s.get("conn", 0) > 0 for s in verdict_steps)
    last = first_fail if first_fail is not None else len(verdict_steps) - 1
    return any(s.get("conn", 0) > 0 and not ({"map-p99", "hold-p99"} & set(s.get("why", []))) for s in verdict_steps[:last + 1])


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
        out[role] = {"n": len(xs), "cpu_mean": statistics.fmean(cpus) if cpus else None, "mem_max_mib": max(mems) / 2 ** 20 if mems else None,
                     "mem_p50_mib": statistics.median(mems) / 2 ** 20 if mems else None}
    return out


# ---- 회차 판정 --------------------------------------------------------------------------------------------------------------------
def consistency_violations(c):
    if not isinstance(c, dict):
        return None
    return {k: v for k, v in c.items() if k.startswith("v_") and v not in (0, None)}


def write_record_check(rows, dump):
    """DB에 HELD인 좌석 = k6 쓰기 기록상 마지막이 선점인 좌석(가정 2 — 모든 좌석 쓰기는 k6에서 · 측정 중 만료 없음)."""
    if not isinstance(dump, dict) or not isinstance(dump.get("held"), list):
        return None
    kept = {s for s, ev in write_events(rows).items() if ev and ev[-1][1] is False}
    held = set(dump["held"])
    return {"k6_kept": len(kept), "db_held": len(held), "only_k6": sorted(kept - held)[:20], "only_db": sorted(held - kept)[:20], "ok": kept == held}


def rep_summary(d):
    d = Path(d)
    plan = _read(d / "plan.json")
    if not isinstance(plan, dict):
        return {"status": "invalid:plan-missing"}, "invalid:plan-missing"
    stage, judge = plan["stage"], plan["judge"]
    reasons = [x for x in (d / "harness-reasons.txt").read_text().split("\n") if x] if (d / "harness-reasons.txt").exists() else []
    rows, bad = ([], 0)
    if (d / "rows19.log.gz").exists() or (d / "rows19.log").exists():
        rows, bad = load_rows(d / "rows19.log")
    else:
        reasons.append("rows-missing")
    summary = _read(d / "k6-summary.json")
    if summary is None:
        reasons.append("k6-summary-missing")
    cfg_rc, cfg = plan19.config_check(plan["cell"], _read(d / "app-config.json"))
    reasons += cfg["reasons"]
    out = {"stage": stage, "cell": plan["cell"], "rep": plan["rep"], "fixed": plan["fixed"], "config": cfg, "bad_rows": bad}
    if bad:
        reasons.append("rows-broken")
    # 계획 대 기록(고르는 사용자: 맵 행 + 보내지 못한 반복 = 계획)
    picks = sum(1 for r in rows if r.get("k") == "m")
    pick_drop = _mv(summary, "dropped_iterations{scenario:pick}", "count") or 0
    out["pick"] = {"planned": plan["planned"]["pick"], "rows": picks, "dropped": pick_drop}
    if summary is not None and plan["planned"]["pick"] and abs(picks + pick_drop - plan["planned"]["pick"]) > 1:
        reasons.append("request-count-mismatch")
    steps = k6_steps(summary, plan, rows) if summary is not None else []
    for s in steps:
        if abs(s["iterations"] + s["dropped"] - s["planned"]) > 1 or s["n"] != s["iterations"]:
            reasons.append("request-count-mismatch")
        gz_cell = plan["cell_spec"]["accept_gzip"]
        if s["ok"] and ((gz_cell and s["gzip"] != s["ok"]) or (not gz_cell and s["gzip"] != 0)):
            reasons.append("accept-encoding-mismatch")
    verdict = wall_verdict(steps, judge) if steps else None
    out["steps"] = verdict["steps"] if verdict else []
    if stage == "wall" and verdict:
        out["wall"] = {k: v for k, v in verdict.items() if k != "steps"}
    out["false_hold"] = false_hold(rows)
    out["false_hold_by_step"] = [false_hold(rows, i) for i in range(len(steps))]
    if stage != "sse" and plan["planned"]["pick"] and out["false_hold"]["attempts"] == 0:
        reasons.append("no-holds")
    holds_all = [r["ms"] for r in rows if r.get("k") == "h" and r.get("s") in (201, 409)]
    out["hold_all"] = {"n": len(holds_all), "p50": pct(holds_all, 50), "p99": pct(holds_all, 99)}
    # 환경
    if verdict and conn_error_env(stage, verdict["steps"], verdict["first_fail"]):
        reasons.append("k6-conn-error")
    if stage == "sse" and any(r.get("k") in ("m", "h", "r") and r.get("s") == 0 for r in rows):
        reasons.append("k6-conn-error")
    win = _read(d / "k6-window.json") or {}
    cl = [x for x in _jsonl(d / "timeline-client.jsonl") if isinstance(x.get("mem_avail_kb"), int)]
    if any(x["mem_avail_kb"] < judge["pc_mem_run_min_kb"] for x in cl):
        reasons.append("pc-mem-low")
    link = _read(d / "pc-link.json")
    if not isinstance(link, dict) or link.get("readable") is not True:
        reasons.append("pc-link-missing")
    elif link.get("down", 0) >= 1:
        reasons.append("pc-link-down")
    # 자원
    srows = stats_rows(_jsonl(d / "timeline-stats.jsonl"))
    if win.get("t0_ms") is not None and win.get("t1_ms") is not None:
        out["resources"] = window_stats(srows, win["t0_ms"], win["t1_ms"])
        out["resources_by_step"] = [window_stats(srows, win["t0_ms"] + (i * plan["step_s"] + plan["warm_s"]) * 1000,
                                                 win["t0_ms"] + (i + 1) * plan["step_s"] * 1000) for i in range(len(steps))]
        if not srows:
            reasons.append("stats-missing")
    else:
        reasons.append("k6-window-missing")
    # 쓰기 기록 대조 · 정합성
    wr = write_record_check(rows, _read(d / "db-dump.json"))
    out["write_record"] = wr
    if wr is None:
        reasons.append("db-dump-missing")
    elif not wr["ok"]:
        reasons.append("write-record-mismatch")
    cons = _read(d / "consistency.json")
    viol = consistency_violations(cons)
    out["consistency"] = {"violations": viol, "max_per_user": (cons or {}).get("max_per_user") if isinstance(cons, dict) else None}
    if viol is None:
        reasons.append("consistency-missing")
    # 단계별
    if stage == "fixed":
        samples = [r for r in rows if r.get("k") == "v"]
        good = [r for r in samples if r.get("sold") is not None and r.get("n") == plan["seed"]["seats"]]
        want = sum(s["iterations"] for s in steps) / plan["sample_every"] if plan["sample_every"] else 0
        out["stale"] = stale(good, write_events(rows), judge["stale_ahead_tol_ms"]) if good else None
        out["stale_samples"] = {"rows": len(samples), "good": len(good), "expected": want}
        if want and len(good) < want * (1 - judge["sample_missing_max"]):
            reasons.append("sample-missing")
        dec = _read(d / "decode.json")
        out["decode"] = {k: v for k, v in (dec or {}).items() if k != "per_sample"} if dec else None
        if not dec or dec.get("samples", 0) < plan["decode"]["samples"]:
            reasons.append("decode-missing")
        s0 = steps[0] if steps else {}
        if dec and s0.get("view_p50") is not None and dec.get("decode_ms_p50") is not None:
            out["client_ms"] = {"p50": s0["view_p50"] + dec["decode_ms_p50"], "p99": s0["view_p99"] + dec["decode_ms_p99"]}
    if stage == "sse":
        out.update(sse_summary(d, plan, rows, srows, reasons))
    out["app_metrics"] = app_metric_delta(_read(d / "snap-before.json"), _read(d / "snap-after.json"))
    # 고정 부하에서 계획 부하를 다 보내지 못함(보내지 못한 반복 · 오류) — 무효가 아니라 결과 표지(그 셀이 고정 부하를 못 버팀 · 고정 도착률 규칙 재검토 근거)
    out["overload"] = bool(stage == "fixed" and out["steps"] and not out["steps"][0]["pass"])
    status = "ok"
    if viol:
        status = "defect:consistency"
    elif reasons:
        status = "invalid:" + ",".join(sorted(set(reasons)))
    out["status"] = status
    out["reasons"] = sorted(set(reasons))
    return out, status


def sse_summary(d, plan, rows, srows, reasons):
    import sse19
    o = {}
    opened = _read(d / "sse-opened.json")
    win = _read(d / "sse-window.json") or {}
    if not opened or not (d / "sse-conns.jsonl").exists() or not (d / "sse-frames.jsonl.gz").exists():
        reasons.append("sse-missing")
        return {"sse": None}
    if opened.get("timeout") or opened.get("ready", 0) < plan["sse"]["conns"]:
        reasons.append("sse-open-timeout")
    conns, frames = sse19.load_sse(d)
    ready = [c for c in conns if c.get("t_snap") is not None]
    prop = sse19.propagation(conns, frames, sse19.writes_of(rows))
    if prop["miss_frac"] is None or prop["miss_frac"] > plan["sse"]["miss_max"]:
        reasons.append("sse-miss")
    snap = [c["t_snap"] - c["t_open"] for c in ready]
    mem = None
    if win.get("t_start_ms") and win.get("t_opened_ms"):
        before = window_stats(srows, win["t_start_ms"] - 6000, win["t_start_ms"])["app"]["mem_p50_mib"]
        after = window_stats(srows, win["t_opened_ms"], win["t_opened_ms"] + 6000)["app"]["mem_p50_mib"]
        if before is not None and after is not None and ready:
            mem = {"before_mib": before, "after_mib": after, "per_conn_kib": (after - before) * 1024 / len(ready)}
        if win.get("t_write0_ms") and win.get("t_write1_ms"):
            o["resources_write"] = window_stats(srows, win["t_write0_ms"], win["t_write1_ms"])
    sb, so = _read(d / "snap-before.json"), _read(d / "snap-opened.json")
    heap = None
    if isinstance(sb, dict) and isinstance(so, dict) and ready:
        hb, ha = (sb.get("jvm.memory.used{area:heap}") or {}).get("VALUE"), (so.get("jvm.memory.used{area:heap}") or {}).get("VALUE")
        if hb is not None and ha is not None:
            heap = {"before_mib": hb / 2 ** 20, "after_mib": ha / 2 ** 20, "per_conn_kib": (ha - hb) / 1024 / len(ready)}
    o["sse"] = {"conns": len(conns), "ready": len(ready), "snap_ms_p50": pct(snap, 50), "snap_ms_p99": pct(snap, 99),
                "snap_bytes_p50": pct([c["snap_bytes"] for c in ready], 50), "container_mem": mem, "heap": heap, "propagation": prop}
    return o


def app_metric_delta(before, after):
    """앱 지표 스냅숏 차(after − before) — 좌석 맵 요청 수(mode · source 태그) · Redis 실패(op) · 푸시 신호 실패 · GC 멈춤 수 · 시간."""
    if not isinstance(before, dict) or not isinstance(after, dict):
        return None
    out = {}
    for k, v in after.items():
        if not isinstance(v, dict) or not k.startswith(("seat.seatmap.requests", "seat.seatmap.redis.failures", "seat.seatmap.signal.failures", "jvm.gc.pause")):
            continue
        b = before.get(k) if isinstance(before.get(k), dict) else {}
        out[k] = {s: round(x - (b.get(s) or 0), 6) for s, x in v.items() if s in ("COUNT", "TOTAL_TIME")}
    return out


# ---- 캠페인 -----------------------------------------------------------------------------------------------------------------------
def _med(xs):
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else None


def _rng(xs):
    xs = [x for x in xs if x is not None]
    return [min(xs), max(xs)] if xs else None


def campaign_table(root):
    """<단계 폴더>/<셀>/rep<k>/summary19.json(status ok만) → 셀별 {reps, 지표 중앙값 · 범위}."""
    root = Path(root)
    by = {}
    for f in sorted(root.glob("*/rep*/summary19.json")):
        if ".attempt" in f.parent.name:
            continue
        s = _read(f)
        if isinstance(s, dict) and s.get("status") == "ok":
            by.setdefault(s["cell"], []).append(s)
    table = {}
    for cell, ss in by.items():
        row = {"reps": len(ss)}
        if ss[0]["stage"] == "wall":
            lims = [s["wall"]["limit"] for s in ss]
            row.update({"limit": _med(lims), "limit_range": _rng(lims), "limits": lims})
        elif ss[0]["stage"] == "fixed":
            g = lambda f: [f(s) for s in ss]  # noqa: E731
            for k, f in {"false_hold": lambda s: s["false_hold"]["ratio"], "view_p99": lambda s: s["steps"][0]["view_p99"],
                         "hold_p99": lambda s: s["hold_all"]["p99"], "db_cpu": lambda s: s["resources"]["db"]["cpu_mean"],
                         "app_cpu": lambda s: s["resources"]["app"]["cpu_mean"],
                         "stale_late_p50": lambda s: (s.get("stale") or {}).get("late_ms_p50"),
                         "stale_late_p99": lambda s: (s.get("stale") or {}).get("late_ms_p99"),
                         "stale_late_frac": lambda s: (s.get("stale") or {}).get("late_frac"),
                         "client_p50": lambda s: (s.get("client_ms") or {}).get("p50"), "client_p99": lambda s: (s.get("client_ms") or {}).get("p99"),
                         "wire_bytes": lambda s: (s.get("decode") or {}).get("wire_bytes_p50")}.items():
                xs = g(f)
                row[k], row[k + "_range"] = _med(xs), _rng(xs)
        else:
            sse = ss[0].get("sse") or {}
            row.update({"ready": sse.get("ready"), "snap_ms_p99": sse.get("snap_ms_p99"), "prop_p50": (sse.get("propagation") or {}).get("lat_ms_p50"),
                        "prop_p99": (sse.get("propagation") or {}).get("lat_ms_p99"),
                        "per_conn_kib": (sse.get("container_mem") or {}).get("per_conn_kib"),
                        "app_cpu_write": ((ss[0].get("resources_write") or {}).get("app") or {}).get("cpu_mean")})
        table[cell] = row
    return table


def decide(fixed_table, wall_table=None):
    """판정 규칙(Q/A 10 — 값은 plan19 DECIDE_*): 같은 전송 형태의 none 대비 헛선점 +X%p 안 · 선점 p99 배율 안인 셀이 후보 →
    DB CPU가 가장 낮은 셀(차가 DECIDE_DB_CPU_TIE 안이면 동률 → 벽 찾기 한계가 높은 쪽). 기본값 결정은 사람이 한다(이 표는 근거)."""
    out = {"candidates": [], "rejected": {}, "best": None}
    for name, row in fixed_table.items():
        if name.startswith("none-"):
            continue
        ref = fixed_table.get("none-" + plan19.CELL[name]["transfer"])
        if not ref or None in (row.get("false_hold"), ref.get("false_hold"), row.get("hold_p99"), ref.get("hold_p99"), row.get("db_cpu")):
            out["rejected"][name] = "판정 불가(값 없음)"
            continue
        why = []
        if (row["false_hold"] - ref["false_hold"]) * 100 > plan19.DECIDE_FALSE_HOLD_PP:
            why.append("false-hold")
        if row["hold_p99"] > ref["hold_p99"] * plan19.DECIDE_HOLD_P99_FACTOR:
            why.append("hold-p99")
        if why:
            out["rejected"][name] = ",".join(why)
        else:
            out["candidates"].append(name)
    if out["candidates"]:
        lim = lambda n: ((wall_table or {}).get(n) or {}).get("limit") or 0  # noqa: E731
        low = min(fixed_table[n]["db_cpu"] for n in out["candidates"])
        tied = [n for n in out["candidates"] if fixed_table[n]["db_cpu"] - low <= plan19.DECIDE_DB_CPU_TIE]
        out["best"] = sorted(tied, key=lambda n: (-lim(n), fixed_table[n]["db_cpu"], n))[0]
        out["tied"] = tied
    return out


def campaign(root, wall_root=None):
    root = Path(root)
    t = campaign_table(root)
    out = {"root": str(root), "table": t}
    stages = {(_read(f) or {}).get("stage") for f in root.glob("*/rep*/summary19.json")}
    if "fixed" in stages:
        out["decision"] = decide(t, campaign_table(wall_root) if wall_root else None)
    (root / "campaign19.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    return out


def fixed_rate(wall_root):
    t = campaign_table(wall_root)
    return plan19.fixed_rate_rule({k: v.get("limit") for k, v in t.items()})


# ---- 앱 지표 스냅숏 ---------------------------------------------------------------------------------------------------------------
SNAP_METRICS = ["seat.seatmap.requests", "seat.seatmap.age", "seat.seatmap.redis.failures", "seat.seatmap.push.connections",
                "seat.seatmap.signal.failures", "jvm.memory.used", "jvm.gc.pause", "process.cpu.usage", "jvm.threads.live"]


def snap(base):
    def get(path):
        with urllib.request.urlopen(f"{base}/actuator/metrics/{path}", timeout=10) as r:
            return json.loads(r.read())
    out = {}
    for name in SNAP_METRICS:
        try:
            m = get(name)
        except Exception:   # noqa: BLE001 — 아직 등록되지 않은 지표(쓰기 전 카운터 등)는 빈 값
            out[name] = None
            continue
        out[name] = {x["statistic"]: x["value"] for x in m.get("measurements", [])}
        for tag in m.get("availableTags", []):
            for v in tag.get("values", []):
                try:
                    mm = get(f"{name}?tag={tag['tag']}:{v}")
                    out[f"{name}{{{tag['tag']}:{v}}}"] = {x["statistic"]: x["value"] for x in mm.get("measurements", [])}
                except Exception:   # noqa: BLE001
                    pass
    return out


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
    if a[:1] == ["--campaign"] and len(a) in (2, 4):
        out = campaign(a[1], a[3] if len(a) == 4 and a[2] == "--wall" else None)
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0
    if a[:1] == ["--fixed-rate"] and len(a) == 2:
        r = fixed_rate(a[1])
        if r is None:
            print("고정 부하 도착률을 정하지 못함(셀 빠짐 · 한계 0)", file=sys.stderr)
            return 1
        print(r)
        return 0
    if a[:1] == ["--snap"] and len(a) == 2:
        try:
            print(json.dumps(snap(a[1])))
            return 0
        except Exception as e:   # noqa: BLE001
            print(f"snap 실패: {e}", file=sys.stderr)
            return 1
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
