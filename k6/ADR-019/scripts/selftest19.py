#!/usr/bin/env python3
"""ADR-019 하네스 자체 시험(하네스 설계 §7 · 서버 없이 돈다). 작은 고정 입력의 기대값은 손으로 계산해 시험 안에 적었다.

    python3 k6/ADR-019/scripts/selftest19.py   → 시험마다 한 줄 · 끝 줄 "selftest19: 통과 n / n" · 실패가 있으면 exit 1

덮는 것: plan19(셀 17 · 기대 설정 · 응답 압축 행동 대조 · 설정 대조 · 순서 · 렌더 · 고정 도착률 규칙 · 시간 예산) · 벽 판정(계단 표 → 한계) ·
연결 실패의 환경 판정 · 헛선점 비율 · 화면 나이(표본 + 쓰기 기록 → 좌석 단위 늦음) · 전파 지연(합쳐짐 · 놓침) · 해제 · 파싱 집계 ·
무효 분류(summarize19 · campaign19.sh 같은 규칙) · 회차 요약 통합(정상 · 결함 · 쓰기 기록 불일치 · 환경 · 표본 누락) · 캠페인 판정 규칙."""
import copy
import gzip
import json
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import decode19  # noqa: E402
import plan19  # noqa: E402
import sse19  # noqa: E402
import stale19  # noqa: E402
import summarize19  # noqa: E402

TESTS = []


def test(fn):
    TESTS.append(fn)
    return fn


def eq(a, b, msg=""):
    if a != b:
        raise AssertionError(f"{msg} 기대 {b!r} · 실제 {a!r}")


def near(a, b, tol=1e-9, msg=""):
    if a is None or abs(a - b) > tol:
        raise AssertionError(f"{msg} 기대 ≈{b!r} · 실제 {a!r}")


def raises(fn, exc=SystemExit):
    try:
        fn()
    except exc:
        return
    raise AssertionError(f"{exc.__name__} 기대")


# ---- plan19 -----------------------------------------------------------------------------------------------------------------------
@test
def cells_17():
    names = [c["name"] for c in plan19.CELLS]
    eq(len(names), 17, "셀 수")
    eq(len(set(names)), 17, "셀 이름 중복")
    eq(sum(1 for n in names if n.startswith("none-")), 2, "none 셀")
    eq(sum(1 for n in names if n.endswith("-bytes-gzip")), 5)
    eq(sum(1 for n in names if n.endswith("-bytes-identity")), 5)
    eq(sum(1 for n in names if n.endswith("-objects")), 5)
    c = plan19.CELL
    eq((c["none-identity"]["compression"], c["none-identity"]["accept_gzip"], c["none-identity"]["mode"]), (False, False, "none"))
    eq((c["none-gzip"]["compression"], c["none-gzip"]["accept_gzip"]), (True, True))
    eq((c["ttl5-bytes-identity"]["cache_form"], c["ttl5-bytes-identity"]["bytes_encoding"], c["ttl5-bytes-identity"]["transfer"],
        c["ttl5-bytes-identity"]["compression"], c["ttl5-bytes-identity"]["ttl_s"]), ("bytes", "identity", "identity", False, 5))
    eq((c["redis1-objects"]["mode"], c["redis1-objects"]["cache_form"], c["redis1-objects"]["transfer"], c["redis1-objects"]["compression"]),
       ("redis", "objects", "gzip", True))
    eq((c["event-bytes-gzip"]["mode"], c["event-bytes-gzip"]["ttl_s"], c["event-bytes-gzip"]["compression"]), ("event", 1, True))


@test
def expected_config_and_encoding():
    e = plan19.expected_config("redis5-bytes-identity")
    eq(e["seat.seat-map"], {"mode": "REDIS", "ttl": "PT5S", "cacheForm": "BYTES", "bytesEncoding": "IDENTITY", "push.enabled": False})
    eq(e["server"]["compression.enabled"], False)
    eq(e["server"]["compression.mimeTypes"], ["application/json"])
    eq(e["seat.hold"]["ttl"], "PT5M")
    eq(e["seat.hold"]["expiryMode"], "SWEEP")
    s = plan19.expected_config("sse2000")
    eq(s["seat.seat-map"], {"mode": "EVENT", "ttl": "PT1S", "cacheForm": "BYTES", "bytesEncoding": "GZIP", "push.enabled": True})
    eq(plan19.expected_encoding("none-identity"), {"gzip_req": None, "plain_req": None})
    eq(plan19.expected_encoding("ttl1-objects"), {"gzip_req": "gzip", "plain_req": None})
    eq(plan19.expected_encoding("event-bytes-identity"), {"gzip_req": None, "plain_req": None})
    eq(plan19.app_env("ttl5-bytes-gzip")["MAP_TTL"], "5s")
    eq(plan19.app_env("sse500")["MAP_PUSH"], "true")
    eq(plan19.app_env("none-identity")["COMPRESSION"], "false")
    raises(lambda: plan19.expected_config("ttl9-objects"))
    raises(lambda: plan19.expected_config("sse700"))


