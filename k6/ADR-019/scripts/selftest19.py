#!/usr/bin/env python3
"""ADR-019 하네스 자체 시험(하네스 설계 §7 · 서버 없이 돈다). 작은 고정 입력의 기대값은 손으로 계산해 시험 안에 적었다.

    python3 k6/ADR-019/scripts/selftest19.py   → 시험마다 한 줄 · 끝 줄 "selftest19: 통과 n / n" · 실패가 있으면 exit 1

덮는 것: plan19(셀 17 · 기대 설정 · 응답 압축 행동 대조 · 설정 대조 · 앱 CPU 실효 대조 · 순서 · 렌더 · 계단 오르기 · 네트워크에 막힌 셀 · 시간 예산) ·
계단 판정(T 찾기 — 도착률 계단 → T 후보 · resource 회차 판정) · 연결 실패의 환경 판정 · 헛선점 비율 · 화면 나이(표본 + 쓰기 기록 → 좌석 단위 늦음) ·
전파 지연(합쳐짐 · 놓침) · 해제 · 파싱 집계 · 무효 분류(summarize19 · campaign19.sh 같은 규칙) · 회차 요약 통합(정상 · 기준 어김 = 결과 · 결함 · 무효) ·
자원 계단 캠페인(다음 계단 · 재측정 · stuck · 건너뜀 · 네트워크에 막힘 · 3회 필요 자원 규칙 · 최대 계단 표 · c(T) · D 추정 필요 코어 ·
Q/A 31 판정 — 최소 D 추정 코어 · 헛선점 상한 · 동률 규칙 · 최대 계단 실패 제외 · 자원 배수(캐시 없음 불가 포함) · 불가 · 판정 보류)."""
import copy
import gzip
import json
import shutil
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


def fake_cfg(cell, enc=None, cpus=None, **over):
    e = plan19.expected_config(cell, cpus)
    beans = {}
    for prefix, kv in e.items():
        if prefix == "app_cpus":
            continue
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
    out = {"configprops": [{"prefix": p, "properties": v} for p, v in beans.items()], "encoding_probe": probe}
    if cpus is not None:
        out["containers"] = [{"name": "/seatlab-app-1", "cpu": int(cpus * 1e9), "mem": 4 * 2 ** 30}, {"name": "/seatlab-db-1", "cpu": 4_000_000_000, "mem": 1}]
        out["system_cpu_count"] = int(cpus)
    return out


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
def config_check_app_cpus():
    eq(plan19.expected_config("none-gzip", 4)["app_cpus"], {"nano_cpus": 4_000_000_000, "system_cpu_count": 4})
    eq("app_cpus" in plan19.expected_config("none-gzip"), False, "앱 CPU를 주지 않으면 대조하지 않음")
    rc, out = plan19.config_check("ttl1-objects", fake_cfg("ttl1-objects", cpus=2), 2)
    eq((rc, out["reasons"], out["detail"]), (0, [], []))
    rc, out = plan19.config_check("ttl1-objects", fake_cfg("ttl1-objects", cpus=2), 4)                     # 컨테이너 2코어인데 계단 4
    eq(rc, 1)
    eq([d.split(":")[0] for d in out["detail"]], ["app NanoCpus", "system.cpu.count"])
    cfg = fake_cfg("ttl1-objects", cpus=4)
    cfg["system_cpu_count"] = 16                                                                          # JVM이 호스트 CPU를 본다(제한 안 걸림)
    eq(plan19.config_check("ttl1-objects", cfg, 4)[1]["detail"], ["system.cpu.count: 기대 4 · 실제 16"])
    cfg = fake_cfg("ttl1-objects", cpus=4)
    del cfg["containers"]
    eq(plan19.config_check("ttl1-objects", cfg, 4)[0], 1, "컨테이너 자원을 못 읽으면 불일치")


@test
def order_and_render():
    w = plan19.order("resource")
    eq(len(w), 51)
    eq([s for s, _, _ in w], list(range(1, 52)))
    for r in (1, 2, 3):
        eq(sorted(c for _, rr, c in w if rr == r), sorted(c["name"] for c in plan19.CELLS))
    eq(w[0][2], plan19.CELLS[0]["name"])
    eq(w[17][2], plan19.CELLS[6]["name"], "회차 2는 6칸 회전")
    eq(w[34][2], plan19.CELLS[12]["name"], "회차 3은 12칸 회전")
    eq(plan19.order("sse"), [(1, 1, "sse500"), (2, 1, "sse1000"), (3, 1, "sse2000")])
    raises(lambda: plan19.order("tfind"))
    raises(lambda: plan19.order("wall"))
    p = plan19.render("resource", "none-identity", 2, cpus=4)
    eq((p["cpus"], p["slot"], p["res"]["APP_CPUS"], p["res_local"]["APP_CPUS"]), (4.0, "none-identity/c4", "4", "4"))
    eq({k: v for k, v in p["res"].items() if k != "APP_CPUS"}, {k: v for k, v in plan19.RES.items() if k != "APP_CPUS"}, "앱 CPU 밖 자원은 같다(M2)")
    eq((p["steps"], p["k6"]["env"]["ACCEPT_GZIP"], p["sample_every"], p["w_rate"]), ([float(plan19.T_RATE)], "0", plan19.STALE_SAMPLE_EVERY, plan19.W_RATE))
    eq(p["planned"], {"view": [plan19.T_RATE * plan19.RES_S], "pick": plan19.W_RATE * plan19.RES_S})
    eq(p["decode"]["samples"], plan19.DECODE_SAMPLES)
    eq(p["expected_config"]["app_cpus"]["nano_cpus"], 4_000_000_000)
    eq(p["judge"]["hold_p99_limit_ms"], plan19.HOLD_P99_LIMIT_MS)
    eq(plan19.render("resource", "none-gzip", 1, cpus=1)["k6"]["env"], plan19.render("resource", "none-gzip", 1, cpus=10)["k6"]["env"],
       "앱 CPU가 달라도 부하(k6 환경 · 시드)는 같다")
    raises(lambda: plan19.render("resource", "none-gzip", 1))                     # --cpus 없음
    raises(lambda: plan19.render("resource", "none-gzip", 1, cpus=3))             # 계단 밖
    raises(lambda: plan19.render("resource", "none-gzip", 4, cpus=1))             # 회차 4
    t = plan19.render("tfind", "none-gzip", 1)
    eq((t["cpus"], t["slot"], t["res"]["APP_CPUS"], t["sample_every"], t["decode"]["samples"]), (float(plan19.cpu_max()), "none-gzip", str(plan19.cpu_max()), 0, 0))
    eq(t["planned"]["view"], [r * plan19.STEP_S for r in plan19.TFIND_STEPS])
    eq(t["planned"]["pick"], plan19.W_RATE * plan19.STEP_S * len(plan19.TFIND_STEPS))
    eq(len(t["k6"]["env"]["VIEW_VUS"].split(",")), len(plan19.TFIND_STEPS))
    raises(lambda: plan19.render("tfind", "ttl1-objects", 1))                     # T 찾기는 none-gzip만
    raises(lambda: plan19.render("tfind", "none-gzip", 1, cpus=4))                # 최대 계단 고정
    eq(plan19.render("tfind", "none-gzip", 1, over={"steps": [20, 40], "stepS": 20})["planned"]["view"], [400, 800])
    raises(lambda: plan19.render("tfind", "none-gzip", 1, over={"steps": [40, 20]}))
    s = plan19.render("sse", "sse1000", 1)
    eq((s["steps"], s["sse"]["conns"], s["push"], s["k6"]["env"]["STEPS"], s["res"]["APP_CPUS"]), ([], 1000, True, "", str(plan19.cpu_max())))
    eq(plan19.render("resource", "none-gzip", 1, cpus=1, over={"rate": 20, "resS": 30})["planned"]["view"], [600])
    raises(lambda: plan19.render("resource", "none-gzip", 1, cpus=1, over={"bogus": 1}))
    raises(lambda: plan19.render("resource", "none-gzip", 1, cpus=1, over={"rate": 0}))


@test
def climb():
    L = [1, 2, 4, 8, 10]
    eq(plan19.climb({}, L), {"next": 1, "skipped": [], "skipped_stuck": [], "needed": None})
    eq(plan19.climb({1: "fail"}, L)["next"], 2)
    eq(plan19.climb({1: "fail", 2: "pass"}, L), {"next": 10, "skipped": [4, 8], "skipped_stuck": [], "needed": 2})       # 통과 → 위는 최대 계단만
    eq(plan19.climb({1: "fail", 2: "pass", 10: "pass"}, L), {"next": None, "skipped": [4, 8], "skipped_stuck": [], "needed": 2})
    eq(plan19.climb({1: "pass", 10: "fail"}, L), {"next": None, "skipped": [2, 4, 8], "skipped_stuck": [], "needed": 1})  # 단조 아님 — 표에서 표지
    eq(plan19.climb({c: "fail" for c in L}, L), {"next": None, "skipped": [], "skipped_stuck": [], "needed": None})        # 최대 계단도 어김 → 불가
    eq(plan19.climb({1: "fail", 2: "fail", 4: "fail", 8: "fail", 10: "pass"}, L)["needed"], 10)
    eq(plan19.climb({1: "fail", 2: "stuck"}, L), {"next": 10, "skipped": [], "skipped_stuck": [4, 8], "needed": None})   # 무효로 남음 → 위는 판정 불가
    eq(plan19.climb({1: "fail", 2: "stuck", 10: "pass"}, L)["needed"], None, "stuck 위의 통과는 필요 자원이 아니다(사이 계단을 모름)")
    eq(plan19.climb({10: "stuck"}, [10]), {"next": None, "skipped": [], "skipped_stuck": [], "needed": None})


@test
def budget():
    b = plan19.budget()
    eq(b["problems"], [])
    r = b["stages"]["resource"]
    # T 500 > 170 → identity 6방식(none-identity + bytes-identity 5) × 3회 = 18자리는 최대 계단 1회 · 나머지 33자리는 2(첫 계단 통과 + 최대) ~ 5(계단 전부)
    eq((plan19.T_RATE, plan19.D_RATE), (500, 40_000), "Q/A 30")
    eq((r["slots"], r["net_bound_slots"], r["runs_min"], r["runs_max"]), (51, 18, 18 + 33 * 2, 18 + 33 * 5))   # 84 · 183
    eq(r["net_bound_cells"], ["none-identity", "ttl1-bytes-identity", "ttl5-bytes-identity", "redis1-bytes-identity", "redis5-bytes-identity", "event-bytes-identity"])
    one = plan19.render("resource", "none-gzip", 1, cpus=1)["est_s"]
    near(r["est_hours_max"], round(183 * one / 3600, 2))
    near(r["est_hours_min"], round(84 * one / 3600, 2))
    eq(b["stages"]["sse"]["runs"], 3)
    eq(plan19.CPU_MAX_ALLOWED, 10, ".164 16스레드 − DB 4 − Redis 1 − 여유 1")
    for name, val, want in (("CPU_STEPS", [1, 2, 4, 8, 12], "최대 계단 12 > 허용 10"), ("CPU_STEPS", [2, 1, 10], "오름차순"),
                            ("RES_S", 270, "자원 계단 부하"), ("TFIND_STEPS", [10, 20, 30, 40, 50, 60, 70, 80, 90], "T 찾기 부하"), ("T_RATE", 0, "양수"),
                            ("D_RATE", 400, "필요 부하 D")):
        old = getattr(plan19, name)
        try:
            setattr(plan19, name, val)
            assert any(want in p for p in plan19.budget()["problems"]), (name, val, plan19.budget()["problems"])
        finally:
            setattr(plan19, name, old)