def fake_cfg(cell, enc=None, **over):
    e = plan19.expected_config(cell)
    beans = {}
    for prefix, kv in e.items():
        props = beans.setdefault(prefix, {})
        for k, v in kv.items():
            if prefix == "server" and k.startswith("compression."):
                continue   # Spring Boot 3.5 configprops는 server.compression을 드러내지 않는다(실측) — 행동 대조로
            cur = props
            parts = k.split(".")
            for p in parts[:-1]:
                cur = cur.setdefault(p, {})
            cur[parts[-1]] = v
    for k, v in over.items():
        prefix, key = k.split("|")
        beans[prefix][key] = v
    probe = enc if enc is not None else {r: {"content_encoding": v, "status": 200, "body_bytes": 1} for r, v in plan19.expected_encoding(cell).items()}
    return {"configprops": [{"prefix": p, "properties": v} for p, v in beans.items()], "encoding_probe": probe}


@test
def config_check():
    rc, out = plan19.config_check("redis5-objects", fake_cfg("redis5-objects"))
    eq((rc, out["reasons"]), (0, []))
    eq(len(out["notes"]), 2, "compression 키 2개는 configprops 대신 행동 대조")
    rc, out = plan19.config_check("redis5-objects", fake_cfg("redis5-objects", **{"seat.seat-map|mode": "TTL"}))
    eq((rc, out["reasons"]), (1, ["cond-config-mismatch"]))
    bad = {"gzip_req": {"content_encoding": None, "status": 200}, "plain_req": {"content_encoding": None, "status": 200}}
    rc, out = plan19.config_check("none-gzip", fake_cfg("none-gzip", enc=bad))
    eq(rc, 1, "압축 켬 셀인데 gzip 요청에 Content-Encoding 없음")
    cfg = fake_cfg("none-gzip")
    del cfg["encoding_probe"]
    eq(plan19.config_check("none-gzip", cfg)[0], 1, "행동 대조 없음")
    eq(plan19.config_check("none-gzip", None)[0], 2)
    eq(plan19.config_check("bogus", fake_cfg("none-gzip"))[0], 2)
    cfg = fake_cfg("none-gzip")
    cfg["configprops"][[b["prefix"] for b in cfg["configprops"]].index("server")]["properties"]["compression"] = {"enabled": False, "mimeTypes": ["application/json"]}
    eq(plan19.config_check("none-gzip", cfg)[0], 1, "configprops가 compression을 드러내면 그 값도 대조")


@test
def order_and_render():
    w = plan19.order("wall")
    eq(len(w), 51)
    eq([s for s, _, _ in w], list(range(1, 52)))
    for r in (1, 2, 3):
        eq(sorted(c for _, rr, c in w if rr == r), sorted(c["name"] for c in plan19.CELLS))
    eq(w[0][2], plan19.CELLS[0]["name"])
    eq(w[17][2], plan19.CELLS[6]["name"], "회차 2는 6칸 회전")
    eq(w[34][2], plan19.CELLS[12]["name"], "회차 3은 12칸 회전")
    eq(plan19.order("fixed"), [(s, r, c) for s, r, c in w])
    eq(plan19.order("sse"), [(1, 1, "sse500"), (2, 1, "sse1000"), (3, 1, "sse2000")])
    p = plan19.render("wall", "none-gzip", 1)
    eq(p["planned"]["view"], [r * plan19.STEP_S for r in plan19.WALL_STEPS])
    eq(p["planned"]["pick"], plan19.W_RATE * plan19.STEP_S * len(plan19.WALL_STEPS))
    eq(p["k6"]["env"]["ACCEPT_GZIP"], "1")
    eq(p["k6"]["env"]["SAMPLE_EVERY"], "0", "벽 찾기는 화면 나이 표본 없음")
    eq(len(p["k6"]["env"]["VIEW_VUS"].split(",")), len(plan19.WALL_STEPS))
    raises(lambda: plan19.render("fixed", "none-gzip", 1))
    f = plan19.render("fixed", "none-identity", 2, fixed_rate=300)
    eq((f["steps"], f["k6"]["env"]["ACCEPT_GZIP"], f["sample_every"]), ([300.0], "0", plan19.STALE_SAMPLE_EVERY))
    eq(f["planned"]["view"], [300 * plan19.FIXED_S])
    s = plan19.render("sse", "sse1000", 1)
    eq((s["steps"], s["sse"]["conns"], s["push"], s["k6"]["env"]["STEPS"]), ([], 1000, True, ""))
    eq(plan19.render("wall", "none-gzip", 1, over={"steps": [20, 40], "stepS": 20})["planned"]["view"], [400, 800])
    raises(lambda: plan19.render("wall", "none-gzip", 1, over={"bogus": 1}))
    raises(lambda: plan19.render("wall", "none-gzip", 1, over={"steps": [40, 20]}))
    raises(lambda: plan19.render("wall", "none-gzip", 4))