@test
def net_bound_cells():
    eq(plan19.IDENTITY_NET_RATE, 170)
    eq([c["name"] for c in plan19.CELLS if plan19.net_bound(c["name"])],
       ["none-identity", "ttl1-bytes-identity", "ttl5-bytes-identity", "redis1-bytes-identity", "redis5-bytes-identity", "event-bytes-identity"], "T 500 × 0.7MB ≈ 350MB/s > 125MB/s")
    eq((plan19.net_bound("none-gzip"), plan19.net_bound("ttl1-objects"), plan19.net_bound("sse500"), plan19.net_bound("bogus")), (False, False, False, False))
    eq((plan19.net_bound("none-identity", 170), plan19.net_bound("none-identity", 171)), (False, True), "경계: 한도 초과만 막힘")
    eq(plan19.ladder_of("none-identity"), [10])
    eq(plan19.ladder_of("none-gzip"), [1, 2, 4, 8, 10])
    eq(plan19.ladder_of("none-identity", [2, 6]), [6])
    assert "350MB/s" in plan19.net_bound_reason() and "1Gbps" in plan19.net_bound_reason(), plan19.net_bound_reason()
    old = plan19.T_RATE
    try:
        plan19.T_RATE = 150                                     # T가 한도 안이면 identity 셀도 계단을 오른다
        eq(plan19.ladder_of("none-identity"), [1, 2, 4, 8, 10])
        eq(plan19.budget()["stages"]["resource"]["runs_max"], 51 * 5)
    finally:
        plan19.T_RATE = old
    r = subprocess.run([sys.executable, str(HERE / "plan19.py"), "--net-bound", "event-bytes-identity"], capture_output=True, text=True)
    eq(r.returncode, 0)
    assert "네트워크에 막힘" in r.stdout, r.stdout
    eq(subprocess.run([sys.executable, str(HERE / "plan19.py"), "--net-bound", "event-bytes-gzip"], capture_output=True, text=True).returncode, 1)


# ---- 계단 판정 · 환경 --------------------------------------------------------------------------------------------------------------
JUDGE = {"map_p99_limit_ms": 500.0, "hold_p99_limit_ms": 60.0, "err_rate_max": 0.01}


def st(i, rate, vp99, hp99, planned=1000, s5=0, conn=0, dropped=0):
    return {"step": i, "rate": rate, "view_p99": vp99, "hold_p99": hp99, "planned": planned, "s5": s5, "conn": conn, "dropped": dropped}


@test
def ladder_verdict_tfind():
    v = summarize19.ladder_verdict([st(0, 50, 100, 10), st(1, 100, 200, 60), st(2, 200, 450, 70), st(3, 400, 900, 30)], JUDGE)
    eq([s["why"] for s in v["steps"]], [[], [], ["hold-p99"], ["map-p99"]])   # 60 ≤ 60 · 70 > 60 · 900 > 500
    eq((v["first_fail"], v["limit"]), (2, 100), "T 후보 = 처음 어긴 계단 바로 아래")
    v = summarize19.ladder_verdict([st(0, 50, 100, 30, planned=1000, s5=5, conn=3, dropped=3), st(1, 100, 100, 30)], JUDGE)
    near(v["steps"][0]["err_rate"], 0.011)
    eq((v["steps"][0]["why"], v["first_fail"], v["limit"]), (["errors"], 0, 0))
    v = summarize19.ladder_verdict([st(0, 50, 100, 30, planned=1000, s5=10), st(1, 100, 499, 59)], JUDGE)
    eq((v["first_fail"], v["limit"]), (None, 100))                           # 오류율 0.01은 상한 안 · 다 지키면 마지막 계단
    v = summarize19.ladder_verdict([st(0, 50, None, None), st(1, 100, 100, 10)], JUDGE)
    eq((v["steps"][0]["why"], v["limit"]), (["no-sample"], 0))
    eq(summarize19.judge_step(st(0, 100, 501, 61, planned=100, dropped=2), JUDGE), (["map-p99", "hold-p99", "errors"], 0.02), "resource 회차 판정")


@test
def conn_error_env():
    v = summarize19.ladder_verdict([st(0, 50, 100, 30, conn=20), st(1, 100, 900, 30, conn=50)], JUDGE)
    eq(summarize19.conn_error_env("tfind", v["steps"], v["first_fail"]), True, "버티는 계단의 연결 실패 = 환경")
    v = summarize19.ladder_verdict([st(0, 50, 100, 30), st(1, 100, 900, 30, conn=50), st(2, 200, 100, 30, conn=1)], JUDGE)
    eq(summarize19.conn_error_env("tfind", v["steps"], v["first_fail"]), False, "막힌 계단의 연결 실패 = 결과 · 그 뒤 계단은 보지 않음")
    v = summarize19.ladder_verdict([st(0, 100, 100, 30, conn=1)], JUDGE)
    eq(summarize19.conn_error_env("resource", v["steps"], v["first_fail"]), True, "기준을 지킨 resource 회차의 연결 실패 = 환경")
    v = summarize19.ladder_verdict([st(0, 100, 900, 30, conn=40)], JUDGE)
    eq(summarize19.conn_error_env("resource", v["steps"], v["first_fail"]), False, "어긴 resource 회차(자원 부족)의 연결 실패 = 결과")
    eq(summarize19.conn_error_env("sse", [st(0, 50, 100, 30, conn=1)], None), True)
    eq(summarize19.conn_error_env("sse", [st(0, 50, 100, 30)], None), False)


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
def make_rep(root, stage="resource", cell="ttl1-objects", tweak=None):
    """손으로 짠 회차 폴더 — resource: 앱 CPU 1 · 부하 30/s × 20초 · 앱 5초 제외 · 표본 1/10 / tfind: 10 · 20/s × 20초.
    쓰기: 선점 3(201 2 · 409 1) · 해제 1 · Redis 실패 2 → 7(op get 5)."""
    cpus = 1 if stage == "resource" else None
    over = ({"rate": 30, "resS": 20, "resWarmS": 5, "sampleEvery": 10, "decodeSamples": 2} if stage == "resource"
            else {"steps": [10, 20], "stepS": 20, "stepWarmS": 5})
    plan = plan19.render(stage, cell, 1, cpus=cpus, over=over)
    d = Path(root) / stage / plan["slot"] / "rep1"
    d.mkdir(parents=True)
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
    if stage == "resource":
        n_samples = int(plan["steps"][0] * plan["step_s"] / plan["sample_every"])
        for j in range(n_samples):
            t = t0 + 100 * j
            sold = [x for x, ts in ((1, (t0 + 1010, t0 + 3008)), (2, (t0 + 2010, 10 ** 12))) if ts[0] <= t < ts[1]]
            rows.append({"k": "v", "st": 0, "t0": t - 5, "t1": t, "s": 200, "n": plan["seed"]["seats"], "sold": sold})
    with gzip.open(d / "rows19.log.gz", "wt") as f:
        for r in rows:
            f.write(json.dumps({"level": "info", "msg": json.dumps(r), "source": "console"}) + "\n")
    (d / "app-config.json").write_text(json.dumps(fake_cfg(cell, cpus=plan["cpus"])))
    (d / "consistency.json").write_text(json.dumps({"seats": 10000, "v_duplicate_hold_seats": 0, "v_over_limit_users": 0, "max_per_user": 1}))
    (d / "db-dump.json").write_text(json.dumps({"held": [2]}))
    (d / "pc-link.json").write_text(json.dumps({"readable": True, "down": 0}))
    (d / "k6-window.json").write_text(json.dumps({"t0_ms": 0, "t1_ms": 100_000}))
    (d / "timeline-stats.jsonl").write_text("\n".join(json.dumps({"t_ms": t, "Name": f"seatlab-{n}-1", "CPUPerc": f"{c}%", "MemUsage": "100MiB / 2GiB"})
                                                     for t in range(0, 100_000, 1000) for n, c in (("app", 200), ("db", 50), ("redis", 1))) + "\n")
    (d / "timeline-client.jsonl").write_text(json.dumps({"mem_avail_kb": 20_000_000}) + "\n")
    (d / "snap-before.json").write_text(json.dumps({"seat.seatmap.redis.failures": {"COUNT": 2.0}}))
    (d / "snap-after.json").write_text(json.dumps({"seat.seatmap.redis.failures": {"COUNT": 7.0}, "seat.seatmap.redis.failures{op:get}": {"COUNT": 5.0}}))
    if stage == "resource":
        (d / "decode.json").write_text(json.dumps({"samples": 2, "decode_ms_p50": 18.0, "decode_ms_p99": 22.0, "wire_bytes_p50": 54000}))
    if tweak:
        tweak(d)
    return d


@test
def rep_summary_ok():
    with tempfile.TemporaryDirectory() as tmp:
        d = make_rep(tmp)
        eq(d.relative_to(tmp).as_posix(), "resource/ttl1-objects/c1/rep1", "자리 폴더 = <셀>/c<앱 CPU>")
        out, status = summarize19.rep_summary(d)
        eq(status, "ok", f"{out.get('reasons')}")
        eq(out["false_hold"], {"attempts": 3, "ok": 2, "not_available": 1, "other": 0, "ratio": 1 / 3})
        eq((out["steps"][0]["hold_n"], out["steps"][0]["hold_p99"]), (3, 12.0))   # el 6000 · 7000 · 8000 ≥ 5초
        eq(out["stale"]["late_pairs"], 0, "표본이 쓰기 기록과 같다")
        eq((out["stale_samples"]["good"], out["stale_samples"]["expected"]), (60, 60.0))
        eq(out["client_ms"], {"p50": 28.0, "p99": 62.0})                            # 10 + 18 · 40 + 22
        eq(out["write_record"]["ok"], True)
        r = out["resource"]
        eq((r["cpus"], r["rate"], r["pass"], r["why"]), (1.0, 30.0, True, []))
        eq((r["view_p50"], r["view_p99"], r["hold_p99"], r["client_p50"], r["client_p99"], r["wire_bytes"]), (10.0, 40.0, 12.0, 28.0, 62.0, 54000))
        near(r["false_hold"], 1 / 3)
        near(r["app_cpu"], 2.0)                                                       # 판정 구간(5~20초) docker stats 평균
        near(r["db_cpu"], 0.5)
        eq((r["app_mem_max_mib"], r["redis_failures"], r["network_bound"]), (100.0, 5.0, False))
        out, status = summarize19.rep_summary(make_rep(tmp + "/t", stage="tfind", cell="none-gzip"))
        eq(status, "ok", f"{out.get('reasons')}")
        eq((out["tfind"]["first_fail"], out["tfind"]["limit"], out["tfind"]["cpus"]), (None, 20, float(plan19.cpu_max())))   # p99 40 · 140 ≤ 500
        eq("resource" in out, False)