@test
def fixed_rate_rule():
    lim = {c["name"]: 400 for c in plan19.CELLS}
    eq(plan19.fixed_rate_rule(lim), 320)                       # 400 × 0.8 = 320
    lim["redis5-objects"] = 205
    eq(plan19.fixed_rate_rule(lim), 160)                       # ⌊205 × 0.8 ÷ 10⌋ × 10 = ⌊16.4⌋ × 10
    lim2 = dict(lim)
    del lim2["none-gzip"]
    eq(plan19.fixed_rate_rule(lim2), None, "셀 빠짐")
    eq(plan19.fixed_rate_rule({c["name"]: 0 for c in plan19.CELLS}), None, "한계 0")


@test
def budget():
    b = plan19.budget()
    eq(b["problems"], [])
    eq((b["stages"]["wall"]["runs"], b["stages"]["fixed"]["runs"], b["stages"]["sse"]["runs"]), (51, 51, 3))
    want = sum(plan19.render("wall", c, r)["est_s"] for _, r, c in plan19.order("wall")) / 3600
    near(b["stages"]["wall"]["est_hours"], round(want, 2), 1e-9)
    old = plan19.STEP_S
    try:
        plan19.STEP_S = 60                                       # 8 × 60 = 480초 ≥ TTL 300 − 30 → 가정 2 위반
        assert any("가정 2" in p for p in plan19.budget()["problems"])
    finally:
        plan19.STEP_S = old


# ---- 벽 판정 · 환경 ----------------------------------------------------------------------------------------------------------------
JUDGE = {"map_p99_limit_ms": 500.0, "hold_p99_factor": 3.0, "hold_p99_floor_ms": 20.0, "err_rate_max": 0.01}


def st(i, rate, vp99, hp99, planned=1000, s5=0, conn=0, dropped=0):
    return {"step": i, "rate": rate, "view_p99": vp99, "hold_p99": hp99, "planned": planned, "s5": s5, "conn": conn, "dropped": dropped}


@test
def wall_verdict():
    v = summarize19.wall_verdict([st(0, 50, 100, 10), st(1, 100, 200, 50), st(2, 200, 450, 70), st(3, 400, 900, 30)], JUDGE)
    eq(v["baseline_eff_ms"], 20.0, "첫 계단 10ms < 하한 20ms")
    eq([s["why"] for s in v["steps"]], [[], [], ["hold-p99"], ["map-p99"]])   # 50 ≤ 60 · 70 > 60 · 900 > 500
    eq((v["first_fail"], v["limit"]), (2, 100))
    v = summarize19.wall_verdict([st(0, 50, 100, 30, planned=1000, s5=5, conn=3, dropped=3), st(1, 100, 100, 30)], JUDGE)
    near(v["steps"][0]["err_rate"], 0.011)
    eq((v["steps"][0]["why"], v["first_fail"], v["limit"]), (["errors"], 0, 0))
    v = summarize19.wall_verdict([st(0, 50, 100, 30, planned=1000, s5=10), st(1, 100, 499, 89)], JUDGE)
    eq((v["first_fail"], v["limit"], v["baseline_eff_ms"]), (None, 100, 30))   # 오류율 0.01은 상한 안 · 89 ≤ 90
    v = summarize19.wall_verdict([st(0, 50, None, None), st(1, 100, 100, 10)], JUDGE)
    eq((v["steps"][0]["why"], v["limit"]), (["no-sample"], 0))