@test
def rep_summary_resource_fail_is_result():
    def slow(d):   # 앱 CPU 부족 — 조회 p99 900 · 연결 실패 40(막힌 회차의 연결 실패 = 결과 · 오류율로 센다)
        s = json.loads((d / "k6-summary.json").read_text())
        s["metrics"]["view_ms_0"]["values"]["p(99)"] = 900.0
        s["metrics"]["view_conn_0"] = {"values": {"count": 40}}
        s["metrics"]["view_n_0"]["values"]["count"] = 600
        s["metrics"]["view_ok_0"]["values"]["count"] = 560
        s["metrics"]["view_gzip_0"]["values"]["count"] = 560
        (d / "k6-summary.json").write_text(json.dumps(s))

    with tempfile.TemporaryDirectory() as tmp:
        out, status = summarize19.rep_summary(make_rep(tmp, tweak=slow))
        eq(status, "ok", f"{out.get('reasons')}")
        eq((out["resource"]["pass"], out["resource"]["why"]), (False, ["map-p99", "errors"]))
        near(out["resource"]["err_rate"], 40 / 600)
        eq(out["overload_tolerated"], [])

        def slow_cut(d):   # 과부하 + gracefulStop이 끊은 반복(보낸 + 보내지 못한 ≠ 계획 · 쓰기 기록 어긋남 · 표본 curl 시간 초과) — 결과이지 무효가 아니다
            slow(d)
            s = json.loads((d / "k6-summary.json").read_text())
            s["metrics"]["iterations{scenario:view0}"]["values"]["count"] = 580
            s["metrics"]["view_n_0"]["values"]["count"] = 580
            (d / "k6-summary.json").write_text(json.dumps(s))
            (d / "db-dump.json").write_text(json.dumps({"held": [1, 2]}))
            (d / "decode.json").write_text(json.dumps({"samples": 1, "decode_ms_p50": 18.0, "decode_ms_p99": 22.0, "wire_bytes_p50": 54000}))
            with gzip.open(d / "rows19.log.gz", "rt") as f:
                lines = f.readlines()
            with gzip.open(d / "rows19.log.gz", "wt") as f:   # 표본 60 중 10만 남김(시간 초과)
                f.writelines([x for x in lines if '\\"k\\": \\"v\\"' not in x] + [x for x in lines if '\\"k\\": \\"v\\"' in x][:10])
        out, status = summarize19.rep_summary(make_rep(tmp + "/cut", tweak=slow_cut))
        eq((status, out["overload_tolerated"]), ("ok", ["decode-missing", "request-count-mismatch", "sample-missing", "write-record-mismatch"]))
        eq(out["resource"]["pass"], False)
        out = summarize19.resource_row({"cpus": 4.0, "cell_spec": plan19.CELL["none-identity"], "judge": {"identity_net_rate": 170}},
                                       {"steps": [{"rate": 200.0, "pass": False, "why": ["map-p99"]}]})
        eq((out["network_bound"], out["redis_failures"]), (True, None))
        out = summarize19.resource_row({"cpus": 4.0, "cell_spec": plan19.CELL["none-gzip"], "judge": {"identity_net_rate": 170}},
                                       {"steps": [{"rate": 200.0, "pass": True, "why": []}], "app_metrics": {}})
        eq((out["network_bound"], out["redis_failures"]), (False, 0), "gzip 셀은 표지 없음 · 카운터 미등록 = 실패 0")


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

    def cpus(d):   # 앱 CPU가 컨테이너에 걸리지 않음(NanoCpus 0 · JVM이 호스트 CPU를 봄)
        c = json.loads((d / "app-config.json").read_text())
        c["containers"][0]["cpu"] = 0
        c["system_cpu_count"] = 24
        (d / "app-config.json").write_text(json.dumps(c))

    with tempfile.TemporaryDirectory() as tmp:
        for i, (tw, want, kind) in enumerate([(viol, "defect:consistency", "defect"), (held, "invalid:write-record-mismatch", "harness"),
                                               (link, "invalid:pc-link-down", "env"), (nolink, "invalid:pc-link-missing", "harness"),
                                               (fewer, "invalid:sample-missing", "harness"), (conn, "invalid:k6-conn-error", "env"),
                                               (count, "invalid:request-count-mismatch", "harness"), (enc, "invalid:accept-encoding-mismatch", "harness"),
                                               (cpus, "invalid:cond-config-mismatch", "harness")]):
            _, status = summarize19.rep_summary(make_rep(f"{tmp}/{i}", tweak=tw))
            eq(status, want, tw.__name__)
            eq(summarize19.kind_of(status), kind, tw.__name__)


# ---- 자원 계단 캠페인(오르기 · 재측정 · 필요 자원 · Q/A 26 판정) ---------------------------------------------------------------------------
def put(root, cell, c, rep, statuses, passed=None, **res):
    """자리 폴더를 시도 순서대로 만든다 — statuses = [앞 시도 …, 마지막] · 마지막이 ok면 summary19.json resource.pass = passed + 지표."""
    d = Path(root) / cell / f"c{c}" / f"rep{rep}"
    for n, s in enumerate(statuses[:-1], 1):
        a = d.parent / f"rep{rep}.attempt{n}"
        a.mkdir(parents=True)
        (a / "status").write_text(s + "\n")
    d.mkdir(parents=True)
    (d / "status").write_text(statuses[-1] + "\n")
    if statuses[-1] == "ok":
        (d / "summary19.json").write_text(json.dumps({"status": "ok", "stage": "resource", "cell": cell, "rep": rep, "cpus": c,
                                                      "resource": {"cpus": c, "pass": passed, **res}}))