@test
def conn_error_env():
    v = summarize19.wall_verdict([st(0, 50, 100, 30, conn=20), st(1, 100, 900, 30, conn=50)], JUDGE)
    eq(summarize19.conn_error_env("wall", v["steps"], v["first_fail"]), True, "버티는 계단의 연결 실패 = 환경")
    v = summarize19.wall_verdict([st(0, 50, 100, 30), st(1, 100, 900, 30, conn=50), st(2, 200, 100, 30, conn=1)], JUDGE)
    eq(summarize19.conn_error_env("wall", v["steps"], v["first_fail"]), False, "막힌 계단의 연결 실패 = 결과 · 그 뒤 계단은 보지 않음")
    eq(summarize19.conn_error_env("fixed", [st(0, 50, 100, 30, conn=1)], None), True)
    eq(summarize19.conn_error_env("fixed", [st(0, 50, 100, 30)], None), False)


# ---- 헛선점 · 화면 나이 ---------------------------------------------------------------------------------------------------------------
@test
def false_hold():
    rows = [{"k": "h", "st": 0, "s": 201}, {"k": "h", "st": 0, "s": 409, "c": "SEAT_NOT_AVAILABLE"}, {"k": "h", "st": 1, "s": 409, "c": "SEAT_NOT_AVAILABLE"},
            {"k": "h", "st": 1, "s": 409, "c": "HOLD_LIMIT_EXCEEDED"}, {"k": "m", "st": 0, "s": 200}, {"k": "r", "st": 1, "s": 204}]
    eq(stale19.false_hold(rows), {"attempts": 4, "ok": 1, "not_available": 2, "other": 1, "ratio": 0.5})
    eq(stale19.false_hold(rows, 0)["ratio"], 0.5)
    eq(stale19.false_hold(rows, 1), {"attempts": 2, "ok": 0, "not_available": 1, "other": 1, "ratio": 0.5})
    eq(stale19.false_hold([])["ratio"], None)


@test
def stale_ages():
    # 좌석 1: 1000 팔림 · 3000 빔 / 좌석 2: 2000 팔림 / 좌석 3: 5000 팔림(실패한 쓰기 · 다른 행은 무시)
    rows = [{"k": "h", "seat": 1, "s": 201, "t1": 1000}, {"k": "r", "seat": 1, "s": 204, "t1": 3000}, {"k": "h", "seat": 2, "s": 201, "t1": 2000},
            {"k": "h", "seat": 3, "s": 201, "t1": 5000}, {"k": "h", "seat": 4, "s": 409, "t1": 1500}, {"k": "r", "seat": 2, "s": 404, "t1": 2500}]
    ev = stale19.write_events(rows)
    eq(ev, {1: [(1000, False), (3000, True)], 2: [(2000, False)], 3: [(5000, False)]})
    samples = [{"t1": 2500, "sold": []},          # 좌석 1 늦음 1500 · 좌석 2 늦음 500(touched 2)
               {"t1": 3500, "sold": [1, 2]},      # 좌석 1 늦음 500(빔을 팔림으로) · 좌석 2 맞음(touched 2)
               {"t1": 4950, "sold": [2, 3]},      # 좌석 3: 아직 안 바뀜 · 50ms 뒤 팔림 응답 → 앞섬 · touched 2(좌석 1 · 2)
               {"t1": 6000, "sold": [2, 3, 9]},   # 좌석 9 = 설명 안 됨 · touched 3
               {"t1": 7000, "sold": None}]        # 파싱 실패 표본 — 빼고 센다
    out = stale19.stale(samples, ev, 100)
    eq((out["samples"], out["touched_pairs"], out["late_pairs"], out["ahead_pairs"], out["unexplained"]), (4, 9, 3, 1, 1))
    near(out["late_frac"], 3 / 9)
    eq((out["late_ms_p50"], out["late_ms_p99"]), (500, 1500))          # [500, 500, 1500] 가장 가까운 순위
    eq((out["resp_late_ms_p50"], out["resp_late_ms_p99"]), (0, 1500))  # [1500, 500, 0, 0] → 정렬 [0, 0, 500, 1500]
    out = stale19.stale(samples[:1], ev, 1000)                           # 허용 1000ms: 좌석 1의 다음 응답(3000 빔)이 500ms 뒤 → 앞섬
    eq((out["late_pairs"], out["ahead_pairs"], out["late_ms_p50"]), (1, 1, 500))


@test
def pct_rule():
    eq(stale19.pct([], 50), None)
    eq(stale19.pct([5], 99), 5)
    eq(stale19.pct(list(range(1, 101)), 99), 99)
    eq(stale19.pct(list(range(1, 101)), 50), 50)
    eq(stale19.pct([3, 1, 2], 50), 2)


# ---- 전파 지연 ---------------------------------------------------------------------------------------------------------------------
@test
def propagation():
    rows = [{"k": "h", "seat": 1, "s": 201, "t0": 1000, "t1": 1010}, {"k": "r", "seat": 1, "s": 204, "t0": 2000, "t1": 2010},
            {"k": "h", "seat": 2, "s": 201, "t0": 3000, "t1": 3020}, {"k": "h", "seat": 7, "s": 409, "t0": 3000, "t1": 3005}]
    w = sse19.writes_of(rows)
    eq(w, [(1, False, 1000, 1010), (1, True, 2000, 2010), (2, False, 3000, 3020)])
    conns = [{"c": 0, "t_snap": 100, "t_close": None}, {"c": 1, "t_snap": 2500, "t_close": None}, {"c": 2, "t_snap": None, "t_close": 50},
             {"c": 3, "t_snap": 100, "t_close": 1500}]
    frames = [{"c": 0, "t": 1030, "s": [[1, False]]}, {"c": 0, "t": 2050, "s": [[1, True]]}, {"c": 1, "t": 3100, "s": [[2, False]]}]
    out = sse19.propagation(conns, frames, w)
    # c0: w1 20 · w2 40 · w3 놓침 / c1: 첫 맵 2500 뒤의 w3만 80 / c2: 첫 맵 없음 / c3: w1 응답 1010 전엔 열림 · 1500에 닫혀 w2 · w3 제외 → w1 놓침
    eq((out["expected"], out["delivered"], out["missed"], out["coalesced"]), (5, 3, 2, 0))
    eq((out["lat_ms_p50"], out["lat_ms_p99"], out["lat_ms_max"]), (40, 80, 80))
    near(out["miss_frac"], 0.4)
    # 합쳐짐: 선점(1000) · 해제(1005)가 한 프레임(빔)으로 — 선점은 합쳐짐 · 해제는 35ms. 응답 순서가 엇갈린 늦은 선점 프레임도 선점에 붙는다
    w2 = [(5, False, 1000, 1010), (5, True, 1005, 1015), (6, False, 1000, 1100), (6, True, 1050, 1060)]
    fr = [{"c": 0, "t": 1050, "s": [[5, True]]}, {"c": 0, "t": 1070, "s": [[6, False]]}, {"c": 0, "t": 1080, "s": [[6, True]]}]
    out = sse19.propagation([{"c": 0, "t_snap": 0, "t_close": None}], fr, w2)
    eq((out["expected"], out["delivered"], out["coalesced"], out["missed"]), (4, 3, 1, 0))
    eq(sorted([out["lat_ms_p50"], out["lat_ms_max"]]), [20, 35])           # 지연 [35, −30, 20] → p50 20 · 최대 35


@test
def sse_parse_events():
    b = bytearray(b"event:snapshot\ndata:[{\"seatId\":1}]\n")
    evs, pos = sse19.parse_events(b, 0)
    eq((evs, pos), ([], 0))
    scan = len(b) - 1
    b += b"\n:ping\n\nevent:change\ndata:[{\"seatId\":1,\"available\":false}]\n\nevent:cha"
    evs, pos = sse19.parse_events(b, 0, scan)
    eq([e[0] for e in evs], ["snapshot", ":", "change"])
    eq(json.loads(evs[2][1]), [{"seatId": 1, "available": False}])
    eq(bytes(b[pos:]), b"event:cha")


# ---- 해제 · 파싱 ------------------------------------------------------------------------------------------------------------------
@test
def decode_aggregate():
    per = [{"gunzip_ms": [1, 2, 3], "parse_ms": [10, 20, 30], "wire_bytes": 100, "json_bytes": 1000},
           {"gunzip_ms": [4], "parse_ms": [40], "wire_bytes": 200, "json_bytes": 2000}]
    a = decode19.aggregate(per)
    eq((a["samples"], a["measurements"]), (2, 4))
    eq((a["gunzip_ms_p50"], a["gunzip_ms_p99"], a["parse_ms_p50"], a["parse_ms_p99"]), (2, 4, 20, 40))
    eq((a["decode_ms_p50"], a["decode_ms_p99"]), (22, 44))               # 같은 반복끼리 더함 [11, 22, 33, 44]
    eq((a["wire_bytes_p50"], a["json_bytes_p50"]), (100, 1000))
    body = json.dumps([{"seatId": i, "available": True} for i in range(1, 11)]).encode()
    un, pa, jb, n = decode19.measure(gzip.compress(body), True, 3)
    eq((len(un), len(pa), jb, n), (3, 3, len(body), 10))
    un, pa, jb, n = decode19.measure(body, False, 2)
    eq((un, jb), ([0.0, 0.0], len(body)))