@test
def next_action_retry_rules():
    with tempfile.TemporaryDirectory() as tmp:
        nx = lambda: summarize19.next_action(tmp, 1, "none-gzip")  # noqa: E731
        eq(nx(), "run 1 1")
        put(tmp, "none-gzip", 1, 1, ["invalid:k6-conn-error"])
        eq(nx(), "run 1 2", "환경 무효 1번 — 같은 계단 재측정")
        shutil.rmtree(Path(tmp) / "none-gzip")
        put(tmp, "none-gzip", 1, 1, ["invalid:k6-conn-error", "invalid:k6-conn-error", "invalid:cond-config-mismatch", "invalid:cond-config-mismatch"])
        eq(nx(), "run 1 5", "환경 2번 · 하네스 2번은 따로 센다(하네스는 아직 1번 재측정)")
        shutil.rmtree(Path(tmp) / "none-gzip")
        put(tmp, "none-gzip", 1, 1, ["invalid:k6-conn-error", "invalid:k6-conn-error", "invalid:k6-conn-error"])
        eq(nx(), "run 10 1", "환경 재측정 2번을 다 씀 → stuck → 위는 최대 계단만")
        put(tmp, "none-gzip", 10, 1, ["ok"], passed=True)
        eq(nx(), "done stuck:1 skipped_stuck:2,4,8")
        shutil.rmtree(Path(tmp) / "none-gzip")
        put(tmp, "none-gzip", 1, 1, ["invalid:pc-mem-low", "ok"], passed=False)
        put(tmp, "none-gzip", 2, 1, ["ok"], passed=True)
        eq(nx(), "run 10 1")
        put(tmp, "none-gzip", 10, 1, [""])                                          # status 없는 시도 = 하네스 무효
        eq(nx(), "run 10 2")
        shutil.rmtree(Path(tmp) / "none-gzip" / "c10")
        put(tmp, "none-gzip", 10, 1, ["ok"], passed=False)
        eq(nx(), "done skipped:4,8", "2에서 통과 · 최대 계단은 어김(단조 아님 — 표에서 표지)")
        put(tmp, "none-gzip", 1, 2, ["defect:consistency"])
        eq(summarize19.next_action(tmp, 2, "none-gzip"), "done defect:1")
        nb = lambda: summarize19.next_action(tmp, 1, "ttl1-bytes-identity")  # noqa: E731
        eq(nb(), "run 10 1", "네트워크에 막힌 셀은 첫 계단부터가 아니라 최대 계단만")
        put(tmp, "ttl1-bytes-identity", 10, 1, ["invalid:k6-conn-error"])
        eq(nb(), "run 10 2", "최대 계단 무효 → 같은 계단 재측정")
        shutil.rmtree(Path(tmp) / "ttl1-bytes-identity")
        put(tmp, "ttl1-bytes-identity", 10, 1, ["ok"], passed=False)
        eq(nb(), "done net_bound:1,2,4,8", "어겨도 계단을 오르지 않음 — 재지 않은 계단은 net_bound로 남김")


@test
def needed_rule():
    eq(summarize19.needed_rule([4, 2, 10]), {"needed": 10, "needed_median": 4, "agree": False})
    eq(summarize19.needed_rule([4, 4, 4]), {"needed": 4, "needed_median": 4, "agree": True})
    eq(summarize19.needed_rule([4, None, 4]), {"needed": None, "needed_median": 4, "agree": False}, "한 회차라도 최대 계단에서 못 지키면 불가")
    eq(summarize19.needed_rule([None, None, 4]), {"needed": None, "needed_median": None, "agree": False})


L5 = [1, 2, 4, 8, 10]


@test
def resource_table_climbs():
    with tempfile.TemporaryDirectory() as tmp:
        f = lambda: {"view_p99": 100.0, "false_hold": 0.3, "app_cpu": 1.0}  # noqa: E731
        # none-gzip: 회차 1 = 4에서 통과 · 회차 2 = 2에서 통과 · 회차 3 = 10에서만 통과
        for c, p in ((1, False), (2, False), (4, True), (10, True)):
            put(tmp, "none-gzip", c, 1, ["ok"], passed=p, **f())
        for c, p in ((1, False), (2, True), (10, True)):
            put(tmp, "none-gzip", c, 2, ["ok"], passed=p, **f())
        for c in (1, 2, 4, 8):
            put(tmp, "none-gzip", c, 3, ["ok"], passed=False, view_p99=900.0, false_hold=0.3)
        put(tmp, "none-gzip", 10, 3, ["ok"], passed=True, view_p99=300.0, false_hold=0.5, app_cpu=9.0, rate=100.0)
        # ttl1-objects 회차 1: 1에서 통과 · 최대 계단 어김(단조 아님) / 회차 2: 아직 오르는 중
        put(tmp, "ttl1-objects", 1, 1, ["ok"], passed=True, **f())
        put(tmp, "ttl1-objects", 10, 1, ["ok"], passed=False, **f())
        put(tmp, "ttl1-objects", 1, 2, ["ok"], passed=False, **f())
        t = summarize19.resource_table(tmp)
        eq(sorted(t), ["none-gzip", "ttl1-objects"], "잰 것 없는 방식은 표에 없다(판정은 incomplete)")
        n = t["none-gzip"]
        eq((n["state"], n["needed_by_rep"], n["needed"], n["needed_median"], n["agree"], n["nonmonotonic_reps"]), ("ok", [4, 2, 10], 10, 4, False, []))
        eq((n["per_c"]["4"]["measured"], n["per_c"]["4"]["pass"], n["per_c"]["4"]["fail"], n["per_c"]["4"]["skipped_reps"]), (2, 1, 1, [2]))
        eq((n["per_c"]["8"]["measured"], n["per_c"]["8"]["skipped_reps"], n["per_c"]["8"]["note"]), (1, [1, 2], summarize19.SKIP_NOTE))
        eq("note" in n["per_c"]["1"], False)
        eq((n["at_max"]["measured"], n["at_max"]["pass"], n["at_max"]["view_p99"], n["at_max"]["view_p99_range"]), (3, 3, 100.0, [100.0, 300.0]))
        eq(n["rate"], 100.0)
        eq((n["c_t"], n["d_est_cores"], n["ct_status"], n["network_bound"]), (10, 4000.0, "ok", False))   # 10 × 40000 ÷ 100(잰 부하)
        assert "100/s ≠ 계획 T 500/s" in n["rate_note"], n["rate_note"]
        assert n["est_note"].startswith("추정"), n["est_note"]
        o = t["ttl1-objects"]
        eq((o["state"], o["nonmonotonic_reps"], o["needed_by_rep"]), ("incomplete", [1], [1, None, None]))
        eq((o["c_t"], o["d_est_cores"], o["ct_status_text"], o["rep_done"]), (None, None, "계단 미완", [True, False, False]))
        eq(n["rep_done"], [True, True, True])
        line = next(x for x in summarize19.table_text({"table": t, "ladder": L5, "decision": summarize19.decide_resource(t)}) if x.startswith("| ttl1-objects |"))
        assert line.startswith("| ttl1-objects | incomplete | 1,미완,미완 | 계단 미완 | - |"), line
        d = summarize19.decide_resource(t)
        eq((d["rule"], d["best"]), ("incomplete", None))
        eq(len(d["missing"]), 15)