# ---- 무효 분류 --------------------------------------------------------------------------------------------------------------------
CASES = [("ok", "valid"), ("", "harness"), ("invalid:k6-conn-error,cond-config-mismatch", "env"), ("invalid:cond-config-mismatch", "harness"),
         ("invalid:pc-link-down", "env"), ("invalid:pc-mem-low", "env"), ("invalid:pc-link-missing", "harness"), ("defect:consistency", "defect"),
         ("invalid:summarize-failed", "harness")]


@test
def kind_of_py_and_sh():
    for s, k in CASES:
        eq(summarize19.kind_of(s), k, s)
    src = (HERE / "campaign19.sh").read_text()
    start = src.index("kind_of() {")
    fn = src[start:src.index("\n}\n", start) + 3]
    script = fn + "\n" + "\n".join(f"kind_of '{s}'" for s, _ in CASES)
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True).stdout.split()
    eq(out, [k for _, k in CASES], "campaign19.sh kind_of")


@test
def stats_parse():
    rows = summarize19.stats_rows([{"t_ms": 10, "Name": "seatlab-app-1", "CPUPerc": "250.5%", "MemUsage": "1.5GiB / 2GiB"},
                                   {"t_ms": 20, "Name": "seatlab19local-db-1", "CPUPerc": "50%", "MemUsage": "100MiB / 4GiB"},
                                   {"t_ms": 30, "Name": "other-thing", "CPUPerc": "1%", "MemUsage": "1MiB / 1GiB"},
                                   {"t_ms": 40, "Name": "seatlab-app-1", "CPUPerc": "--", "MemUsage": "1GiB / 2GiB"}])
    eq([(r[0], r[1]) for r in rows], [(10, "app"), (20, "db"), (40, "app")])
    near(rows[0][2], 2.505)
    eq(rows[0][3], 1.5 * 2 ** 30)
    w = summarize19.window_stats(rows, 0, 40)
    near(w["app"]["cpu_mean"], 2.505)
    eq((w["app"]["n"], w["app"]["mem_max_mib"]), (2, 1536.0))
    eq(summarize19.window_stats(rows, 100, 200)["db"]["cpu_mean"], None)


# ---- 회차 요약 통합 ----------------------------------------------------------------------------------------------------------------
def make_rep(root, stage="fixed", cell="ttl1-objects", tweak=None):
    """손으로 짠 회차 폴더 — 고정 부하 30/s × 20초 · 앞 5초 제외 · 표본 1/10 · 쓰기: 선점 3(201 2 · 409 1) · 해제 1."""
    d = Path(root) / stage / cell / "rep1"
    d.mkdir(parents=True)
    over = {"fixedS": 20, "fixedWarmS": 5, "sampleEvery": 10, "decodeSamples": 2} if stage == "fixed" else {"steps": [10, 20], "stepS": 20, "stepWarmS": 5}
    plan = plan19.render(stage, cell, 1, fixed_rate=30 if stage == "fixed" else None, over=over)
    plan["planned"]["pick"] = 3
    (d / "plan.json").write_text(json.dumps(plan))
    t0 = 1_000_000
    m = {}
    for i, r in enumerate(plan["steps"]):
        n = int(r * plan["step_s"])
        m.update({f"iterations{{scenario:view{i}}}": {"values": {"count": n}}, f"dropped_iterations{{scenario:view{i}}}": {"values": {"count": 0}},
                  f"view_n_{i}": {"values": {"count": n}}, f"view_ok_{i}": {"values": {"count": n}}, f"view_gzip_{i}": {"values": {"count": n}},
                  f"view_judged_{i}": {"values": {"count": n - 50}}, f"view_ms_{i}": {"values": {"p(50)": 10.0 + i, "p(99)": 40.0 + i * 100}},
                  f"view_ttfb_{i}": {"values": {"p(99)": 30.0}}})
    m["dropped_iterations{scenario:pick}"] = {"values": {"count": 0}}
    (d / "k6-summary.json").write_text(json.dumps({"metrics": m}))
    rows = [{"k": "m", "st": 0, "s": 200}, {"k": "m", "st": 0, "s": 200}, {"k": "m", "st": 0, "s": 200},
            {"k": "h", "st": 0, "el": 6000, "seat": 1, "s": 201, "t0": t0 + 1000, "t1": t0 + 1010, "ms": 10.0},
            {"k": "h", "st": 0, "el": 7000, "seat": 2, "s": 201, "t0": t0 + 2000, "t1": t0 + 2010, "ms": 12.0},
            {"k": "h", "st": 0, "el": 8000, "seat": 2, "s": 409, "c": "SEAT_NOT_AVAILABLE", "t0": t0 + 2500, "t1": t0 + 2505, "ms": 5.0},
            {"k": "r", "st": 0, "seat": 1, "s": 204, "t0": t0 + 3000, "t1": t0 + 3008, "ms": 8.0}]
    if stage == "fixed":
        n_samples = int(plan["steps"][0] * plan["step_s"] / plan["sample_every"])
        for j in range(n_samples):
            t = t0 + 100 * j
            sold = [x for x, ts in ((1, (t0 + 1010, t0 + 3008)), (2, (t0 + 2010, 10 ** 12))) if ts[0] <= t < ts[1]]
            rows.append({"k": "v", "st": 0, "t0": t - 5, "t1": t, "s": 200, "n": plan["seed"]["seats"], "sold": sold})
    with gzip.open(d / "rows19.log.gz", "wt") as f:
        for r in rows:
            f.write(json.dumps({"level": "info", "msg": json.dumps(r), "source": "console"}) + "\n")
    (d / "app-config.json").write_text(json.dumps(fake_cfg(cell)))
    (d / "consistency.json").write_text(json.dumps({"seats": 10000, "v_duplicate_hold_seats": 0, "v_over_limit_users": 0, "max_per_user": 1}))
    (d / "db-dump.json").write_text(json.dumps({"held": [2]}))
    (d / "pc-link.json").write_text(json.dumps({"readable": True, "down": 0}))
    (d / "k6-window.json").write_text(json.dumps({"t0_ms": 0, "t1_ms": 100_000}))
    (d / "timeline-stats.jsonl").write_text("\n".join(json.dumps({"t_ms": t, "Name": f"seatlab-{n}-1", "CPUPerc": f"{c}%", "MemUsage": "100MiB / 2GiB"})
                                                     for t in range(0, 100_000, 1000) for n, c in (("app", 200), ("db", 50), ("redis", 1))) + "\n")
    (d / "timeline-client.jsonl").write_text(json.dumps({"mem_avail_kb": 20_000_000}) + "\n")
    if stage == "fixed":
        (d / "decode.json").write_text(json.dumps({"samples": 2, "decode_ms_p50": 18.0, "decode_ms_p99": 22.0, "wire_bytes_p50": 54000}))
    if tweak:
        tweak(d)
    return d


@test
def rep_summary_ok():
    with tempfile.TemporaryDirectory() as tmp:
        out, status = summarize19.rep_summary(make_rep(tmp))
        eq(status, "ok", f"{out.get('reasons')}")
        eq(out["false_hold"], {"attempts": 3, "ok": 2, "not_available": 1, "other": 0, "ratio": 1 / 3})
        eq((out["steps"][0]["hold_n"], out["steps"][0]["hold_p99"]), (3, 12.0))   # el 6000 · 7000 · 8000 ≥ 5초
        eq(out["stale"]["late_pairs"], 0, "표본이 쓰기 기록과 같다")
        eq((out["stale_samples"]["good"], out["stale_samples"]["expected"]), (60, 60.0))
        eq(out["client_ms"], {"p50": 28.0, "p99": 62.0})                            # 10 + 18 · 40 + 22
        near(out["resources"]["app"]["cpu_mean"], 2.0)
        near(out["resources"]["db"]["cpu_mean"], 0.5)
        eq(out["write_record"]["ok"], True)
        eq(out["overload"], False)
        out, status = summarize19.rep_summary(make_rep(tmp + "/w", stage="wall", cell="none-gzip"))
        eq(status, "ok", f"{out.get('reasons')}")
        eq((out["wall"]["first_fail"], out["wall"]["limit"]), (None, 20))           # p99 40 · 140 ≤ 500