@test
def cell_estimate_rules():
    ce = summarize19.cell_estimate
    eq((ce("ok", 4, 500.0, False)["c_t"], ce("ok", 4, 500.0, False)["d_est_cores"]), (4, 320.0))      # 4 × 40000 ÷ 500
    eq(ce("ok", 10, None, False)["d_est_cores"], 800.0, "잰 부하 없음 → 계획 T")
    eq((ce("ok", None, 500.0, False)["c_t"], ce("ok", None, 500.0, False)["d_est_cores"], ce("ok", None, 500.0, False)["ct_status_text"]),
       (None, None, "최대 계단 실패 — D 추정 불가"))
    eq((ce("incomplete", None, 50.0, False)["ct_status_text"], ce("stuck", 4, 500.0, False)["d_est_cores"]), ("계단 미완", None))
    x = ce("ok", 10, 500.0, True)
    eq((x["c_t"], x["d_est_cores"], x["ct_status_text"]), (None, None, "네트워크에 막힘"), "최대 계단을 통과해도 네트워크에 막힌 셀은 D 추정 없음")


def table_of(rate=500.0, **needed_fh):
    """방식 → (needed, 최대 계단 헛선점) — 주지 않은 방식은 (None, 0.30)(= 최대 계단 실패). 네트워크에 막힘은 plan19 규칙 그대로."""
    t = {}
    for c in plan19.CELLS:
        nd, fh = needed_fh.get(c["name"].replace("-", "_"), (None, 0.30))
        nb = plan19.net_bound(c["name"])
        t[c["name"]] = {"state": "ok", "needed": nd, "rate": rate, "network_bound": nb, "at_max": {"false_hold": fh},
                        **summarize19.cell_estimate("ok", nd, rate, nb)}
    return t


@test
def decide_resource_rules():
    dr = summarize19.decide_resource
    # 캐시 없음이 버텨도(8코어) 'D 추정 필요 코어'가 더 적은 방식을 고른다 — Q/A 26 ①(캐시 불필요)은 없앴다
    d = dr(table_of(none_gzip=(8, 0.30), ttl1_bytes_gzip=(1, 0.30)))
    eq((d["rule"], d["best"], d["d_est_cores"], d["c_t"]), ("least-d-cores", "ttl1-bytes-gzip", 80.0, 1))   # 1 × 40000 ÷ 500
    eq((d["multiple"]["ref"], d["multiple"]["value"]), ("none-gzip", 8.0), "자원 배수 = 640 ÷ 80")
    assert "추정" in d["multiple"]["text"], d["multiple"]["text"]
    # 캐시 없음만 D 추정이 됨 → 캐시 없음 · 배수 1
    d = dr(table_of(none_gzip=(10, 0.30)))
    eq((d["best"], d["d_est_cores"], d["multiple"]["value"]), ("none-gzip", 800.0, 1.0))
    eq(d["rejected"]["ttl1-objects"], "max-step-fail(최대 계단 실패 — D 추정 불가)")
    eq(d["rejected"]["none-identity"], "network-bound(네트워크에 막힘 — 최대 계단만 잼)")
    # 캐시 없음이 최대 계단에서도 못 버팀 → 배수 '캐시 없음 불가'
    d = dr(table_of(ttl1_bytes_gzip=(2, 0.30)))
    eq((d["best"], d["multiple"]["value"]), ("ttl1-bytes-gzip", None))
    assert d["multiple"]["text"].startswith("캐시 없음 불가"), d["multiple"]["text"]
    # 아무것도 D 추정이 안 됨 · 네트워크에 막힌 셀은 최대 계단을 통과해도 후보 아님
    eq((dr(table_of())["rule"], dr(table_of())["best"]), ("impossible", None))
    eq(dr(table_of(none_identity=(1, 0.30), ttl1_bytes_identity=(1, 0.30)))["rule"], "impossible")
    # 헛선점 상한 · 판정 불가 · 동률 → 더 단순
    t = table_of(none_gzip=(10, 0.30),
                 event_bytes_gzip=(2, 0.34),        # +4%p → 탈락(D 추정은 가장 작지만)
                 ttl1_bytes_gzip=(4, 0.31),         # 후보
                 ttl1_objects=(4, 0.30),            # 후보 · 같은 ttl이면 objects 아님
                 redis1_bytes_gzip=(4, 0.30),       # 후보 · redis는 ttl보다 덜 단순
                 ttl5_bytes_identity=(1, 0.30),     # 네트워크에 막힘 → 제외
                 event_objects=(8, None))           # 값 없음
    d = dr(t)
    eq({k: v for k, v in d["rejected"].items() if not v.startswith(("max-step-fail", "network-bound"))},
       {"event-bytes-gzip": "false-hold", "event-objects": "판정 불가(최대 계단 헛선점 값 없음)"})
    eq(d["rejected"]["ttl5-bytes-identity"], "network-bound(네트워크에 막힘 — 최대 계단만 잼)")
    eq((d["rule"], d["d_est_cores"], d["tied"], d["simplest"], d["best"]),
       ("least-d-cores", 320.0, ["redis1-bytes-gzip", "ttl1-bytes-gzip", "ttl1-objects"], ["ttl1-bytes-gzip"], "ttl1-bytes-gzip"))
    eq(d["multiple"]["value"], 2.5, "800 ÷ 320")
    # 같은 순위 둘 → 사람이 정함(배수는 둘 다 적음)
    d = dr(table_of(none_gzip=(8, 0.30), ttl1_bytes_gzip=(2, 0.30), ttl5_bytes_gzip=(2, 0.30)))
    eq((d["best"], d["simplest"], d["multiple"], sorted(d["multiples"])), (None, ["ttl1-bytes-gzip", "ttl5-bytes-gzip"], None, ["ttl1-bytes-gzip", "ttl5-bytes-gzip"]))
    eq(d["multiples"]["ttl5-bytes-gzip"]["value"], 4.0)
    eq(dr(table_of(event_objects=(2, 0.30), event_bytes_gzip=(2, 0.30)))["best"], "event-bytes-gzip", "bytes와 objects 동률 → objects 아님")
    eq(dr(table_of(ttl1_objects=(2, 0.30), event_bytes_gzip=(2, 0.30)))["best"], "ttl1-objects", "방식 순서가 형태보다 앞")
    eq(dr(table_of(redis1_objects=(2, 0.30), ttl5_bytes_gzip=(4, 0.30)))["best"], "redis1-objects", "D 추정 코어가 먼저")
    eq(dr(table_of(none_gzip=(2, 0.30), ttl1_bytes_gzip=(2, 0.30)))["best"], "none-gzip", "캐시 없음과 동률 → 캐시 없음(더 단순)")
    d = dr(table_of(none_gzip=(10, 0.30), ttl1_bytes_gzip=(2, 0.40)))
    eq((d["rule"], d["best"]), ("least-d-cores", "none-gzip"), "헛선점 탈락 → 다음으로 적은 쪽")
    t = table_of(none_gzip=(10, 0.20), ttl1_bytes_gzip=(2, 0.40))
    t["none-gzip"]["at_max"]["false_hold"] = 0.20
    t["none-gzip"]["needed"], t["none-gzip"]["c_t"], t["none-gzip"]["d_est_cores"] = None, None, None
    eq(dr(t)["rule"], "no-candidate", "D 추정이 되는 방식이 모두 헛선점 상한 밖")
    t = table_of()
    t["ttl1-objects"]["state"] = "stuck"
    eq(dr(t)["not_ok"], ["ttl1-objects"])
    # T가 한도 안이면(가정) identity 셀도 후보 — 헛선점 · 배수 기준은 같은 전송 형태 none-identity
    old = plan19.T_RATE
    try:
        plan19.T_RATE = 150
        d = dr(table_of(rate=150.0, none_identity=(6, 0.30), ttl1_bytes_identity=(1, 0.30), none_gzip=(8, 0.30)))
        eq((d["best"], d["multiple"]["ref"], d["multiple"]["value"]), ("ttl1-bytes-identity", "none-identity", 6.0))
    finally:
        plan19.T_RATE = old