@test
def rep_summary_invalid_and_defect():
    def viol(d):
        (d / "consistency.json").write_text(json.dumps({"v_duplicate_hold_seats": 1, "max_per_user": 1}))

    def held(d):
        (d / "db-dump.json").write_text(json.dumps({"held": [1, 2]}))

    def link(d):
        (d / "pc-link.json").write_text(json.dumps({"readable": True, "down": 1}))

    def nolink(d):
        (d / "pc-link.json").unlink()

    def fewer(d):
        p = d / "rows19.log.gz"
        with gzip.open(p, "rt") as f:
            lines = f.readlines()
        keep = [x for x in lines if '\\"k\\": \\"v\\"' not in x] + [x for x in lines if '\\"k\\": \\"v\\"' in x][:50]
        with gzip.open(p, "wt") as f:
            f.writelines(keep)

    def conn(d):
        s = json.loads((d / "k6-summary.json").read_text())
        s["metrics"]["view_conn_0"] = {"values": {"count": 3}}
        (d / "k6-summary.json").write_text(json.dumps(s))

    def count(d):
        s = json.loads((d / "k6-summary.json").read_text())
        s["metrics"]["iterations{scenario:view0}"]["values"]["count"] -= 10
        (d / "k6-summary.json").write_text(json.dumps(s))

    def enc(d):
        s = json.loads((d / "k6-summary.json").read_text())
        s["metrics"]["view_gzip_0"]["values"]["count"] = 0
        (d / "k6-summary.json").write_text(json.dumps(s))

    with tempfile.TemporaryDirectory() as tmp:
        for i, (tw, want, kind) in enumerate([(viol, "defect:consistency", "defect"), (held, "invalid:write-record-mismatch", "harness"),
                                               (link, "invalid:pc-link-down", "env"), (nolink, "invalid:pc-link-missing", "harness"),
                                               (fewer, "invalid:sample-missing", "harness"), (conn, "invalid:k6-conn-error", "env"),
                                               (count, "invalid:request-count-mismatch", "harness"), (enc, "invalid:accept-encoding-mismatch", "harness")]):
            _, status = summarize19.rep_summary(make_rep(f"{tmp}/{i}", tweak=tw))
            eq(status, want, tw.__name__)
            eq(summarize19.kind_of(status), kind, tw.__name__)


# ---- 캠페인 판정 규칙 --------------------------------------------------------------------------------------------------------------
@test
def decide_rule():
    row = lambda fh, hp, db: {"false_hold": fh, "hold_p99": hp, "db_cpu": db}  # noqa: E731
    fixed = {"none-gzip": row(0.30, 20, 1.0), "none-identity": row(0.30, 20, 1.0),
             "ttl1-bytes-gzip": row(0.31, 25, 0.30),          # +1%p · 25 ≤ 30 → 후보
             "ttl5-bytes-gzip": row(0.35, 22, 0.10),          # +5%p → 탈락
             "event-bytes-gzip": row(0.30, 40, 0.20),         # 40 > 30 → 탈락
             "redis1-objects": row(0.30, 20, 0.33),           # 후보 · DB CPU 0.33 − 0.30 ≤ 0.05 → 동률
             "ttl1-bytes-identity": row(0.305, 21, 0.31),     # none-identity 대비 후보 · 동률
             "redis5-objects": row(None, 20, 0.1)}            # 값 없음
    wall = {"ttl1-bytes-gzip": {"limit": 800}, "redis1-objects": {"limit": 1200}, "ttl1-bytes-identity": {"limit": 900}}
    d = summarize19.decide(fixed, wall)
    eq(sorted(d["candidates"]), ["redis1-objects", "ttl1-bytes-gzip", "ttl1-bytes-identity"])
    eq(d["rejected"], {"ttl5-bytes-gzip": "false-hold", "event-bytes-gzip": "hold-p99", "redis5-objects": "판정 불가(값 없음)"})
    eq(sorted(d["tied"]), ["redis1-objects", "ttl1-bytes-gzip", "ttl1-bytes-identity"])
    eq(d["best"], "redis1-objects")
    eq(summarize19.decide(fixed)["best"], "ttl1-bytes-gzip", "벽 한계가 없으면 DB CPU가 낮은 쪽")


@test
def campaign_table_and_fixed_rate():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for c in plan19.CELLS:
            for r, lim in ((1, 400), (2, 300), (3, 500)):
                d = root / c["name"] / f"rep{r}"
                d.mkdir(parents=True)
                (d / "summary19.json").write_text(json.dumps({"status": "ok", "stage": "wall", "cell": c["name"], "wall": {"limit": lim if c["name"] != "event-objects" else lim // 2}}))
        bad = root / "none-gzip" / "rep1.attempt1"
        bad.mkdir()
        (bad / "summary19.json").write_text(json.dumps({"status": "ok", "stage": "wall", "cell": "none-gzip", "wall": {"limit": 1}}))
        t = summarize19.campaign_table(root)
        eq((t["none-gzip"]["reps"], t["none-gzip"]["limit"], t["none-gzip"]["limit_range"]), (3, 400, [300, 500]))
        eq(t["event-objects"]["limit"], 200)
        eq(summarize19.fixed_rate(root), 160)                 # ⌊200 × 0.8 ÷ 10⌋ × 10


def main():
    ok = 0
    for fn in TESTS:
        try:
            fn()
            ok += 1
            print(f"통과 {fn.__name__}")
        except Exception:   # noqa: BLE001
            print(f"실패 {fn.__name__}\n{traceback.format_exc()}")
    print(f"selftest19: 통과 {ok} / {len(TESTS)}")
    return 0 if ok == len(TESTS) else 1


if __name__ == "__main__":
    sys.exit(main())