@test
def campaign_resource_and_tfind_cli():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "resource"
        for c in plan19.CELLS:
            for r in (1, 2, 3):
                put(root, c["name"], 1, r, ["ok"], passed=c["name"] == "none-gzip", false_hold=0.3)
                put(root, c["name"], 10, r, ["ok"], passed=True, false_hold=0.3)
                for x in (2, 4, 8):
                    if c["name"] != "none-gzip":
                        put(root, c["name"], x, r, ["ok"], passed=False)
        (root / "plan.json").write_text(json.dumps({"stage": "resource"}))
        out = summarize19.campaign(root)
        t = out["table"]
        eq((out["decision"]["rule"], out["decision"]["best"], out["decision"]["d_est_cores"], out["decision"]["multiple"]["value"]),
           ("least-d-cores", "none-gzip", 80.0, 1.0))                                                    # 1 × 40000 ÷ 500(rate 없음 → 계획 T)
        eq(t["none-gzip"]["per_c"]["4"]["skipped_reps"], [1, 2, 3])
        eq((t["ttl1-objects"]["needed"], t["ttl1-objects"]["c_t"], t["ttl1-objects"]["d_est_cores"]), (10, 10, 800.0))
        ni = t["none-identity"]
        eq((ni["state"], ni["needed"], ni["c_t"], ni["d_est_cores"], ni["network_bound"], ni["per_c"]["1"]["measured"], ni["per_c"]["1"]["note"]),
           ("ok", 10, None, None, True, 0, summarize19.NET_NOTE), "c1 결과 폴더가 있어도 네트워크에 막힌 셀은 최대 계단만 본다")
        assert ni["verdict"].startswith("네트워크에 막힘"), ni["verdict"]
        eq(summarize19.next_action(root, 1, "none-identity"), "done net_bound:1,2,4,8")
        eq(json.loads((root / "campaign19.json").read_text())["decision"]["best"], "none-gzip")
        txt = "\n".join(summarize19.table_text(out))
        for want in ("| none-identity | ok | 10,10,10 | 네트워크에 막힘 | - |", "| none-gzip | ok | 1,1,1 | 1 | 80(추정) |", "자원 배수 none-gzip: 1.00배", "D 40000/s"):
            assert want in txt, (want, txt)
        r = subprocess.run([sys.executable, str(HERE / "summarize19.py"), "--campaign", str(root)], capture_output=True, text=True)
        eq(r.returncode, 0, r.stderr)
        assert "rule = least-d-cores · best = none-gzip" in r.stdout, r.stdout
        d = make_rep(tmp + "/t", stage="tfind", cell="none-gzip")
        r = subprocess.run([sys.executable, str(HERE / "summarize19.py"), "--tfind", str(d)], capture_output=True, text=True)
        eq((r.returncode, r.stdout.strip()), (0, "20"), "T 후보 = 기준을 지킨 가장 높은 계단")


def main():
    ok = 0
    for fn in TESTS:
        try:
            fn()
            ok += 1
            print(f"통과 {fn.__name__}")
        except (Exception, SystemExit):   # noqa: BLE001 — plan19의 SystemExit도 시험 실패로 센다
            print(f"실패 {fn.__name__}\n{traceback.format_exc()}")
    print(f"selftest19: 통과 {ok} / {len(TESTS)}")
    return 0 if ok == len(TESTS) else 1


if __name__ == "__main__":
    sys.exit(main())
