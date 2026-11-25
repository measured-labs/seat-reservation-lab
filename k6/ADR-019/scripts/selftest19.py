#!/usr/bin/env python3
"""ADR-019 하네스 자체 시험(하네스 설계 §7 · 서버 없이 돈다). 작은 고정 입력의 기대값은 손으로 계산해 시험 안에 적었다.

    python3 k6/ADR-019/scripts/selftest19.py   → 시험마다 한 줄 · 끝 줄 "selftest19: 통과 n / n" · 실패가 있으면 exit 1

덮는 것: plan19(셀 17 · 기대 설정 · 응답 압축 행동 대조 · 설정 대조 · 앱 CPU 실효 대조 · 순서 · 렌더 · 계단 오르기 · 네트워크에 막힌 셀 · 시간 예산) ·
계단 판정(T 찾기 — 도착률 계단 → T 후보 · resource 회차 판정) · 연결 실패의 환경 판정 · 헛선점 비율 · 화면 나이(표본 + 쓰기 기록 → 좌석 단위 늦음) ·
전파 지연(합쳐짐 · 놓침) · 해제 · 파싱 집계 · 무효 분류(summarize19 · campaign19.sh 같은 규칙) · 회차 요약 통합(정상 · 기준 어김 = 결과 · 결함 · 무효) ·
자원 계단 캠페인(다음 계단 · 재측정 · stuck · 건너뜀 · 네트워크에 막힘 · 3회 필요 자원 규칙 · 최대 계단 표 · c(T) · D 추정 필요 코어 ·
Q/A 31 판정 — 최소 D 추정 코어 · 헛선점 상한 · 동률 규칙 · 최대 계단 실패 제외 · 자원 배수(캐시 없음 불가 포함) · 불가 · 판정 보류) ·
하네스 리뷰 루프 1(K1~K15 · Q/A 32 — 고르는 사용자 오류 · 최대 계단 실패 · 자원 · JVM 대조 · 표본 덮개 · 요약 결손 · quiet · 홀드 TTL · k6 고정 · SSE 유지 · 놓침 ·
화면 나이 앞섬 · 연결 실패 원인 · 실패 회차 제외 · 송신 지연 · 보낸 시각 판정 · campaign19.sh --simulate 끝까지 · identity 150/s) ·
하네스 리뷰 루프 2(L1~L11 — 홀드 TTL 두 구간 · SSE 열기 단계 서버 쪽 = 결과 · 설명 안 되는 화면 값 · 파싱 가능한 표본 · k6 PID · 표본 모양 · 무한대 중앙값 ·
헛선점 분모 · identity 회선 사용률 · SSE 메모리 창 · 후보 아닌 셀 stuck = 잠정 판정) ·
하네스 리뷰 루프 3(M1~M8 · Q/A 36~38 · F1 — 계획 대조 · 헛선점 결측 = 판정 불가 · 정합성 필수 키 · 겹친 쓰기 = 모호 · SSE 파싱 예외 · PC 메모리 창 ·
좌석 맵 필드 다섯 · 클라이언트 시간 합 = 상한 근사 · 최대 계단 일부 어김 표지 · 호스트 감시 · 헛선점 +4%p · T 400 표기) ·
하네스 리뷰 루프 4(P1~P7 · Q/A 41 — 재개 때 기존 결함 = exit 9 · 선점 기록 누락 · 모호 좌석의 화면 나이 제외 · 지표 조회 실패 = 결측 · 일부 회차 통과 = 사람 확인 ·
SSE 열기 창 표본 덮개 · 못 읽은 측정 밖 컨테이너 · 예열 = 잰 부하 · JIT · warm_ratio 관측) ·
하네스 리뷰 루프 5(codex 1~3 · Opus 1 · 2 · OQ2 · OQ4 · Q/A 42 — 예열 실제 부하 · 측정 밖 CPU 전부 못 읽음 · SSE 창 시각 · 최대 계단만 모두 어김 표지 ·
겹친 쓰기 구간 제외 · 과부하 회차 지표 결측 · T 300 · GC · 스로틀 관측) ·
하네스 리뷰 루프 6(codex 1 · 2 · Opus 1 — 예열 고르는 사용자 대조 · 산출물 손상 = artifact-corrupt · 측정 밖 CPU 결측 표본)."""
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


SH_OPTS = "set -uo pipefail\n"   # run19.sh · campaign19.sh 21행과 같은 셸 옵션 — 떼어 낸 함수도 실제 실행과 같은 옵션으로 돌린다


def sh_run(script, **kw):
    """셸 함수 조각을 실제 실행과 같은 옵션(SH_OPTS)으로 bash -c에서 돌린다."""
    return subprocess.run(["bash", "-c", SH_OPTS + script], capture_output=True, text=True, **kw)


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


def fake_cfg(cell, enc=None, cpus=None, local=False, **over):
    e = plan19.expected_config(cell, cpus)
    beans = {}
    for prefix, kv in e.items():
        if prefix in ("app_cpus", "containers", "jvm"):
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
        # 컨테이너 자원 · JVM 옵션은 plan19 RES와 ADR-009 compose.yml의 JAVA_TOOL_OPTIONS 조립 그대로(손으로 적음 — plan19 함수에 기대지 않는다)
        res = plan19.RES_LOCAL if local else plan19.RES
        gib = lambda s: int(s[:-1]) * 2 ** 30  # noqa: E731
        out["containers"] = [{"name": "/seatlab-app-1", "cpu": int(cpus * 1e9), "mem": gib(res["APP_MEM"])},
                             {"name": "/seatlab-db-1", "cpu": int(res["DB_CPUS"]) * 1_000_000_000, "mem": gib(res["DB_MEM"])},
                             {"name": "/seatlab-redis-1", "cpu": int(res["REDIS_CPUS"]) * 1_000_000_000, "mem": gib(res["REDIS_MEM"])}]
        out["system_cpu_count"] = int(cpus)
        out["java_tool_options"] = [JTO]
    return out


JTO = ("JAVA_TOOL_OPTIONS=-XX:+UseZGC -XX:+ZGenerational -XX:MaxRAMPercentage=75 -Xlog:async "
       "-Xlog:gc*,safepoint:file=/dev/shm/gc.log:time,uptime,level,tags:filecount=0")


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
    # 네트워크에 막힌 identity 셀은 회선 아래 IDENTITY_MEASURE_RATE로(Q/A 32)
    eq((p["steps"], p["k6"]["env"]["ACCEPT_GZIP"], p["sample_every"], p["w_rate"]), ([float(plan19.IDENTITY_MEASURE_RATE)], "0", plan19.STALE_SAMPLE_EVERY, plan19.W_RATE))
    eq(p["planned"], {"view": [plan19.IDENTITY_MEASURE_RATE * plan19.RES_S], "pick": plan19.W_RATE * plan19.RES_S})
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
    # T 300 > 170 → identity 6방식(none-identity + bytes-identity 5) × 3회 = 18자리는 최대 계단 1회 · 나머지 33자리는 2(첫 계단 통과 + 최대) ~ 5(계단 전부)
    eq((plan19.T_RATE, plan19.D_RATE), (300, 40_000), "Q/A 30 · 42")
    eq((r["slots"], r["net_bound_slots"], r["runs_min"], r["runs_max"]), (51, 18, 18 + 33 * 2, 18 + 33 * 5))   # 84 · 183
    eq(r["net_bound_cells"], ["none-identity", "ttl1-bytes-identity", "ttl5-bytes-identity", "redis1-bytes-identity", "redis5-bytes-identity", "event-bytes-identity"])
    one = plan19.render("resource", "none-gzip", 1, cpus=1)["est_s"]
    near(r["est_hours_max"], round(183 * one / 3600, 2))
    near(r["est_hours_min"], round(84 * one / 3600, 2))
    eq(b["stages"]["sse"]["runs"], 3)
    eq(plan19.CPU_MAX_ALLOWED, 10, ".164 16스레드 − DB 4 − Redis 1 − 여유 1")
    for name, val, want in (("CPU_STEPS", [1, 2, 4, 8, 12], "최대 계단 12 > 허용 10"), ("CPU_STEPS", [2, 1, 10], "오름차순"),
                            ("RES_S", 270, "자원 계단 부하"), ("TFIND_STEPS", [10, 20, 30, 40, 50, 60, 70, 80, 90], "T 찾기 부하"), ("T_RATE", 0, "양수"),
                            ("D_RATE", 200, "필요 부하 D")):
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
    assert "210MB/s" in plan19.net_bound_reason() and "1Gbps" in plan19.net_bound_reason(), plan19.net_bound_reason()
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
    eq(stale19.false_hold(rows), {"attempts": 4, "responded": 4, "failed": 0, "ok": 1, "not_available": 2, "other": 1, "ratio": 0.5})
    eq(stale19.false_hold(rows, 0)["ratio"], 0.5)
    eq(stale19.false_hold(rows, 1), {"attempts": 2, "responded": 2, "failed": 0, "ok": 0, "not_available": 1, "other": 1, "ratio": 0.5})
    eq(stale19.false_hold([])["ratio"], None)


@test
def stale_ages():
    # 좌석 1: 1000 팔림(보냄 990) · 3000 빔(보냄 2990) / 좌석 2: 2000 팔림(보냄 1990) / 좌석 3: 5000 팔림(보냄 4900) (실패한 쓰기 · 다른 행은 무시)
    rows = [{"k": "h", "seat": 1, "s": 201, "t0": 990, "t1": 1000}, {"k": "r", "seat": 1, "s": 204, "t0": 2990, "t1": 3000},
            {"k": "h", "seat": 2, "s": 201, "t0": 1990, "t1": 2000}, {"k": "h", "seat": 3, "s": 201, "t0": 4900, "t1": 5000},
            {"k": "h", "seat": 4, "s": 409, "t0": 1490, "t1": 1500}, {"k": "r", "seat": 2, "s": 404, "t0": 2490, "t1": 2500}]
    ev = stale19.write_events(rows)
    eq(ev, {1: [(1000, False, 990), (3000, True, 2990)], 2: [(2000, False, 1990)], 3: [(5000, False, 4900)]})
    samples = [{"t1": 2500, "sold": []},          # 좌석 1 늦음 1500(다음 해제는 2990에 보냄 — 표본 뒤라 앞섬 아님) · 좌석 2 늦음 500(touched 2)
               {"t1": 3500, "sold": [1, 2]},      # 좌석 1 늦음 500(빔을 팔림으로) · 좌석 2 맞음(touched 2)
               {"t1": 4950, "sold": [2, 3]},      # 좌석 3: 아직 응답 전 · 선점을 4900에 보냄(표본 받기 전) → 앞섬 · touched 2(좌석 1 · 2)
               {"t1": 6000, "sold": [2, 3, 9]},   # 좌석 9 = 설명 안 됨 · touched 3
               {"t1": 7000, "sold": None}]        # 파싱 실패 표본 — 빼고 센다
    out = stale19.stale(samples, ev)
    eq((out["samples"], out["touched_pairs"], out["late_pairs"], out["ahead_pairs"], out["unexplained"]), (4, 9, 3, 1, 1))
    near(out["late_frac"], 3 / 9)
    eq((out["late_ms_p50"], out["late_ms_p99"]), (500, 1500))          # [500, 500, 1500] 가장 가까운 순위
    eq((out["resp_late_ms_p50"], out["resp_late_ms_p99"]), (0, 1500))  # [1500, 500, 0, 0] → 정렬 [0, 0, 500, 1500]
    # K9: 앞섬은 '다음 쓰기를 표본 받기 전에 보냄(t0 < 표본 t1)'일 때만 — 2995에 받은 표본은 2990에 보낸 해제가 이미 보였을 수 있다(그 쓰기의 응답 시간 안)
    out = stale19.stale([{"t1": 2995, "sold": [2]}], ev)
    eq((out["late_pairs"], out["ahead_pairs"]), (0, 1), "응답 시간 안에 받은 표본 = 앞섬")
    out = stale19.stale(samples[:1], ev)                                 # 2500 표본 뒤(2990)에 보낸 해제는 앞섬 근거가 아니다 → 늦음 2쌍
    eq((out["late_pairs"], out["ahead_pairs"], out["late_ms_p50"]), (2, 0, 500))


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
    body = json.dumps([_seat5(i) for i in range(1, 11)]).encode()
    un, pa, jb, n, bad = decode19.measure(gzip.compress(body), True, 3, 10)
    eq((len(un), len(pa), jb, n, bad), (3, 3, len(body), 10, None))
    un, pa, jb, n, bad = decode19.measure(body, False, 2, 11)
    eq((un, jb, bad), ([0.0, 0.0], len(body), "좌석 수 10 ≠ 시드 11"))


# ---- 무효 분류 --------------------------------------------------------------------------------------------------------------------
CASES = [("ok", "valid"), ("", "harness"), ("invalid:artifact-corrupt:rows19.log.gz", "harness"), ("invalid:k6-conn-error,cond-config-mismatch", "env"), ("invalid:cond-config-mismatch", "harness"),
         ("invalid:pc-link-down", "env"), ("invalid:pc-mem-low", "env"), ("invalid:pc-link-missing", "harness"), ("defect:consistency", "defect"),
         ("invalid:summarize-failed", "harness"), ("invalid:k6-send-lag", "env"), ("invalid:k6-cpu-saturated,stats-sparse", "env"),
         ("invalid:sse-conn-error", "env"), ("invalid:sse-client-error", "harness"), ("invalid:stats-sparse,pc-sample-sparse", "harness"),
         ("invalid:host-busy,host-sample-sparse", "env"), ("invalid:host-unreadable", "env"), ("invalid:warmup-short", "harness"),
         ("invalid:sse-window-missing", "harness"), ("invalid:plan-mismatch", "harness"), ("invalid:consistency-unreadable", "harness"),
         ("invalid:pc-busy", "env"), ("invalid:pc-stat-missing", "harness"), ("invalid:pc-stat-missing,pc-busy", "env")]


@test
def kind_of_py_and_sh():
    for s, k in CASES:
        eq(summarize19.kind_of(s), k, s)
    src = (HERE / "campaign19.sh").read_text()
    start = src.index("kind_of() {")
    fn = src[start:src.index("\n}\n", start) + 3]
    script = fn + "\n" + "\n".join(f"kind_of '{s}'" for s, _ in CASES)
    out = sh_run(script, check=True).stdout.split()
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
T0 = 1_000_000   # 회차 고정 입력의 기준 시각(서버 ms = PC ms — 시계 차 0)


def _iso(ms):
    import datetime
    return datetime.datetime.fromtimestamp(ms / 1000, tz=datetime.timezone.utc).isoformat()


def make_rep(root, stage="resource", cell="ttl1-objects", tweak=None, cpus=None):
    """손으로 짠 회차 폴더 — resource: 앱 CPU 1 · 부하 30/s × 20초 · 앞 5초 제외 · 표본 1/10 / tfind: 10 · 20/s × 20초 / sse: 연결 3 · 쓰기 20초.
    쓰기: 선점 3(201 2 · 409 1) · 해제 1 · Redis 실패 2 → 7(op get 5). 시각 = T0 기준(부하 창 T0 − 300 ~ 부하 끝 + 500) ·
    docker stats 1초 · PC 표본 5초(T0 − 100초 ~ T0 + 100초) · 표본 · 고르는 맵 행은 예정 송신(ss + it ÷ 도착률)보다 2 · 1ms 뒤에 보냄."""
    cpus = (cpus or 1) if stage == "resource" else None
    over = ({"rate": 30, "resS": 20, "resWarmS": 5, "sampleEvery": 10, "decodeSamples": 2} if stage == "resource"
            else {"steps": [10, 20], "stepS": 20, "stepWarmS": 5} if stage == "tfind" else {"sseConns": 3, "sseWriteS": 20})
    plan = plan19.render(stage, cell, 1, cpus=cpus, over=over)
    d = Path(root) / stage / plan["slot"] / "rep1"
    d.mkdir(parents=True)
    plan["planned"]["pick"] = 3
    (d / "plan.json").write_text(json.dumps(plan))
    t0 = T0
    m = {}
    for i, r in enumerate(plan["steps"]):
        n = int(r * plan["step_s"])
        m.update({f"iterations{{scenario:view{i}}}": {"values": {"count": n}}, f"dropped_iterations{{scenario:view{i}}}": {"values": {"count": 0}},
                  f"view_n_{i}": {"values": {"count": n}}, f"view_ok_{i}": {"values": {"count": n}}, f"view_gzip_{i}": {"values": {"count": n}},
                  f"view_judged_{i}": {"values": {"count": n - 50}}, f"view_ms_{i}": {"values": {"p(50)": 10.0 + i, "p(99)": 40.0 + i * 100}},
                  f"view_ttfb_{i}": {"values": {"p(99)": 30.0}}})
    m["dropped_iterations{scenario:pick}"] = {"values": {"count": 0}}
    (d / "k6-summary.json").write_text(json.dumps({"metrics": m}))
    w = plan["w_rate"]
    rows = [{"k": "m", "st": 0, "it": j, "ss": t0, "t0": t0 + round(j * 1000 / w) + 1, "t1": t0 + round(j * 1000 / w) + 21, "s": 200,
             "cand": 20} for j in range(3)]   # 선점 후보가 있었던 반복(map19 m 행 cand) — 반복마다 h 행 하나(루프 4 P2)
    rows += [{"k": "h", "st": 0, "el": 6000, "it": 0, "seat": 1, "s": 201, "t0": t0 + 1000, "t1": t0 + 1010, "ms": 10.0},
             {"k": "h", "st": 0, "el": 7000, "it": 1, "seat": 2, "s": 201, "t0": t0 + 2000, "t1": t0 + 2010, "ms": 12.0},
             {"k": "h", "st": 0, "el": 8000, "it": 2, "seat": 2, "s": 409, "c": "SEAT_NOT_AVAILABLE", "t0": t0 + 2500, "t1": t0 + 2505, "ms": 5.0},
             {"k": "r", "st": 0, "it": 0, "seat": 1, "s": 204, "t0": t0 + 3000, "t1": t0 + 3008, "ms": 8.0}]
    if stage == "tfind":   # 계단 1의 판정 구간에도 선점 하나(판정 구간 선점 표본 0 = 어김)
        rows.append({"k": "h", "st": 1, "el": 26000, "seat": 3, "s": 409, "c": "SEAT_NOT_AVAILABLE", "t0": t0 + 26000, "t1": t0 + 26007, "ms": 7.0})
    if stage == "resource":
        rate, every = plan["steps"][0], plan["sample_every"]
        n_samples = int(rate * plan["step_s"] / every)
        for j in range(n_samples):
            it = j * every
            ts = t0 + round(it * 1000 / rate) + 2
            t = ts + 5
            sold = [x for x, tt in ((1, (t0 + 1010, t0 + 3008)), (2, (t0 + 2010, 10 ** 12))) if tt[0] <= t < tt[1]]
            rows.append({"k": "v", "st": 0, "it": it, "ss": t0, "t0": ts, "t1": t, "s": 200, "n": plan["seed"]["seats"], "sold": sold})
    with gzip.open(d / "rows19.log.gz", "wt") as f:
        for r in rows:
            f.write(json.dumps({"level": "info", "msg": json.dumps(r), "source": "console"}) + "\n")
    (d / "app-config.json").write_text(json.dumps(fake_cfg(cell, cpus=plan["cpus"])))
    (d / "consistency.json").write_text(json.dumps({"seats": 10000, **{k: 0 for k in plan19.CONSISTENCY_KEYS}, "max_per_user": 1}))   # 필수 위반 키 전부(루프 3 codex 3)
    (d / "db-dump.json").write_text(json.dumps({"held": [2], "now_ms": t0 + 60_000}))
    (d / "pc-link.json").write_text(json.dumps({"readable": True, "down": 0}))
    load_ms = plan["load_s"] * 1000
    (d / "k6-window.json").write_text(json.dumps({"t0_ms": t0 - 300, "t1_ms": t0 + load_ms + 500, "exit": 0, "clock_offset_ms_given": 0, "pc_cpus": 24}))
    (d / "timeline-stats.jsonl").write_text("\n".join(json.dumps({"t_ms": t, "Name": f"seatlab-{n}-1", "CPUPerc": f"{c}%", "MemUsage": "100MiB / 2GiB"})
                                                     for t in range(t0 - 100_000, t0 + 100_000, 1000) for n, c in (("app", 200), ("db", 50), ("redis", 1))) + "\n")
    (d / "timeline-client.jsonl").write_text(_pc_lines(t0 - 100_000, t0 + 100_000, sse=0.0 if stage == "sse" else None))   # PC 표본 5초(k6 3코어 · 측정 밖 0.5코어 — Q/A 44 · sse 단계는 sse19 누적 CPU도)
    (d / "timeline-host.jsonl").write_text(_host_lines(t0 - 100_000, t0 + 100_000))   # 호스트 감시 2초(측정 밖 컨테이너 0.2코어 — Q/A 37)
    (d / "snap-before.json").write_text(json.dumps({"seat.seatmap.redis.failures": {"COUNT": 2.0}}))
    (d / "snap-after.json").write_text(json.dumps({"seat.seatmap.redis.failures": {"COUNT": 7.0}, "seat.seatmap.redis.failures{op:get}": {"COUNT": 5.0}}))
    if stage == "resource":
        (d / "decode.json").write_text(json.dumps({"samples": 2, "decode_ms_p50": 18.0, "decode_ms_p99": 22.0, "wire_bytes_p50": 54000, "shape_errors": []}))
    (d / "warmup").mkdir()   # 예열 k6 요약(루프 5 codex 1 · 루프 6 codex 1 pick) — 계획(조회 = 잰 부하 × 30초 · pick = 5/s × 30초) 그대로 보냄 · 누락 0
    (d / "warmup" / "k6-summary.json").write_text(json.dumps({"metrics": _warm_metrics(round(plan["warmup"]["rate"] * plan["warmup"]["s"]), 0)}))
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
        eq(out["false_hold"], {"attempts": 3, "responded": 3, "failed": 0, "ok": 2, "not_available": 1, "other": 0, "ratio": 1 / 3})
        eq((out["steps"][0]["hold_n"], out["steps"][0]["hold_p99"]), (3, 12.0))   # el 6000 · 7000 · 8000 ≥ 5초
        eq(out["stale"]["late_pairs"], 0, "표본이 쓰기 기록과 같다")
        eq((out["stale_samples"]["good"], out["stale_samples"]["expected"]), (60, 60.0))
        eq((out["client_ms"]["p50_sum"], out["client_ms"]["p99_sum"]), (28.0, 62.0))   # 10 + 18 · 40 + 22(각 분위수의 합 — 상한 근사)
        eq(out["write_record"]["ok"], True)
        r = out["resource"]
        eq((r["cpus"], r["rate"], r["pass"], r["why"]), (1.0, 30.0, True, []))
        eq((r["view_p50"], r["view_p99"], r["hold_p99"], r["client_p50_sum"], r["client_p99_sum"], r["wire_bytes"]), (10.0, 40.0, 12.0, 28.0, 62.0, 54000))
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
        near(out["resource"]["err_rate"], 40 / (600 + 7))                         # 분모 = 조회 계획 + 고르는 사용자 요청 7(K1)
        eq(out["overload_tolerated"], [])

        def slow_cut(d):   # 과부하 + gracefulStop이 끊은 반복(보낸 + 보내지 못한 ≠ 계획 · 쓰기 기록 어긋남 · 표본 curl 시간 초과) — 결과이지 무효가 아니다
            slow(d)
            s = json.loads((d / "k6-summary.json").read_text())
            s["metrics"]["iterations{scenario:view0}"]["values"]["count"] = 580
            s["metrics"]["view_n_0"]["values"]["count"] = 580
            (d / "k6-summary.json").write_text(json.dumps(s))
            (d / "db-dump.json").write_text(json.dumps({"held": [1, 2], "now_ms": T0 + 60_000}))
            (d / "decode.json").write_text(json.dumps({"samples": 1, "decode_ms_p50": 18.0, "decode_ms_p99": 22.0, "wire_bytes_p50": 54000, "shape_errors": []}))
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
        (d / "db-dump.json").write_text(json.dumps({"held": [1, 2], "now_ms": T0 + 60_000}))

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
def put(root, cell, c, rep, statuses, passed=None, smoke=False, plan_over=None, **res):
    """자리 폴더를 시도 순서대로 만든다 — statuses = [앞 시도 …, 마지막] · 마지막이 ok면 summary19.json resource.pass = passed + 지표.
    마지막 시도 폴더에 plan.json(plan19.render — res의 rate · plan_over를 덮어 렌더 · smoke면 smoke 참) · meta.json(run19.sh finish19와 같은 칸)도 쓴다
    (하네스 리뷰 루프 3 M1 — 계단 상태는 회차 계획을 고정 계획과 대조한다)."""
    d = Path(root) / cell / f"c{c}" / f"rep{rep}"
    for n, s in enumerate(statuses[:-1], 1):
        a = d.parent / f"rep{rep}.attempt{n}"
        a.mkdir(parents=True)
        (a / "status").write_text(s + "\n")
    d.mkdir(parents=True)
    (d / "status").write_text(statuses[-1] + "\n")
    over = dict(plan_over or {})
    if res.get("rate") is not None:
        over["rate"] = res["rate"]
    plan = plan19.render("resource", cell, rep, cpus=c, over=over or None)
    if smoke:
        plan["smoke"] = True
    if plan_over:
        plan["over"] = plan_over
    (d / "plan.json").write_text(json.dumps(plan))
    (d / "meta.json").write_text(json.dumps({"stage": "resource", "cell": cell, "rep": rep, "app_cpus": c, "slot": plan["slot"], "smoke": smoke, "local": False}))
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
        put(tmp, "none-gzip", 10, 3, ["ok"], passed=True, view_p99=300.0, false_hold=0.5, app_cpu=9.0)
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
        eq((n["rate"], "rate_note" in n), (None, False))   # 다른 부하의 회차는 계획 대조로 빠진다(루프 3 codex 1 — m1)
        eq((n["c_t"], n["ct_status"], n["network_bound"]), (10, "ok", False))
        near(n["d_est_cores"], 10 * 40000 / 300)   # 10 × 40000 ÷ 300(계획 T)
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
    near(ce("ok", 10, None, False)["d_est_cores"], 10 * 40000 / 300, msg="잰 부하 없음 → 계획 T(10 × 40000 ÷ 300)")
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
                 event_bytes_gzip=(2, 0.35),        # +5%p → 탈락(D 추정은 가장 작지만 — Q/A 38 상한 +4%p)
                 ttl1_bytes_gzip=(4, 0.31),         # 후보
                 ttl1_objects=(4, 0.30),            # 후보 · 같은 ttl이면 objects 아님
                 redis1_bytes_gzip=(4, 0.30),       # 후보 · redis는 ttl보다 덜 단순
                 ttl5_bytes_identity=(1, 0.30),     # 네트워크에 막힘 → 제외
                 event_objects=(8, None))           # 값 없음
    d = dr(t)
    eq({k: v[:5] for k, v in d["rejected"].items() if not v.startswith(("max-step-fail", "network-bound"))},
       {"event-bytes-gzip": "false", "event-objects": "판정 불가"})                  # 판정 불가 방식이 D 추정 코어가 더 많으면 결론에 영향 없음(m2)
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
        eq((out["decision"]["rule"], out["decision"]["best"], out["decision"]["multiple"]["value"]), ("least-d-cores", "none-gzip", 1.0))
        near(out["decision"]["d_est_cores"], 40000 / 300)                                                 # 1 × 40000 ÷ 300(rate 없음 → 계획 T)
        eq(t["none-gzip"]["per_c"]["4"]["skipped_reps"], [1, 2, 3])
        eq((t["ttl1-objects"]["needed"], t["ttl1-objects"]["c_t"]), (10, 10))
        near(t["ttl1-objects"]["d_est_cores"], 10 * 40000 / 300)   # 10 × 40000 ÷ 300(rate 없음 → 계획 T)
        ni = t["none-identity"]
        eq((ni["state"], ni["needed"], ni["c_t"], ni["d_est_cores"], ni["network_bound"], ni["per_c"]["1"]["measured"], ni["per_c"]["1"]["note"]),
           ("ok", 10, None, None, True, 0, summarize19.NET_NOTE), "c1 결과 폴더가 있어도 네트워크에 막힌 셀은 최대 계단만 본다")
        assert ni["verdict"].startswith("네트워크에 막힘"), ni["verdict"]
        eq(summarize19.next_action(root, 1, "none-identity"), "done net_bound:1,2,4,8")
        eq(json.loads((root / "campaign19.json").read_text())["decision"]["best"], "none-gzip")
        txt = "\n".join(summarize19.table_text(out))
        for want in ("| none-identity | ok | 10,10,10 | 네트워크에 막힘 | - |", "| none-gzip | ok | 1,1,1 | 1 | 133.3(추정) |", "자원 배수 none-gzip: 1.00배", "D 40000/s"):
            assert want in txt, (want, txt)
        r = subprocess.run([sys.executable, str(HERE / "summarize19.py"), "--campaign", str(root)], capture_output=True, text=True)
        eq(r.returncode, 0, r.stderr)
        assert "rule = least-d-cores · best = none-gzip" in r.stdout, r.stdout
        d = make_rep(tmp + "/t", stage="tfind", cell="none-gzip")
        r = subprocess.run([sys.executable, str(HERE / "summarize19.py"), "--tfind", str(d)], capture_output=True, text=True)
        eq((r.returncode, r.stdout.strip()), (0, "20"), "T 후보 = 기준을 지킨 가장 높은 계단")


# ---- 하네스 리뷰 루프 1(K1~K15 · Q/A 32 — 판정표 2026-11-24) ---------------------------------------------------------------------------
def rows_add(d, extra):
    p = d / "rows19.log.gz"
    with gzip.open(p, "rt") as f:
        lines = f.read().splitlines()
    lines += [json.dumps({"level": "info", "msg": json.dumps(r), "source": "console"}) for r in extra]
    with gzip.open(p, "wt") as f:
        f.write("\n".join(lines) + "\n")


def rows_edit(d, fn):
    p = d / "rows19.log.gz"
    with gzip.open(p, "rt") as f:
        rows = [json.loads(json.loads(x)["msg"]) for x in f if x.strip()]
    with gzip.open(p, "wt") as f:
        for r in fn(rows):
            f.write(json.dumps({"level": "info", "msg": json.dumps(r), "source": "console"}) + "\n")


def k6sum_edit(d, fn):
    s = json.loads((d / "k6-summary.json").read_text())
    fn(s["metrics"])
    (d / "k6-summary.json").write_text(json.dumps(s))


@test
def k1_pick_failures_are_errors():
    # 고르는 사용자의 맵 503 30 · 선점 상태 0 30(판정 구간 — 보낸 시각 9초 ≥ 앞 5초) → 오류율 · 선점 p99(실패 = 무한대) 둘 다 어김
    def tw(d):
        rows_add(d, [{"k": "m", "st": 0, "it": 10 + j, "s": 503} for j in range(30)]
                 + [{"k": "h", "st": 0, "el": 9000, "seat": 5, "s": 0, "t0": T0 + 9000, "t1": T0 + 69000, "ms": 60000.0} for _ in range(30)])
    with tempfile.TemporaryDirectory() as tmp:
        out, _ = summarize19.rep_summary(make_rep(tmp, tweak=tw))
        s0 = out["steps"][0]
        eq((s0["pick_s5"], s0["pick_conn"], s0["pick_dropped"]), (30, 30, 0))
        eq((s0["hold_n"], s0["hold_p99"], s0["hold_p99_inf"]), (33, None, True), "실패한 선점 = 무한대 → p99 무한대(값은 None · 표지)")
        near(s0["err_rate"], 60 / (600 + 33 + 33 + 1), msg="분모 = 조회 계획 600 + 고르는 사용자 요청(맵 33 · 선점 33 · 해제 1)")
        eq((out["resource"]["pass"], sorted(out["resource"]["why"])), (False, ["errors", "hold-p99"]))
    # 보내지 못한 고르는 사용자 반복 7 → 7 ÷ (600 + 7 + 7) > 1%
    with tempfile.TemporaryDirectory() as tmp:
        out, _ = summarize19.rep_summary(make_rep(tmp, tweak=lambda d: k6sum_edit(d, lambda m: m.update({"dropped_iterations{scenario:pick}": {"values": {"count": 7}}}))))
        near(out["steps"][0]["err_rate"], 7 / 614)
        eq(out["resource"]["why"], ["errors"])
    # 판정 구간 선점 표본 0 = 어김 · 같은 1% 상한
    eq(summarize19.judge_step({"planned": 100, "view_p99": 10.0, "hold_p99": None, "hold_n": 0, "hold_required": True}, JUDGE), (["no-hold-sample"], 0.0))
    eq(summarize19.judge_step({"planned": 990, "view_p99": 10.0, "hold_p99": 5.0, "hold_n": 3, "hold_required": True, "pick_n": 10, "pick_s5": 10}, JUDGE),
       ([], 0.01), "고르는 사용자 오류도 같은 1% 상한(10 ÷ 1000 = 상한 안)")


@test
def k2_max_step_fail_all_reps():
    """하네스 리뷰 K2를 Q/A 36이 바꿈: 모든 회차가 최대 계단에서 어긴 방식만 max-fail(D 추정 없음 · 후보 제외) — 일부 회차는 표지(qa36)."""
    with tempfile.TemporaryDirectory() as tmp:
        for rep in (1, 2, 3):
            put(tmp, "ttl1-bytes-gzip", 1, rep, ["ok"], passed=True)
            put(tmp, "ttl1-bytes-gzip", 10, rep, ["ok"], passed=False)          # 모든 회차가 최대 계단 어김
        t = summarize19.resource_table(tmp)
        r = t["ttl1-bytes-gzip"]
        eq((r["ct_status"], r["c_t"], r["d_est_cores"], r["nonmonotonic_reps"], r["max_fail_reps"]), ("max-fail", None, None, [1, 2, 3], [1, 2, 3]))
        line = next(x for x in summarize19.table_text({"table": t, "ladder": L5, "decision": summarize19.decide_resource(t)}) if x.startswith("| ttl1-bytes-gzip |"))
        assert "단조 아님" in line and "최대 계단 실패" in line, line
        tt = table_of(none_gzip=(8, 0.30), ttl1_bytes_gzip=(1, 0.30))
        tt["ttl1-bytes-gzip"].update(r)
        eq(summarize19.decide_resource(tt)["rejected"]["ttl1-bytes-gzip"], "max-step-fail(최대 계단 실패 — D 추정 불가)")
    with tempfile.TemporaryDirectory() as tmp:   # 한 회차는 어느 계단도 못 지킴 · 나머지는 통과 = 3회 모두 통과한 계단 없음(Q/A 29) — max-fail과 나눠 적는다
        for rep in (1, 2, 3):
            for c in (1, 2, 4, 8):
                put(tmp, "ttl1-bytes-gzip", c, rep, ["ok"], passed=False)
            put(tmp, "ttl1-bytes-gzip", 10, rep, ["ok"], passed=rep != 2)
        r = summarize19.resource_table(tmp)["ttl1-bytes-gzip"]
        eq((r["ct_status"], r["d_est_cores"], r["needed_by_rep"], r["top_fail_reps"]), ("no-common-pass", None, [10, None, 10], [2]))
        tt = table_of(none_gzip=(8, 0.30))
        tt["ttl1-bytes-gzip"].update(r)
        assert summarize19.decide_resource(tt)["rejected"]["ttl1-bytes-gzip"].startswith("no-common-pass"), summarize19.decide_resource(tt)["rejected"]


@test
def k3_resources_and_jvm_checked():
    eq(plan19.config_check("none-gzip", fake_cfg("none-gzip", cpus=4), 4)[0], 0)
    for role, key, val, want in (("db", "cpu", 1_000_000_000, "db NanoCpus"), ("redis", "mem", 2 ** 30 * 2, "redis Memory"),
                                 ("app", "mem", 2 * 2 ** 30, "app Memory"), ("db", "mem", 4 * 2 ** 30, "db Memory")):
        cfg = fake_cfg("none-gzip", cpus=4)
        next(c for c in cfg["containers"] if c["name"].endswith(f"-{role}-1"))[key] = val
        rc, out = plan19.config_check("none-gzip", cfg, 4)
        assert rc == 1 and any(x.startswith(want) for x in out["detail"]), (role, key, out)
    cfg = fake_cfg("none-gzip", cpus=4)
    cfg["java_tool_options"] = [JTO.replace("ZGenerational", "ZUncommit")]
    rc, out = plan19.config_check("none-gzip", cfg, 4)
    assert rc == 1 and any(x.startswith("JAVA_TOOL_OPTIONS") for x in out["detail"]), out
    cfg = fake_cfg("none-gzip", cpus=4)
    del cfg["java_tool_options"]
    eq(plan19.config_check("none-gzip", cfg, 4)[0], 1, "JVM 옵션을 못 읽으면 불일치")
    eq(plan19.config_check("none-gzip", fake_cfg("none-gzip", cpus=4, local=True), 4, local=True)[0], 0, "로컬 검증은 RES_LOCAL과 대조")
    eq(plan19.config_check("none-gzip", fake_cfg("none-gzip", cpus=4, local=True), 4)[0], 1, "본측정에 로컬 자원 = 불일치")
    # 본측정(--smoke 아님)에서 RES_ENV19 덮어쓰기 거부 · 스모크는 허용
    env = dict(__import__("os").environ, RES_ENV19="DB_CPUS=1")
    r = subprocess.run(["bash", str(HERE / "run19.sh"), "--dry-run", "--stage", "resource", "--cell", "none-gzip", "--rep", "1", "--id", "x", "--cpus", "4"],
                       capture_output=True, text=True, env=env)
    assert r.returncode == 2 and "RES_ENV19" in r.stderr, (r.returncode, r.stderr[-400:])
    r = subprocess.run(["bash", str(HERE / "run19.sh"), "--dry-run", "--smoke", "--worktree", "--stage", "resource", "--cell", "none-gzip", "--rep", "1",
                        "--id", "smoke19-x", "--cpus", "4"], capture_output=True, text=True, env=env)
    assert r.returncode == 0 and "DB_CPUS=1" in r.stdout, (r.returncode, r.stdout[-400:], r.stderr[-400:])


@test
def k4_sample_coverage():
    eq((plan19.STATS_MAX_GAP_S, plan19.PC_SAMPLE_MAX_GAP_S), (10, 15))

    def drop_db(d):
        p = d / "timeline-stats.jsonl"
        p.write_text("\n".join(x for x in p.read_text().splitlines() if "-db-" not in x) + "\n")

    def gap_app(d):   # 판정 구간(T0 + 5초 ~ 20초) 안 앱 표본 11초 비움
        p = d / "timeline-stats.jsonl"
        p.write_text("\n".join(x for x in p.read_text().splitlines()
                               if not ("-app-" in x and T0 + 6000 <= json.loads(x)["t_ms"] <= T0 + 16000)) + "\n")

    def few_pc(d):
        (d / "timeline-client.jsonl").write_text(json.dumps({"t": _iso(T0), "k6_pcpu": 1, "mem_avail_kb": 20_000_000, "stat": "cpu  1 0 0 1 0 0 0 0 0 0",
                                                             "ncpu": 24}) + "\n")

    with tempfile.TemporaryDirectory() as tmp:
        for i, (tw, want) in enumerate(((drop_db, "invalid:stats-sparse"), (gap_app, "invalid:stats-sparse"), (few_pc, "invalid:pc-sample-sparse"))):
            out, status = summarize19.rep_summary(make_rep(f"{tmp}/{i}", tweak=tw))
            eq(status, want, tw.__name__)
            eq(summarize19.kind_of(status), "harness")
        out, _ = summarize19.rep_summary(make_rep(f"{tmp}/ok"))
        cov = out["coverage"]
        # 판정 구간 = 부하 창 시작(T0 − 300) + 5초 ~ + 20초 = [T0 + 4700, T0 + 19700] → 1초 표본 T0 + 5000 … 19000 = 15개 · 끝 간격 300 · 700
        eq((cov["stats"][0]["app"]["n"], cov["stats"][0]["db"]["max_gap_ms"], cov["pc"]["max_gap_ms"]), (15, 1000, 5000))
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/gap", tweak=gap_app))
        eq(out["coverage"]["stats"][0]["app"]["max_gap_ms"], 12000)   # T0 + 5000 다음이 T0 + 17000


@test
def k5_ok_without_summary_is_harness():
    with tempfile.TemporaryDirectory() as tmp:
        put(tmp, "none-gzip", 1, 1, ["ok"], passed=True)
        (Path(tmp) / "none-gzip" / "c1" / "rep1" / "summary19.json").unlink()
        eq(summarize19.stair_state(Path(tmp) / "none-gzip" / "c1" / "rep1"), "retry", "status ok인데 요약 없음 = 하네스 무효")
        put(tmp, "ttl1-objects", 1, 1, ["ok", "ok", "ok"], passed=True)
        (Path(tmp) / "ttl1-objects" / "c1" / "rep1" / "summary19.json").write_text("{깨짐")
        eq(summarize19.stair_state(Path(tmp) / "ttl1-objects" / "c1" / "rep1"), "stuck", "깨진 요약 3번 = 하네스 2번 재측정을 다 씀")
        eq(summarize19.next_action(tmp, 1, "none-gzip"), "run 1 2")


@test
def k6_quiet_and_hold_ttl():
    with tempfile.TemporaryDirectory() as tmp:
        _, status = summarize19.rep_summary(make_rep(f"{tmp}/a", tweak=lambda d: (d / "db-dump.json").write_text(json.dumps({"held": [2], "now_ms": T0 + 1000 + 300_000}))))
        eq(status, "invalid:hold-ttl-dump-exceeded", "첫 선점(T0 + 1000에 보냄) ~ 덤프 완료 ≥ 홀드 TTL 300초(통과 회차 — 루프 2 L1에서 구간을 나눔)")
        _, status = summarize19.rep_summary(make_rep(f"{tmp}/b", tweak=lambda d: (d / "db-dump.json").write_text(json.dumps({"held": [2]}))))
        eq(status, "invalid:hold-ttl-unknown")
        _, status = summarize19.rep_summary(make_rep(f"{tmp}/c", tweak=lambda d: (d / "harness-reasons.txt").write_text("quiet-timeout\n")))
        eq(status, "invalid:quiet-timeout")
    # run19.sh quiet19: 상한에 닿으면 quiet-timeout(부하 뒤는 quiet-timeout-load) 사유를 남긴다 — 상한만 줄여 함수를 떼어 돌린다
    src = (HERE / "run19.sh").read_text()
    start = src.index("quiet19() {")
    fn = src[start:src.index("\n}\n", start) + 3]
    with tempfile.TemporaryDirectory() as tmp:
        script = ('hreason() { echo "$1" >> "$DIR/harness-reasons.txt"; }\n' + fn + f'DIR={tmp}; BASE_URL=http://127.0.0.1:9; QUIET_MAX_S=2\nquiet19 warmup\nquiet19 load\n')
        sh_run(script, timeout=60)
        eq((Path(tmp) / "harness-reasons.txt").read_text().split(), ["quiet-timeout", "quiet-timeout-load"])


def fake_k6(path, ver):
    path.write_text(f"#!/bin/sh\necho 'k6 {ver} (fake)'\n")
    path.chmod(0o755)


@test
def k7_k6_pinned():
    with tempfile.TemporaryDirectory() as tmp:
        k6 = Path(tmp) / "k6fake"
        fake_k6(k6, "v2.4.0")
        args = ["bash", str(HERE / "campaign19.sh"), "--stage", "sse", "--sha", "HEAD", "--simulate", "--worktree", "--results-root", f"{tmp}/res",
                "--id", "simk6", "--k6-bin", str(k6)]
        r = subprocess.run(args, capture_output=True, text=True, timeout=600)
        eq(r.returncode, 0, (r.stdout + r.stderr)[-500:])
        plan = json.loads((Path(tmp) / "res/simk6/sse/plan.json").read_text())
        eq((plan["k6_version"], len(plan["k6_sha256"])), ("k6 v2.4.0 (fake)", 64))
        fake_k6(k6, "v2.5.0")
        r = subprocess.run(args, capture_output=True, text=True, timeout=600)
        assert r.returncode == 2 and "k6" in r.stderr and "다르다" in r.stderr, (r.returncode, r.stderr[-400:])
    # run19.sh(본측정 경로)도 캠페인이 고정한 k6 sha256과 다르면 거부(서버 접속 전)
    with tempfile.TemporaryDirectory() as tmp:
        k6 = Path(tmp) / "k6fake"
        fake_k6(k6, "v2.4.0")
        env = dict(__import__("os").environ, K6_PIN_SHA256="0" * 64, K6_PIN_VERSION="k6 v2.4.0 (fake)")
        r = subprocess.run(["bash", str(HERE / "run19.sh"), "--worktree", "--stage", "resource", "--cell", "none-gzip", "--rep", "1", "--id", "x", "--cpus", "4",
                            "--k6-bin", str(k6), "--images", "/dev/null", "--results-root", f"{tmp}/res"], capture_output=True, text=True, env=env, timeout=120)
        assert r.returncode == 2 and "k6" in r.stderr and "sha256" in r.stderr, (r.returncode, r.stderr[-400:])


def make_sse(root, conns, tweak=None):
    """SSE 회차 고정 입력(make_rep sse + SSE 기록). 쓰기 창(PC ms = 서버 ms) T0 − 1000 ~ T0 + 10000 · 연결 3."""
    def tw(d):
        (d / "sse-opened.json").write_text(json.dumps({"t_ms": T0 - 5000, "conns": 3, "ready": 3, "failed": 0, "timeout": False}))
        with open(d / "sse-conns.jsonl", "w") as f:
            for c in conns:
                f.write(json.dumps({"t_open": T0 - 9000, "t_hdr": T0 - 8990, "status": 200, "t_snap": T0 - 8000, "snap_bytes": 100, "n_change": 0, "n_ping": 0,
                                    "err": None, "t_close": T0 + 16000, **c}) + "\n")
        with gzip.open(d / "sse-frames.jsonl.gz", "wt") as f:
            for c in (0, 2):
                for t, s in ((T0 + 1030, [[1, False]]), (T0 + 2030, [[2, False]]), (T0 + 3030, [[1, True]])):
                    f.write(json.dumps({"c": c, "t": t, "s": s}) + "\n")
            f.write(json.dumps({"c": 1, "t": T0 + 1040, "s": [[1, False]]}) + "\n")
        (d / "sse-window.json").write_text(json.dumps({"t_start_ms": T0 - 10000, "t_opened_ms": T0 - 7000, "t_write0_ms": T0 - 1000, "t_write1_ms": T0 + 10000,
                                                       "t_stop_ms": T0 + 16000}))
        (d / "k6-window.json").write_text(json.dumps({"t0_ms": T0 - 1000, "t1_ms": T0 + 10000, "exit": 0, "clock_offset_ms_given": 0, "pc_cpus": 24}))
        (d / "snap-opened.json").write_text(json.dumps({}))
        if tweak:
            tweak(d)
    return make_rep(root, stage="sse", cell="sse500", tweak=tw)


@test
def k8_k15_sse_hold_and_miss_are_results():
    # 연결 1이 쓰기 창 안(T0 + 2500)에 서버 쪽 EOF로 닫힘 → 결과(유지 2 · 서버 쪽 종료 1) · 놓침(연결 1의 두 번째 선점)도 결과(놓친 비율)
    conns = [{"c": 0}, {"c": 1, "err": "eof", "t_close": T0 + 2500}, {"c": 2}]
    with tempfile.TemporaryDirectory() as tmp:
        d = make_sse(tmp, conns)
        out, status = summarize19.rep_summary(d)
        eq(status, "ok", out.get("reasons"))
        (d / "summary19.json").write_text(json.dumps(out))
        (d / "plan.json").write_text(json.dumps(plan19.render("sse", "sse500", 1)))      # 표는 고정 계획 회차만(루프 3 codex 1) — 요약을 쓴 뒤 계획을 고정 값으로
        (d / "meta.json").write_text(json.dumps({"stage": "sse", "cell": "sse500", "rep": 1, "app_cpus": 10, "smoke": False}))
        eq(out["sse"]["hold"], {"ready": 3, "alive_write0": 3, "alive_write1": 2, "closed_server": 1, "closed_client": 0,
                                "closed_server_in_write": 1, "closed_client_in_write": 0})
        p = out["sse"]["propagation"]
        eq((p["expected"], p["delivered"], p["missed"]), (8, 7, 1))
        near(p["miss_frac"], 1 / 8)
        eq(summarize19.sse_table(Path(tmp) / "sse")["sse500"]["miss_frac"], 1 / 8)
        eq(summarize19.sse_table(Path(tmp) / "sse")["sse500"]["closed_server"], 1)
    # 클라이언트 · 환경 쪽 오류(연결 리셋 등 OSError) = 환경 무효 · 서버가 200이 아닌 응답 = 서버 쪽(결과)
    for err, want in (("ConnectionResetError: [Errno 104] Connection reset by peer", "invalid:sse-conn-error"), ("IncompleteReadError: 0 bytes read", "ok"),
                      ("http 503", "ok"), ("ValueError: bad json", "invalid:sse-client-error")):
        with tempfile.TemporaryDirectory() as tmp:
            _, status = summarize19.rep_summary(make_sse(tmp, [{"c": 0}, {"c": 1, "err": err, "t_close": T0 + 2500}, {"c": 2}]))
            eq(status, want, err)
    eq((summarize19.kind_of("invalid:sse-conn-error"), summarize19.kind_of("invalid:sse-client-error")), ("env", "harness"))
    eq(hasattr(plan19, "SSE_MISS_MAX"), False, "K15 — 놓침 상한은 없앴다(결과)")


@test
def k10_no_sample_conn_needs_server_evidence():
    v = summarize19.ladder_verdict([st(0, 500, None, None, planned=60000, conn=60000)], JUDGE)
    eq(summarize19.conn_error_env("resource", v["steps"], v["first_fail"], judge=dict(JUDGE, server_sat_frac=0.9), app_cpu=[9.5], cpus=10.0), False,
       "판정 표본 0 + 연결 실패 + 앱 CPU ≥ 0.9c = 서버 쪽 근거 → 결과")
    eq(summarize19.conn_error_env("resource", v["steps"], v["first_fail"], judge=dict(JUDGE, server_sat_frac=0.9), app_cpu=[3.0], cpus=10.0), True,
       "서버 쪽 근거 없음 → 환경 무효")
    eq(summarize19.conn_error_env("resource", v["steps"], v["first_fail"], judge=dict(JUDGE, server_sat_frac=0.9), app_cpu=[None], cpus=10.0), True)
    eq(plan19.SERVER_SAT_FRAC, 0.9)

    def all_conn(d):   # 모든 조회가 연결 실패(판정 표본 0) — 앱 CPU 2/1코어(make_rep)는 포화 → 결과
        k6sum_edit(d, lambda m: (m.update({"view_conn_0": {"values": {"count": 600}}, "view_ok_0": {"values": {"count": 0}},
                                           "view_gzip_0": {"values": {"count": 0}}}), m.pop("view_ms_0")))
    with tempfile.TemporaryDirectory() as tmp:
        out, status = summarize19.rep_summary(make_rep(tmp, tweak=all_conn))
        eq((status, out["resource"]["pass"]), ("ok", False), out.get("reasons"))


@test
def k11_table_medians_exclude_failed_reps():
    with tempfile.TemporaryDirectory() as tmp:
        for rep, p, late, cl in ((1, True, 100.0, 50.0), (2, False, 9000.0, 5000.0), (3, True, 200.0, 60.0)):
            put(tmp, "none-gzip", 1, rep, ["ok"], passed=False)
            for c in (2, 4, 8):
                put(tmp, "none-gzip", c, rep, ["ok"], passed=False)
            put(tmp, "none-gzip", 10, rep, ["ok"], passed=p, stale_late_p99=late, client_p50_sum=cl, view_p99=cl)
        m = summarize19.resource_table(tmp)["none-gzip"]["at_max"]
        eq((m["stale_late_p99"], m["client_p50_sum"], m["stale_late_p99_failed"], m["client_p50_sum_failed"]), (150.0, 55.0, 9000.0, 5000.0))
        eq(m["view_p99"], 60.0, "판정 지표(조회 p99)는 모든 회차 중앙값 그대로")


@test
def k12_send_lag_env_from_k6_evidence():
    eq((plan19.SEND_LAG_P99_MAX_MS, plan19.K6_CPU_SAT_FRAC), (1000.0, 0.9))

    def lag(ms):
        return lambda d: rows_edit(d, lambda rs: [dict(r, t0=r["t0"] + ms, t1=r["t1"] + ms) if r["k"] in ("v", "m") else r for r in rs])
    with tempfile.TemporaryDirectory() as tmp:
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/a", tweak=lag(2000)))
        eq(status, "invalid:k6-send-lag", "서버는 버텼는데(조회 p99 40) 예정 대비 2초 늦게 보냄 = PC 쪽")
        eq(summarize19.kind_of(status), "env")
        near(out["send"]["lag_ms_p99"], 2002, tol=1)

        def lag_slow(d):
            lag(2000)(d)
            k6sum_edit(d, lambda m: m["view_ms_0"]["values"].update({"p(99)": 900.0}))
        _, status = summarize19.rep_summary(make_rep(f"{tmp}/b", tweak=lag_slow))
        eq(status, "ok", "서버가 느린 계단의 송신 지연은 PC 원인이라 하지 않는다(결과)")

        def lag_drop(d):
            lag(2000)(d)
            k6sum_edit(d, lambda m: (m["dropped_iterations{scenario:view0}"]["values"].update({"count": 3}),
                                     m["iterations{scenario:view0}"]["values"].update({"count": 597}), m["view_n_0"]["values"].update({"count": 597}),
                                     m["view_ok_0"]["values"].update({"count": 597}), m["view_gzip_0"]["values"].update({"count": 597})))
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/c", tweak=lag_drop))
        eq(out["send"]["skipped"], ["view0"], "보내지 못한 반복이 있는 시나리오는 반복 번호가 밀려 송신 지연을 재지 않는다")
        eq(status, "invalid:k6-send-lag", "고르는 사용자 맵 행의 송신 지연은 그대로 잰다")

        def cpu_sat(d):
            p = d / "timeline-client.jsonl"
            p.write_text(p.read_text() + json.dumps({"t": _iso(T0 + 7000), "k6_pcpu": 2200, "mem_avail_kb": 20_000_000}) + "\n")
        _, status = summarize19.rep_summary(make_rep(f"{tmp}/d", tweak=cpu_sat))
        eq(status, "invalid:k6-cpu-saturated", "k6 CPU 2200% ≥ 0.9 × 24코어")
        _, status = summarize19.rep_summary(make_rep(f"{tmp}/e", tweak=lambda d: (d / "k6-window.json").write_text(json.dumps({"t0_ms": T0 - 300, "t1_ms": T0 + 20500}))))
        eq(status, "invalid:pc-cpus-missing")


@test
def k13_map19_judges_by_send_time():
    src = (HERE.parent / "scenarios" / "map19.js").read_text()
    assert "const tSend = Date.now();" in src and "tSend - exec.scenario.startTime >= WARM_MS" in src, "판정 창은 보낸 시각 기준"
    assert "Date.now() - exec.scenario.startTime >= WARM_MS" not in src
    assert "ss: exec.scenario.startTime + OFF" in src, "송신 지연(K12) — 시나리오 시작 시각을 행에"


@test
def qa32_identity_measured_below_wire():
    eq(plan19.IDENTITY_MEASURE_RATE, 150)
    p = plan19.render("resource", "none-identity", 1, cpus=10)
    eq((p["steps"], p["planned"]["view"], p["k6"]["env"]["STEPS"]), ([150.0], [150 * plan19.RES_S], "150"))
    eq(plan19.render("resource", "none-gzip", 1, cpus=10)["steps"], [float(plan19.T_RATE)])
    b = plan19.budget()
    eq((b["stages"]["resource"]["identity_measure_rate"], b["problems"]), (150, []))
    old = plan19.IDENTITY_MEASURE_RATE
    try:
        plan19.IDENTITY_MEASURE_RATE = 200
        assert any("IDENTITY_MEASURE_RATE" in x for x in plan19.budget()["problems"])
    finally:
        plan19.IDENTITY_MEASURE_RATE = old
    with tempfile.TemporaryDirectory() as tmp:
        for r in (1, 2, 3):
            put(tmp, "none-identity", 10, r, ["ok"], passed=True, rate=150.0, false_hold=0.3)
        row = summarize19.resource_table(tmp)["none-identity"]
        eq((row["ct_status"], row["d_est_cores"], row["rate"]), ("net-bound", None, 150.0))
        assert "잰 부하 150/s" in row["rate_note"] and "T 300/s에서는 네트워크에 막힘(계산" in row["rate_note"], row["rate_note"]
        assert "150/s" in row["verdict"], row["verdict"]


@test
def k14_campaign_simulate_end_to_end():
    """campaign19.sh --simulate --worktree로 resource 캠페인을 끝까지 — 통과 · 어김 · 무효(재측정) · stuck · 네트워크에 막힘 · 요약 없는 ok(K5) 섞임."""
    lines = []
    for r in (1, 2, 3):
        for c in plan19.CELLS:
            n = c["name"]
            if plan19.net_bound(n):
                lines.append(f"resource:{r}:{n}/c10:1=fail")                     # 최대 계단만 · 어겨도 오르지 않음
            elif n == "none-gzip":
                lines += [f"resource:{r}:{n}/c1:1=fail", f"resource:{r}:{n}/c2:1=fail", f"resource:{r}:{n}/c4:1=pass", f"resource:{r}:{n}/c10:1=pass"]
            elif n == "ttl1-bytes-gzip":                                         # rep 2: c1 하네스 무효 → 재측정 통과 · rep 3: 최대 계단 어김(단조 아님)
                lines += [f"resource:{r}:{n}/c1:1=" + ("invalid:seed-mismatch" if r == 2 else "pass"), f"resource:{r}:{n}/c1:2=pass",
                          f"resource:{r}:{n}/c10:1=" + ("fail" if r == 3 else "pass")]
            elif n == "event-objects" and r == 1:                               # 환경 무효 3번 → stuck → 위는 최대 계단만
                lines += [f"resource:1:{n}/c1:{a}=invalid:k6-conn-error" for a in (1, 2, 3)] + [f"resource:1:{n}/c10:1=pass"]
            elif n == "redis1-objects" and r == 1:                              # status ok인데 요약 없음(K5) → 하네스 재측정 → 통과
                lines += [f"resource:1:{n}/c1:1=ok", f"resource:1:{n}/c1:2=pass", f"resource:1:{n}/c10:1=pass"]
            else:
                lines += [f"resource:{r}:{n}/c1:1=pass", f"resource:{r}:{n}/c10:1=pass"]
    with tempfile.TemporaryDirectory() as tmp:
        sim = Path(tmp) / "sim-plan.txt"
        sim.write_text("\n".join(lines) + "\n")
        r = subprocess.run(["bash", str(HERE / "campaign19.sh"), "--stage", "resource", "--sha", "HEAD", "--simulate", "--worktree", "--results-root", f"{tmp}/res",
                            "--sim-plan", str(sim), "--id", "sim19"], capture_output=True, text=True, timeout=1800)
        root = Path(tmp) / "res/sim19/resource"
        eq(r.returncode, 4, (r.stdout + r.stderr)[-800:])                         # event-objects rep1 c1 stuck이 남음
        log = (root / "CAMPAIGN.log").read_text()
        for want in ("SKIP rep1 none-gzip 앱 CPU 8 — 통과한 계단 위라 측정 안 함", "STUCK rep1 event-objects 앱 CPU 1",
                     "SKIP rep1 event-objects 앱 CPU 2,4,8 — 무효로 남은 계단 위라 측정 안 함", "NETBOUND rep1 none-identity 앱 CPU 1,2,4,8 측정 안 함",
                     "END rep2 ttl1-bytes-gzip/c1 attempt1 invalid:seed-mismatch", "END rep1 redis1-objects/c1 attempt2 ok",
                     "CLIMB rep3 ttl1-bytes-gzip done skipped:2,4,8"):
            assert want in log, (want, log[-1500:])
        # 회차 수(손 계산): 회차마다 identity 6 × 1 + none-gzip 4 + 나머지 7방식 × 2 = 24 · 여기에 ttl1-bytes-gzip 2 · 3 · 2 · event-objects 4 · 2 · 2 ·
        # redis1-objects 3 · 2 · 2 → rep1 33 · rep2 31 · rep3 30 = 94
        eq(len([x for x in log.splitlines() if " RUN " in x]), 94)
        c = json.loads((root / "campaign19.json").read_text())
        t, d = c["table"], c["decision"]
        eq((t["none-gzip"]["needed_by_rep"], t["none-gzip"]["c_t"]), ([4, 4, 4], 4))
        near(t["none-gzip"]["d_est_cores"], 4 * 40000 / 300)   # 4 × 40000 ÷ 300
        eq((t["ttl1-bytes-gzip"]["ct_status"], t["ttl1-bytes-gzip"]["nonmonotonic_reps"]), ("ok", [3]))   # Q/A 36 — 일부 회차 = 표지
        near(t["ttl1-bytes-gzip"]["d_est_cores"], 40000 / 300)
        eq(t["ttl1-bytes-gzip"]["max_step_flag"], "최대 계단 어김 — 단조 아님(rep [3])")
        eq((t["event-objects"]["state"], t["event-objects"]["per_c"]["1"]["stuck_reps"]), ("stuck", [1]))
        eq((t["redis1-objects"]["needed_by_rep"], t["redis1-objects"]["c_t"]), ([1, 1, 1], 1))
        eq((t["none-identity"]["ct_status"], t["none-identity"]["per_c"]["10"]["fail"]), ("net-bound", 3))
        eq((d["rule"], d["not_ok"]), ("incomplete", ["event-objects"]))
        eq((root / "redis1-objects/c1/rep1.attempt1/status").read_text().strip(), "ok")
        r2 = subprocess.run(["bash", str(HERE / "campaign19.sh"), "--check", str(root)], capture_output=True, text=True)
        assert r2.returncode == 4 and "event-objects" in r2.stderr, (r2.returncode, r2.stderr)


@test
def k10b_timeout_status0_is_server_evidence():
    """메인 판정(판단 1): 상태 0 중 걸린 시간이 k6 요청 시간 상한의 TIMEOUT_EVIDENCE_FRAC 이상(시간 초과 — 서버가 답하지 않음) = 서버 쪽 근거 → 결과.
    바로 끝난 상태 0(연결 거부 · 리셋)만 환경 무효 후보."""
    eq((plan19.K6_REQ_TIMEOUT_S, plan19.TIMEOUT_EVIDENCE_FRAC), (60, 0.9))
    env = plan19.render("resource", "none-gzip", 1, cpus=10)["k6"]["env"]
    eq((env["REQ_TIMEOUT_S"], env["TMO_EVIDENCE_MS"]), ("60", "54000"))

    def hold_tmo(d):   # R1 — 선점 상태 0이 60초 걸림(시간 초과) · 조회 · 성공한 선점은 빠름
        rows_add(d, [{"k": "h", "st": 0, "el": 9000, "seat": 5, "s": 0, "t0": T0 + 9000, "t1": T0 + 69000, "ms": 60000.0} for _ in range(30)])

    def hold_refused(d):   # 선점 상태 0이 5ms 만에 끝남(연결 거부) → 환경
        rows_add(d, [{"k": "h", "st": 0, "el": 9000, "seat": 5, "s": 0, "t0": T0 + 9000, "t1": T0 + 9005, "ms": 0.0} for _ in range(30)])

    def view_tmo(d):   # 조회 연결 실패 3 중 시간 초과 2(k6 view_tmo_0) → 결과
        k6sum_edit(d, lambda m: m.update({"view_conn_0": {"values": {"count": 3}}, "view_tmo_0": {"values": {"count": 2}}}))
    with tempfile.TemporaryDirectory() as tmp:
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/a", tweak=hold_tmo))
        eq((status, out["resource"]["pass"], out["steps"][0]["conn_tmo"]), ("ok", False, 30), out.get("reasons"))
        _, status = summarize19.rep_summary(make_rep(f"{tmp}/b", tweak=hold_refused))
        eq(status, "invalid:k6-conn-error")
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/c", tweak=view_tmo))
        eq((status, out["steps"][0]["conn_tmo"]), ("ok", 2), out.get("reasons"))
    src = (HERE.parent / "scenarios" / "map19.js").read_text()
    assert "timeout: `${REQ_TIMEOUT_S}s`" in src and "view_tmo_${i}" in src, "map19: 요청 시간 상한 고정 · 시간 초과 상태 0 계수"


# ---- 하네스 리뷰 루프 2(L1~L11 — 판정표 2026-11-24 · 감사 4건 반영) ---------------------------------------------------------------------
def _slow(d):   # 과부하(기준 어김) — 조회 p99 900
    k6sum_edit(d, lambda m: m["view_ms_0"]["values"].update({"p(99)": 900.0}))


def _dump_at(ms):
    return lambda d: (d / "db-dump.json").write_text(json.dumps({"held": [2], "now_ms": ms}))


@test
def l1_hold_ttl_load_and_dump():
    """첫 선점 ~ k6 끝 ≥ TTL = 하네스 무효(화면 나이 · 쓰기 기록의 전제) · 첫 선점 ~ 덤프 ≥ TTL = 과부하 회차는 허용(overload_tolerated) · 통과 회차는 무효."""
    def over_dump(d):   # 메인 재현 P1: 과부하 + quiet-timeout-load + 덤프 = 첫 선점(T0 + 1000) + 300초
        _slow(d)
        (d / "harness-reasons.txt").write_text("quiet-timeout-load\n")
        _dump_at(T0 + 1000 + 300_000)(d)

    def k6_long(d):     # k6 끝(PC ms + 시계 차 0) = 첫 선점 + 300초 — 과부하여도 무효
        _slow(d)
        w = json.loads((d / "k6-window.json").read_text())
        (d / "k6-window.json").write_text(json.dumps(dict(w, t1_ms=T0 + 1000 + 300_000)))
    with tempfile.TemporaryDirectory() as tmp:
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/a", tweak=over_dump))
        eq((status, out["resource"]["pass"]), ("ok", False), out.get("reasons"))
        eq(out["overload_tolerated"], ["hold-ttl-dump-exceeded", "quiet-timeout-load"])
        eq(out["hold_ttl_check"], {"first_hold_t0": T0 + 1000, "k6_end_ms": T0 + 20_500, "dump_now_ms": T0 + 301_000, "ttl_ms": 300_000})
        _, status = summarize19.rep_summary(make_rep(f"{tmp}/b", tweak=_dump_at(T0 + 1000 + 300_000)))
        eq(status, "invalid:hold-ttl-dump-exceeded", "통과 회차의 덤프 TTL 넘김 = 무효")
        out, _ = summarize19.rep_summary(make_rep(f"{tmp}/c", tweak=k6_long))
        assert "hold-ttl-load-exceeded" in out["reasons"], out["reasons"]
        _, status = summarize19.rep_summary(make_rep(f"{tmp}/d", tweak=lambda d: (d / "k6-window.json").unlink()))
        assert "hold-ttl-unknown" in status, status
    # 예산: 첫 선점 ~ k6 끝(부하 + gracefulStop) · ~ 덤프(+ quiet 상한 + 수집) — 통과 회차가 덤프 전에 쓸 수 있는 quiet 시간
    eq((plan19.QUIET_MAX_S, plan19.COLLECT_S), (180, 30))
    h = plan19.budget()["hold_ttl"]
    eq(h["resource"], {"load_end_s": 130, "dump_worst_s": 130 + 180 + 30, "pass_quiet_allow_s": 300 - 130 - 30, "ttl_s": 300})
    eq(h["tfind"]["pass_quiet_allow_s"], 300 - 250 - 30)
    old = plan19.COLLECT_S
    try:
        plan19.COLLECT_S = 200
        assert any("수집" in p for p in plan19.budget()["problems"]), plan19.budget()["problems"]
    finally:
        plan19.COLLECT_S = old
    eq(plan19.render("resource", "none-gzip", 1, cpus=10)["quiet_max_s"], 180)
    src = (HERE / "run19.sh").read_text()
    fn = src[src.index("quiet19() {"):]
    fn = fn[:fn.index("\n}\n")]
    assert "180" not in fn and "QUIET_MAX_S" in fn, "quiet 상한은 plan19 한 곳"


@test
def l2_sse_open_server_side_is_result():
    """열기 단계: 서버 쪽(http 상태 · eof · end · IncompleteRead) = 결과(준비 수 · 거절 수) · 시한 초과 · 클라이언트 쪽 = 무효 ·
    쓰기 자체가 없음(sse-no-writes — 하네스) ≠ 서버 거절로 받을 연결이 없음(결과)."""
    def opened(ready, timeout=False):
        return lambda d: (d / "sse-opened.json").write_text(json.dumps({"t_ms": T0 - 5000, "conns": 3, "ready": ready, "failed": 3 - ready, "timeout": timeout}))
    rej = {"err": "http 503", "t_snap": None, "t_close": T0 - 8990, "status": 503, "snap_bytes": None}
    with tempfile.TemporaryDirectory() as tmp:
        out, status = summarize19.rep_summary(make_sse(f"{tmp}/a", [{"c": 0}, dict(rej, c=1), {"c": 2}], tweak=opened(2)))
        eq(status, "ok", out.get("reasons"))
        eq(out["sse"]["open"], {"conns": 3, "ready": 2, "server_side": 1, "client_side": 0, "waiting": 0, "timeout": False})
        eq(out["sse"]["ready"], 2)
        # 모든 연결이 첫 맵 전에 서버 거절 → 받을 연결 없음 = 결과(감사 4)
        out, status = summarize19.rep_summary(make_sse(f"{tmp}/b", [dict(rej, c=i) for i in range(3)], tweak=opened(0)))
        eq((status, out["sse"]["open"]["server_side"], out["sse"]["no_receivers"]), ("ok", 3, True), out.get("reasons"))
        # 연결 실패(OSError) = 환경 · 시한 초과(첫 맵도 종료도 없음) = 하네스
        out, status = summarize19.rep_summary(make_sse(f"{tmp}/c", [{"c": 0}, dict(rej, c=1, err="ConnectionRefusedError: [Errno 111] refused", status=None), {"c": 2}],
                                                       tweak=opened(2)))
        eq(status, "invalid:sse-conn-error")
        _, status = summarize19.rep_summary(make_sse(f"{tmp}/d", [{"c": 0}, dict(rej, c=1, err=None, status=200, t_close=T0 + 16000), {"c": 2}],
                                                     tweak=opened(2, timeout=True)))
        eq(status, "invalid:sse-open-timeout")

        def no_writes(d):   # 쓰기 자체가 없음 — 맵에 선점 후보가 없어(cand 0) 선점 · 해제 행 없음(cand > 0인데 h가 없으면 hold-rows-missing — 루프 4 P2)
            rows_edit(d, lambda rs: [dict(r, cand=0) if r["k"] == "m" else r for r in rs if r["k"] not in ("h", "r")])
            (d / "db-dump.json").write_text(json.dumps({"held": [], "now_ms": T0 + 60_000}))
        out, status = summarize19.rep_summary(make_sse(f"{tmp}/e", [{"c": 0}, {"c": 1}, {"c": 2}], tweak=no_writes))
        eq(status, "invalid:sse-no-writes")


def _add_sold(seat):
    def tw(d):
        done = []

        def f(rs):
            for r in rs:
                if r["k"] == "v" and not done:
                    r["sold"] = r["sold"] + [seat]
                    done.append(1)
            return rs
        rows_edit(d, f)
    return tw


@test
def l3_stale_unexplained_is_harness_invalid():
    with tempfile.TemporaryDirectory() as tmp:
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/a", tweak=_add_sold(9999)))   # 메인 재현 P2
        eq((status, out["stale"]["unexplained"]), ("invalid:stale-unexplained", 1))
        eq(summarize19.kind_of(status), "harness")

        def over(d):   # 과부하 회차(gracefulStop이 끊은 쓰기는 기록이 없다) — 결과로 두되 그 회차 화면 나이는 비교에서 뺀다
            _slow(d)
            _add_sold(9999)(d)
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/b", tweak=over))
        eq((status, out["overload_tolerated"]), ("ok", ["stale-unexplained"]))
        r = out["resource"]
        eq((r["stale_late_p50"], r["stale_late_p99"], r["stale_late_frac"], r["stale_excluded"]), (None, None, None, "unexplained"))


@test
def l4_coverage_counts_parseable_values():
    def app_cpu_dash(d):   # 메인 재현 P3 — 시각 표본은 있으나 앱 CPU 값이 '--'
        p = d / "timeline-stats.jsonl"
        p.write_text("\n".join(json.dumps(dict(o, CPUPerc="--")) if "-app-" in o["Name"] else json.dumps(o)
                               for o in map(json.loads, p.read_text().splitlines())) + "\n")

    def db_mem_dash(d):
        p = d / "timeline-stats.jsonl"
        p.write_text("\n".join(json.dumps(dict(o, MemUsage="-- / --")) if "-db-" in o["Name"] else json.dumps(o)
                               for o in map(json.loads, p.read_text().splitlines())) + "\n")

    def pc_cpu_null(d):
        p = d / "timeline-client.jsonl"
        p.write_text("\n".join(json.dumps(dict(o, k6_pcpu=None)) for o in map(json.loads, p.read_text().splitlines())) + "\n")
    with tempfile.TemporaryDirectory() as tmp:
        for i, (tw, want) in enumerate(((app_cpu_dash, "invalid:stats-sparse"), (db_mem_dash, "invalid:stats-sparse"), (pc_cpu_null, "invalid:pc-sample-sparse"))):
            _, status = summarize19.rep_summary(make_rep(f"{tmp}/{i}", tweak=tw))
            eq(status, want, tw.__name__)


@test
def l5_pc_sampler_uses_launched_k6_pid():
    """PC CPU 표본기는 실행기가 띄운 k6의 PID(파일)를 쓴다 — 같은 이름의 다른 프로세스를 고르지 않는다(pgrep 감싸개가 다른 PID를 먼저 내도)."""
    src = (HERE / "run19.sh").read_text()
    assert "pgrep" not in src, "이름으로 k6를 고르지 않는다"
    start = src.index("k6pid_line19() {")
    fn = src[start:src.index("\n}\n", start) + 3]
    with tempfile.TemporaryDirectory() as tmp:
        b = Path(tmp) / "bin"
        b.mkdir()
        (b / "pgrep").write_text("#!/bin/sh\necho 1\necho 2\n")
        (b / "pgrep").chmod(0o755)
        script = (f'export PATH={b}:$PATH\nclient_line14() {{ echo "pid=$1"; }}\n' + fn +
                  f'sleep 30 & P=$!\necho $P > {tmp}/k6.pid\nk6pid_line19 {tmp}/k6.pid\necho "want=$P"\nkill $P\n'
                  f'k6pid_line19 {tmp}/none.pid\n')
        out = sh_run(script, timeout=60).stdout.splitlines()
        want = next(x for x in out if x.startswith("want="))[5:]
        eq(out[0], f"pid={want}", "기록 PID = 실행기가 띄운 k6")
        assert '"k6_pcpu":null' in out[-1], out
    assert 'K6_PIDF' in src[src.index("start_stats19() {"):src.index("k6env_of() {")], "표본기가 k6 PID 파일을 읽는다"


def _seat_body(n, gz):
    b = json.dumps([_seat5(i) for i in range(1, n + 1)]).encode()
    return gzip.compress(b) if gz else b


def _samples(n_seats, gz=True, bad_shape=False):
    def tw(d):
        s = d / "samples"
        s.mkdir()
        with open(s / "index.jsonl", "w") as f:
            for i in (1, 2):
                body = _seat_body(n_seats, gz)
                if bad_shape:
                    body = json.dumps({"seats": []}).encode()
                (s / f"s{i}.body").write_bytes(body)
                f.write(json.dumps({"i": i, "t_ms": T0 + 6000, "ce": "gzip" if gz and not bad_shape else None, "code": 200, "size": len(body)}) + "\n")
        decode19.run(d, 1)
    return tw


@test
def l6_decode_samples_checked_against_seed():
    with tempfile.TemporaryDirectory() as tmp:
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/a", tweak=_samples(10_000)))
        eq(status, "ok", out.get("reasons"))
        eq(out["decode"]["shape_errors"], [])
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/b", tweak=_samples(9_999)))       # codex 5: 표본 모두 9,999석
        eq(status, "invalid:decode-shape-mismatch")
        assert "9999" in out["decode"]["shape_errors"][0], out["decode"]["shape_errors"]
        _, status = summarize19.rep_summary(make_rep(f"{tmp}/c", tweak=_samples(10_000, bad_shape=True)))
        eq(status, "invalid:decode-shape-mismatch", "배열이 아닌 응답")
    eq(decode19.shape_error([_seat5(1), _seat5(1, False)], 2) is not None, True, "좌석 id 중복")
    eq(decode19.shape_error([dict(_seat5(1), available="yes")], 1) is not None, True, "available이 bool이 아님")
    eq(decode19.shape_error([_seat5(1)], 1), None)


@test
def l7_medians_keep_inf_and_missing():
    with tempfile.TemporaryDirectory() as tmp:
        for rep, (p, x) in enumerate([(True, 40.0), (False, None), (False, None)], 1):    # 메인 재현 P5
            for c in (1, 2, 4, 8):
                put(tmp, "none-gzip", c, rep, ["ok"], passed=False)
            put(tmp, "none-gzip", 10, rep, ["ok"], passed=p, hold_p99=x, view_p99=x)
        m = summarize19.resource_table(tmp)["none-gzip"]["at_max"]
        eq((m["hold_p99"], m["hold_p99_inf"], m["hold_p99_none"]), (None, True, 2), "무한대(실패 · 표본 없음) 회차를 버리지 않는다")
        eq(m["view_p99_range"], [40.0, 40.0])
        t = summarize19.resource_table(tmp)
        line = next(x for x in summarize19.table_text({"table": t, "ladder": L5, "decision": summarize19.decide_resource(t)}) if x.startswith("| none-gzip |"))
        assert "| ∞ ·" in line, line
    with tempfile.TemporaryDirectory() as tmp:
        for rep, x in ((1, 40.0), (2, 50.0), (3, None)):
            put(tmp, "none-gzip", 10, rep, ["ok"], passed=True, hold_p99=x, stale_late_p99=x)
            put(tmp, "none-gzip", 1, rep, ["ok"], passed=False)
            for c in (2, 4, 8):
                put(tmp, "none-gzip", c, rep, ["ok"], passed=False)
        m = summarize19.resource_table(tmp)["none-gzip"]["at_max"]
        eq((m["hold_p99"], m["hold_p99_inf"], m["hold_p99_none"]), (50.0, False, 1), "순위 중앙값 [40, 50, ∞] → 50")
        eq((m["stale_late_p99"], m["stale_late_p99_none"]), (45.0, 1), "무한대가 아닌 지표는 값 없는 회차 수를 칸에")


@test
def l8_false_hold_denominator_is_responded():
    rows = [{"k": "h", "st": 0, "s": 201}, {"k": "h", "st": 0, "s": 409, "c": "SEAT_NOT_AVAILABLE"}, {"k": "h", "st": 0, "s": 409, "c": "HOLD_LIMIT_EXCEEDED"},
            {"k": "h", "st": 0, "s": 0}, {"k": "h", "st": 0, "s": 503}]
    fh = stale19.false_hold(rows)
    eq((fh["attempts"], fh["responded"], fh["failed"], fh["not_available"]), (5, 3, 2, 1))
    near(fh["ratio"], 1 / 3, msg="분모 = 응답 받은 선점(201 · 409)")
    eq(stale19.false_hold([{"k": "h", "s": 0}])["ratio"], None)
    # 통과 회차 필터는 넣지 않는다 — 최대 계단의 유효 회차(실패 회차 포함) 모두(감사 3)
    with tempfile.TemporaryDirectory() as tmp:
        for rep, (p, f) in enumerate(((False, 0.2), (False, 0.3), (True, 0.4)), 1):
            put(tmp, "none-gzip", 10, rep, ["ok"], passed=p, false_hold=f)
            for c in (1, 2, 4, 8):
                put(tmp, "none-gzip", c, rep, ["ok"], passed=False)
        eq(summarize19.resource_table(tmp)["none-gzip"]["at_max"]["false_hold"], 0.3)
    assert "회차 전체" in (HERE.parent / "INTERFACE.md").read_text().split("## 5.")[1].split("## 6.")[0], "INTERFACE §5 — 헛선점은 회차 전체 h 행"


@test
def l9_identity_wire_use_in_budget():
    eq(plan19.IDENTITY_MEASURE_RATE, 150, "Q/A 32 고정 — 바꾸지 않는다")
    w = plan19.budget()["stages"]["resource"]["identity_wire"]
    near(w["mb_s"], (150 + 10) * 0.7 + 0.7 / 2, tol=1e-6, msg="(조회 + W) × 본문 + curl 표본(2초에 하나)")
    near(w["util_pct"], ((150 + 10) * 0.7 + 0.35) / 125 * 100, tol=1e-6)
    eq(plan19.budget()["problems"], [])
    old = plan19.W_RATE
    try:
        plan19.W_RATE = 30                                 # (150 + 30) × 0.7 + 0.35 = 126.35MB/s > 125MB/s
        assert any("회선" in p for p in plan19.budget()["problems"]), plan19.budget()["problems"]
    finally:
        plan19.W_RATE = old
    r = subprocess.run([sys.executable, str(HERE / "plan19.py"), "--budget"], capture_output=True, text=True)
    assert "회선 사용률" in r.stdout and "89.9%" in r.stdout, r.stdout


@test
def l10_sse_mem_window_needs_samples():
    assert plan19.SSE_MEM_WIN_S >= 2 * 4.3, "창 ≥ 표본 간격(스모크 실측 최대 4.3초)의 2배"

    def gap_after(d):   # 모든 연결이 첫 맵을 받은 뒤 창(T0 − 7000 ~)에 앱 표본 없음
        p = d / "timeline-stats.jsonl"
        win = plan19.SSE_MEM_WIN_S * 1000
        p.write_text("\n".join(x for x in p.read_text().splitlines()
                               if not ("-app-" in x and T0 - 7000 <= json.loads(x)["t_ms"] <= T0 - 7000 + win)) + "\n")
    with tempfile.TemporaryDirectory() as tmp:
        out, status = summarize19.rep_summary(make_sse(f"{tmp}/a", [{"c": 0}, {"c": 1}, {"c": 2}], tweak=gap_after))
        assert "stats-sparse" in status, status
        out, status = summarize19.rep_summary(make_sse(f"{tmp}/b", [{"c": 0}, {"c": 1}, {"c": 2}]))
        eq(status, "ok", out.get("reasons"))
        eq(out["sse"]["container_mem"]["win_s"], plan19.SSE_MEM_WIN_S)
    src = (HERE / "run19.sh").read_text()
    assert "sse.mem_win_s" in src, "run19: 첫 맵 뒤 창만큼 기다린 뒤 스냅숏 · 쓰기"


@test
def l11_noncandidate_stuck_is_provisional():
    dr = summarize19.decide_resource
    t = table_of(none_gzip=(8, 0.30), ttl1_bytes_gzip=(1, 0.30))
    t["none-identity"]["state"] = "stuck"
    d = dr(t)
    eq((d["rule"], d["best"], d["provisional"], d["campaign_state"], d["not_ok"]), ("least-d-cores", "ttl1-bytes-gzip", True, "incomplete", ["none-identity"]))
    t = table_of(none_gzip=(8, 0.30), ttl1_bytes_gzip=(1, 0.30))
    t["ttl1-objects"]["state"] = "stuck"                    # 후보 셀이 stuck → 지금처럼 판정하지 않음
    eq((dr(t)["rule"], dr(t)["campaign_state"]), ("incomplete", "incomplete"))
    t = table_of(none_gzip=(8, 0.30))
    t["none-identity"]["state"] = "incomplete"              # 후보 아닌 셀이라도 계단 미완(잴 것이 남음)은 잠정 판정 없음
    eq(dr(t)["rule"], "incomplete")
    d = dr(table_of(none_gzip=(8, 0.30)))
    eq((d["provisional"], d["campaign_state"]), (False, "complete"))
    t = table_of(none_gzip=(8, 0.30), ttl1_bytes_gzip=(1, 0.30))
    t["none-identity"]["state"] = "stuck"
    txt = "\n".join(summarize19.table_text({"table": t, "ladder": L5, "decision": dr(t)}))
    assert "잠정" in txt and "캠페인 미완" in txt, txt


# ---- 하네스 리뷰 루프 3(M1~M8 · Q/A 36~38 · F1 — 2026-11-24) ---------------------------------------------------------------------------
@test
def m1_plan_mismatch_is_not_mixed():
    """codex 1: 계단 상태는 회차의 plan.json · meta.json을 고정 계획(plan19.render)과 대조한다 — 스모크 · 다른 부하 · 길이 · 셀 · CPU · rep = plan-mismatch(하네스)."""
    with tempfile.TemporaryDirectory() as r:                       # codex 재현: rep1만 100/s(스모크)로 통과
        for rep, rate in ((1, 100.0), (2, 300.0), (3, 300.0)):
            put(r, "none-gzip", 1, rep, ["ok"], passed=True, rate=rate)
            put(r, "none-gzip", 10, rep, ["ok"], passed=True, rate=rate)
        row = summarize19.resource_table(r)["none-gzip"]
        assert row["ct_status"] != "ok", (row["ct_status"], row.get("c_t"))
        eq(summarize19.stair_state(Path(r) / "none-gzip" / "c1" / "rep1"), "retry", "계획과 다른 회차 = 하네스 무효(재측정)")
        eq((row["per_c"]["1"]["plan_mismatch_reps"], row["per_c"]["10"]["plan_mismatch_reps"]), ([1], [1]))
        eq(summarize19.next_action(r, 1, "none-gzip"), "run 1 2")
        eq(summarize19.next_action(r, 2, "none-gzip"), "done skipped:2,4,8")
    pm = summarize19.plan_mismatch
    with tempfile.TemporaryDirectory() as r:
        put(r, "none-gzip", 1, 1, ["ok"], passed=True)
        d = Path(r) / "none-gzip" / "c1" / "rep1"
        eq(pm(d, "resource", "none-gzip", 1, 1), [], "고정 계획 그대로")
        for name, edit, want in (
                ("smoke", lambda p, m: p.update(smoke=True), "plan.smoke"),
                ("meta smoke", lambda p, m: m.update(smoke=True), "meta.smoke"),
                ("length", lambda p, m: p.update(step_s=30.0), "plan.step_s"),
                ("cpus", lambda p, m: p.update(cpus=2.0), "plan.cpus"),
                ("cell", lambda p, m: p.update(cell="ttl1-objects"), "plan.cell"),
                ("rep", lambda p, m: m.update(rep=2), "meta.rep"),
                ("meta cpus", lambda p, m: m.update(app_cpus=4), "meta.app_cpus"),
                ("over", lambda p, m: p.update(over={"rate": 400}), "plan.over")):
            p0, m0 = json.loads((d / "plan.json").read_text()), json.loads((d / "meta.json").read_text())
            p, m = copy.deepcopy(p0), copy.deepcopy(m0)
            edit(p, m)
            (d / "plan.json").write_text(json.dumps(p))
            (d / "meta.json").write_text(json.dumps(m))
            got = pm(d, "resource", "none-gzip", 1, 1)
            assert any(x.startswith(want) for x in got), (name, got)
            (d / "plan.json").write_text(json.dumps(p0))
            (d / "meta.json").write_text(json.dumps(m0))
        (d / "meta.json").unlink()
        assert pm(d, "resource", "none-gzip", 1, 1), "meta.json 없음 = 대조 불가 = 불일치"
    # campaign19.sh: 스모크 id로 본 캠페인을 시작하지 않는다 · sse 재개도 계획과 다른 회차를 재측정
    with tempfile.TemporaryDirectory() as tmp:
        r = subprocess.run(["bash", str(HERE / "campaign19.sh"), "--stage", "sse", "--sha", "HEAD", "--simulate", "--worktree", "--results-root", f"{tmp}/res",
                            "--id", "smoke19-mix"], capture_output=True, text=True, timeout=300)
        assert r.returncode == 2 and "smoke19-" in r.stderr, (r.returncode, r.stderr[-400:])
        d = Path(tmp) / "res/simx/sse/sse500/rep1"
        d.mkdir(parents=True)
        (d / "plan.json").write_text(json.dumps(dict(plan19.render("sse", "sse500", 1, over={"sseWriteS": 20}), smoke=True, over={"sseWriteS": 20})))
        hh = subprocess.run(["bash", str(HERE / "hhash19.sh"), str(HERE.parents[2])], capture_output=True, text=True).stdout.strip()   # 같은 하네스로 돈 스모크
        (d / "meta.json").write_text(json.dumps({"stage": "sse", "cell": "sse500", "rep": 1, "app_cpus": 10, "smoke": True, "harness_hash": hh}))
        (d / "status").write_text("ok\n")
        r = subprocess.run([sys.executable, str(HERE / "summarize19.py"), "--plan-check", str(d), "sse", "sse500", "1"], capture_output=True, text=True)
        eq(r.returncode, 1, r.stdout + r.stderr)
        r = subprocess.run(["bash", str(HERE / "campaign19.sh"), "--stage", "sse", "--sha", "HEAD", "--simulate", "--worktree", "--results-root", f"{tmp}/res",
                            "--id", "simx"], capture_output=True, text=True, timeout=600)
        eq(r.returncode, 0, (r.stdout + r.stderr)[-600:])
        log = (Path(tmp) / "res/simx/sse/CAMPAIGN.log").read_text()
        assert "RUN rep1 sse500 attempt2" in log, log[-800:]
        eq((Path(tmp) / "res/simx/sse/sse500/rep1.attempt1/status").read_text().strip(), "ok", "스모크 회차는 앞 시도로 옮겨 남긴다(조용히 지우지 않음)")


@test
def m2_false_hold_missing_is_undecidable():
    """codex 2: 최대 계단의 기준(none) · 후보의 헛선점 값이 없으면(결측 회차 포함) 상한 통과 여부 판정 불가 · no-candidate는 실제로 넘었을 때만."""
    dr = summarize19.decide_resource
    d = dr(table_of(none_gzip=(8, None), ttl1_bytes_gzip=(1, 0.30)))
    assert d["rule"] != "no-candidate", d
    eq((d["rule"], d["best"]), ("undecidable", None))
    assert d["rejected"]["ttl1-bytes-gzip"].startswith("판정 불가") and d["rejected"]["none-gzip"].startswith("판정 불가"), d["rejected"]
    t = table_of(none_gzip=(8, 0.30), ttl1_bytes_gzip=(1, 0.30))
    t["ttl1-bytes-gzip"]["at_max"]["false_hold_none"] = 1                # 3회 중 1회 값 없음 — 남은 값만으로 고르지 않는다
    d = dr(t)
    eq((d["rule"], d["best"]), ("undecidable", None))
    assert "결측 1" in d["rejected"]["ttl1-bytes-gzip"], d["rejected"]["ttl1-bytes-gzip"]
    d = dr(table_of(none_gzip=(8, 0.30), ttl1_bytes_gzip=(1, 0.30), ttl5_bytes_gzip=(4, None)))   # 판정 불가 방식이 더 많은 코어 = 결론에 영향 없음
    eq((d["rule"], d["best"]), ("least-d-cores", "ttl1-bytes-gzip"))
    assert d["rejected"]["ttl5-bytes-gzip"].startswith("판정 불가"), d["rejected"]
    t = table_of(none_gzip=(10, 0.20), ttl1_bytes_gzip=(2, 0.40))
    t["none-gzip"]["needed"], t["none-gzip"]["c_t"], t["none-gzip"]["d_est_cores"] = None, None, None
    eq(dr(t)["rule"], "no-candidate", "실제로 상한을 넘음")
    with tempfile.TemporaryDirectory() as tmp:                     # 표: 최대 계단 헛선점 결측 회차 수
        for rep, f in ((1, 0.3), (2, None), (3, 0.3)):
            put(tmp, "none-gzip", 1, rep, ["ok"], passed=True, false_hold=f)
            put(tmp, "none-gzip", 10, rep, ["ok"], passed=True, false_hold=f)
        eq(summarize19.resource_table(tmp)["none-gzip"]["at_max"]["false_hold_none"], 1)


@test
def m3_consistency_keys_complete_and_numeric():
    """codex 3: 정합성 응답의 필수 위반 키(앱 /internal/consistency의 v_* — LoadtestDataService.consistency) 전부 · 숫자 0. 누락 · null · 형식 오류 = consistency-unreadable(하네스)."""
    keys = plan19.CONSISTENCY_KEYS
    app = (HERE.parents[2] / "main-app/src/main/kotlin/com/jun/labs/seatreservation/loadtest/LoadtestDataService.kt").read_text()
    import re
    eq(sorted(set(re.findall(r"AS (v_[a-z_]+)", app))), sorted(keys), "앱 consistency의 v_* 목록 = 필수 키")
    full = {k: 0 for k in keys}
    eq((summarize19.consistency_unreadable(full), summarize19.consistency_violations(full)), ([], {}))
    assert summarize19.consistency_unreadable({"v_held_without_hold": None}), "null · 누락"
    for bad in (None, "0", True, [0]):
        assert summarize19.consistency_unreadable(dict(full, v_held_without_hold=bad)), bad
    assert summarize19.consistency_unreadable(dict(full, v_new_thing="x")), "필수 밖 v_*도 숫자여야"
    eq(summarize19.consistency_violations(dict(full, v_over_limit_users=2)), {"v_over_limit_users": 2})
    with tempfile.TemporaryDirectory() as tmp:
        for i, (c, want) in enumerate(((dict(full, v_held_without_hold=None), "invalid:consistency-unreadable"),
                                       ({k: 0 for k in keys if k != "v_counter_mismatch"}, "invalid:consistency-unreadable"),
                                       ({"seats": 10000}, "invalid:consistency-unreadable"),
                                       (dict(full, v_duplicate_hold_seats=1, v_held_without_hold=None), "defect:consistency"))):
            _, status = summarize19.rep_summary(make_rep(f"{tmp}/{i}", tweak=lambda d, c=c: (d / "consistency.json").write_text(json.dumps(c))))
            eq(status, want, c)
        eq(summarize19.kind_of("invalid:consistency-unreadable"), "harness")


@test
def m4_overlapping_writes_are_ambiguous():
    """codex 4: 같은 좌석의 겹친 쓰기(송신 · 응답 구간이 겹침)는 커밋 순서가 모호 — 대조에서 '모호'로 따로 세고 불일치로 보지 않는다 · 모호 비율 > 상한 = 하네스 무효."""
    h = lambda seat, t0, t1: {"k": "h", "seat": seat, "s": 201, "t0": t0, "t1": t1, "ms": float(t1 - t0)}  # noqa: E731
    rl = lambda seat, t0, t1: {"k": "r", "seat": seat, "s": 204, "t0": t0, "t1": t1, "ms": float(t1 - t0)}  # noqa: E731
    w = summarize19.write_record_check([h(1, 1, 2), rl(1, 3, 10), h(1, 4, 6)], {"held": [1]})   # codex 재현 — DB 최종 HELD
    eq((w["ok"], w["ambiguous"], w["only_db"]), (True, 1, []))
    w = summarize19.write_record_check([h(1, 1, 2), rl(1, 3, 10), h(1, 4, 6)], {"held": []})
    eq((w["ok"], w["ambiguous"]), (True, 1), "모호 좌석은 어느 쪽이어도 불일치로 보지 않는다")
    w = summarize19.write_record_check([h(1, 1, 2), rl(1, 3, 4), h(2, 5, 6)], {"held": [1, 2]})
    eq((w["ok"], w["ambiguous"], w["only_db"]), (False, 0, [1]), "겹치지 않는 쓰기는 순서가 분명 — 그대로 대조")
    eq(plan19.WRITE_AMBIGUOUS_MAX, 0.05)

    def amb(d):   # 좌석 3: 선점(4000~4010) · 해제 응답 늦음(4020~9000) · 다른 사용자 선점(4030~4040) → 모호 1 ÷ 쓴 좌석 3 > 5%
        rows_add(d, [dict(h(3, T0 + 4000, T0 + 4010), st=0), dict(rl(3, T0 + 4020, T0 + 9000), st=0), dict(h(3, T0 + 4030, T0 + 4040), st=0)])
    with tempfile.TemporaryDirectory() as tmp:
        out, status = summarize19.rep_summary(make_rep(tmp, tweak=amb))
        eq(status, "invalid:write-record-ambiguous", out.get("reasons"))
        eq((out["write_record"]["ambiguous"], out["write_record"]["seats"]), (1, 3))
        near(out["write_record"]["ambiguous_frac"], 1 / 3)


@test
def m5_sse_parse_errors_are_client_errors():
    """codex 5: sse19 연결 태스크의 파싱 · 형식 예외는 연결 기록(err)에 남아 sse-client-error가 된다 · gather 결과의 태스크 예외도 기록한다."""
    import asyncio
    import time

    async def srv(reader, writer):
        await reader.readuntil(b"\r\n\r\n")
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\nevent:snapshot\ndata:[]\n\nevent:change\ndata:[{}]\n\n")
        await writer.drain()
        await asyncio.sleep(2)
        writer.close()

    async def go():
        s = await asyncio.start_server(srv, "127.0.0.1", 0)
        port = s.sockets[0].getsockname()[1]
        c = sse19.Conn(0)
        try:
            await asyncio.wait_for(sse19.one(c, "127.0.0.1", port, "/x", lambda: time.time() * 1000, asyncio.Event()), 5)
        finally:
            s.close()
        return c
    c = asyncio.run(go())
    assert c.err and c.err.startswith("KeyError"), c.err
    eq((summarize19.sse_side(c.err), c.t_snap is not None, c.t_close is not None), ("client", True, True))
    cs = [sse19.Conn(i) for i in range(3)]
    cs[2].err = "eof"
    sse19.task_errors(cs, [None, TypeError("bad"), ValueError("late")])
    eq((cs[0].err, cs[1].err, cs[2].err), (None, "task TypeError: bad", "eof"), "태스크 예외 — 이미 적힌 사유는 덮지 않는다")
    eq(summarize19.sse_side(cs[1].err), "client")


@test
def m6_pc_mem_only_in_k6_window():
    """codex 6: PC 메모리 하한은 k6-window 안 표본에만."""
    def first(v):
        def tw(d):
            p = d / "timeline-client.jsonl"
            ls = p.read_text().splitlines()
            o = json.loads(ls[0])
            o["mem_avail_kb"] = v
            ls[0] = json.dumps(o)
            p.write_text("\n".join(ls) + "\n")
        return tw

    def inwin(d):
        p = d / "timeline-client.jsonl"
        p.write_text(p.read_text() + json.dumps({"t": _iso(T0 + 7000), "k6_pcpu": 300, "mem_avail_kb": 1}) + "\n")
    with tempfile.TemporaryDirectory() as tmp:
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/a", tweak=first(1)))     # T0 − 100초 — 부하 창 밖
        eq(status, "ok", out.get("reasons"))
        _, status = summarize19.rep_summary(make_rep(f"{tmp}/b", tweak=inwin))
        eq(status, "invalid:pc-mem-low")


def _seat5(i, avail=True):
    return {"seatId": i, "section": "A", "rowNo": 1 + (i - 1) // 100, "seatNo": 1 + (i - 1) % 100, "available": avail}


@test
def m7_decode_shape_has_five_fields_in_order():
    """codex 7: 표본 형태 = 1단계 계약 §2 — 필드 정확히 5개(seatId · section · rowNo · seatNo · available) · 형식 · seatId 오름차순."""
    se = decode19.shape_error
    eq(plan19.SEAT_MAP_FIELDS, ("seatId", "section", "rowNo", "seatNo", "available"))
    assert se([{"seatId": i, "available": True} for i in range(10000)], 10000), "두 필드짜리 맵"
    eq(se([_seat5(i) for i in range(1, 10001)], 10000), None)
    assert se([_seat5(2), _seat5(1)], 2), "seatId 내림차순"
    assert se([dict(_seat5(1), section=1)], 1), "section이 문자열이 아님"
    assert se([dict(_seat5(1), rowNo=True)], 1), "rowNo가 bool"
    assert se([dict(_seat5(1), extra=0)], 1), "필드 6개"
    assert se([{k: v for k, v in _seat5(1).items() if k != "seatNo"}], 1), "필드 4개"


@test
def m8_client_sum_is_named_approx():
    """codex 8: 전송 p99와 해제 · 파싱 p99를 따로 보고 · 합은 '각 분위수의 합(상한 근사)' — '합산 분위수'(client_p99)로 부르지 않는다."""
    view = [1.0] * 99 + [100.0]
    dec = [100.0] + [1.0] * 99
    assert stale19.pct(view, 99) + stale19.pct(dec, 99) != stale19.pct([a + b for a, b in zip(view, dec)], 99), "codex 반례 — 각 p99의 합 ≠ 합의 p99"
    with tempfile.TemporaryDirectory() as tmp:
        out, status = summarize19.rep_summary(make_rep(tmp))
        r = out["resource"]
        eq(("client_p99" in r, "client_p50" in r), (False, False))
        eq((r["view_p99"], r["decode_p99"], r["client_p99_sum"], r["client_p50_sum"]), (40.0, 22.0, 62.0, 28.0))
        eq(out["client_ms"], {"p50_sum": 28.0, "p99_sum": 62.0, "note": summarize19.CLIENT_SUM_NOTE})
    assert "client_p99" not in summarize19.RES_KEYS and "client_p99_sum" in summarize19.RES_KEYS and "decode_p99" in summarize19.RES_KEYS
    txt = (HERE.parent / "INTERFACE.md").read_text()
    assert "상한 근사" in txt and "client_p99_sum" in txt and "`client_ms{p50, p99}`" not in txt


@test
def qa36_partial_top_fail_is_flagged_not_dropped():
    """Q/A 36: 필요 자원 = 3회 모두 통과한 가장 작은 계단(Q/A 29) · 일부 회차만 최대 계단 어김 = '최대 계단 어김 — 단조 아님' 표지 · 그 방식이 best면 needs-human ·
    모든 회차가 최대 계단에서 어긴 방식만 max-fail(후보 제외)."""
    with tempfile.TemporaryDirectory() as tmp:
        for rep in (1, 2, 3):
            put(tmp, "ttl1-bytes-gzip", 1, rep, ["ok"], passed=True)
            put(tmp, "ttl1-bytes-gzip", 10, rep, ["ok"], passed=rep != 2)      # rep 2만 최대 계단 어김
            put(tmp, "ttl5-bytes-gzip", 1, rep, ["ok"], passed=True)
            put(tmp, "ttl5-bytes-gzip", 10, rep, ["ok"], passed=False)          # 모든 회차가 최대 계단 어김
        t = summarize19.resource_table(tmp)
        r = t["ttl1-bytes-gzip"]
        eq((r["ct_status"], r["needed"], r["c_t"], r["top_fail_reps"], r["nonmonotonic_reps"]), ("ok", 1, 1, [2], [2]))
        near(r["d_est_cores"], 40000 / 300)
        eq(r["max_step_flag"], "최대 계단 어김 — 단조 아님(rep [2])")
        r5 = t["ttl5-bytes-gzip"]
        eq((r5["ct_status"], r5["c_t"], r5["d_est_cores"], r5["top_fail_reps"]), ("max-fail", None, None, [1, 2, 3]))
        lines = summarize19.table_text({"table": t, "ladder": L5, "decision": summarize19.decide_resource(t)})
        line = next(x for x in lines if x.startswith("| ttl1-bytes-gzip |"))
        assert "최대 계단 어김 — 단조 아님" in line, line
        assert "최대 계단 실패" in next(x for x in lines if x.startswith("| ttl5-bytes-gzip |"))
        tt = table_of(none_gzip=(8, 0.30), ttl1_bytes_gzip=(1, 0.30))
        tt["ttl1-bytes-gzip"].update(r)
        tt["ttl1-bytes-gzip"]["at_max"] = {"false_hold": 0.30}
        d = summarize19.decide_resource(tt)
        eq((d["rule"], d["best"], d["flagged_best"]), ("needs-human", None, "ttl1-bytes-gzip"))
        txt = "\n".join(summarize19.table_text({"table": tt, "ladder": L5, "decision": d}))
        assert "사람 확인" in txt, txt
        tt["ttl1-bytes-gzip"].update(r5)
        eq(summarize19.decide_resource(tt)["rejected"]["ttl1-bytes-gzip"], "max-step-fail(최대 계단 실패 — D 추정 불가)")
        d = summarize19.decide_resource(table_of(none_gzip=(8, 0.30), ttl1_bytes_gzip=(1, 0.30), ttl5_bytes_gzip=(2, 0.30)))
        eq((d["rule"], d["best"]), ("least-d-cores", "ttl1-bytes-gzip"), "표지 없는 방식은 그대로")


def _pc_lines(t_from, t_to, other=0.5, k6=300, step=5000, ncpu=24, stat=True, sse=None, ticks=True):
    """timeline-client.jsonl 줄(PC 표본 — Q/A 44): /proc/stat 첫 cpu 줄(ncpu 코어 · 100 jiffies/s) · ncpu · k6_pcpu(%) — 표본 사이 PC 바쁨 = k6/100 + sse + other 코어.
    ticks = True(기본)면 k6 · sse19 누적 CPU(utime + stime jiffies — k6_ticks · sse_ticks)와 시작 시각(k6_start · sse_start)도 적는다(재점검 PC 1 — 누적 CPU가 없으면 k6 창 안 구간은 결측). stat = False면 /proc/stat 칸 없음(164i까지의 형식)."""
    out, busy, idle, kt, st = [], 0, 0, 0, 0
    per = step // 10   # 표본 간격 동안 코어 하나의 jiffies
    for t in range(t_from, t_to, step):
        on = k6 / 100 + (sse or 0) + other
        busy += round(on * per)
        idle += round((ncpu - on) * per)
        kt += round(k6 / 100 * per)
        st += round((sse or 0) * per)
        o = {"t": _iso(t), "k6_pcpu": k6, "k6_rss_kb": 1, "load": "1 1 1", "mem_avail_kb": 20_000_000}
        if stat:
            o.update(stat=f"cpu  {busy} 0 0 {idle} 0 0 0 0 0 0", ncpu=ncpu)
        if ticks:
            o.update(k6_ticks=kt, k6_start=7, sse_ticks=st if sse is not None else None, sse_start=9 if sse is not None else None)   # 시작 시각 칸(재점검 PC 5 · 2-5)
        out.append(json.dumps(o))
    return "\n".join(out) + "\n"


@test
def qa44_pc_other_cpu_is_env_invalid():
    """Q/A 44: PC 표본(5초)이 /proc/stat 첫 cpu 줄 · 코어 수를 함께 기록 · 판정 구간(host_check와 같은 창) 표본 사이 PC 바쁨 코어 − 측정 프로세스(k6 · sse19) 코어의
    평균 > PC_OTHER_CPU_MAX(4코어) = 환경 무효 pc-busy(계단 어김과 무관 — 과부하 허용 대상 아님) · 표본 성김 = pc-sample-sparse · /proc/stat 칸 없음 = pc-stat-missing(하네스)."""
    eq(plan19.PC_OTHER_CPU_MAX, 4.0)
    pc = lambda **kw: lambda d: (d / "timeline-client.jsonl").write_text(_pc_lines(T0 - 100_000, T0 + 100_000, **kw))  # noqa: E731
    with tempfile.TemporaryDirectory() as tmp:
        # (a) 조용한 PC — 측정 밖 0.5코어
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/a"))
        eq(status, "ok", out.get("reasons"))
        w = out["pc"]["windows"][0]
        # 측정 밖은 경계 구간 보수 계산(재점검 PC 3) — 머리 구간(창 안 0.3초) · 꼬리 구간(창 안 4.7초)의 측정 밖 0.5 × 5 = 2.5코어·초씩을 창 안으로:
        # (2.5 + 0.5 × 10 + 2.5) ÷ 15 = 0.667코어(고르게 0.5코어인 조용한 PC — 상한 4코어 아래)
        near(w["other_cpu_mean"], 10 / 15, tol=1e-6)
        near(w["busy_mean"], 3.5, tol=1e-6)
        near(w["k6_mean"], 3.0, tol=1e-6)
        eq((w["n"], w["n_missing"], w["max_gap_ms"], out["pc"]["limit"]), (4, 0, 0, 4.0))   # 창 [T0 + 4.7초, + 19.7초] — 창과 겹치는 구간 0 ~ 5 · 5 ~ 10 · 10 ~ 15 · 15 ~ 20초(경계 구간 — 재점검 PC 2 · 3)
        near(out["pc"]["other_cpu_mean"], 10 / 15, tol=1e-6)
        # (b) 측정 밖 5코어 · 계단 어김(과부하) — 과부하 허용 대상이 아니다
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/b", tweak=lambda d: (_slow(d), pc(other=5.0)(d))))
        eq(status, "invalid:pc-busy", out.get("reasons"))
        eq(summarize19.kind_of(status), "env")
        assert "pc-busy" not in out.get("overload_tolerated", []), out.get("overload_tolerated")
        near(out["pc"]["windows"][0]["other_cpu_mean"], (7.2 + 50 + 25) / 15, tol=1e-6)   # 머리 구간 25코어·초는 창 안 0.3초 × 24코어 = 7.2로 잘림(물리 상한)
        _, status = summarize19.rep_summary(make_rep(f"{tmp}/b2", tweak=pc(other=4.0)))
        eq(status, "invalid:pc-busy", "계단 통과 회차도")
        # 고르게 3.6코어 = (7.2 + 36 + 18) ÷ 15 = 4.08 — 경계 구간 보수 계산(재점검 PC 3)이 상한 근처 회차를 재측정 쪽으로 돌린다
        _, status = summarize19.rep_summary(make_rep(f"{tmp}/b3", tweak=pc(other=3.6)))
        eq(status, "invalid:pc-busy", "경계 보수 계산")
        _, status = summarize19.rep_summary(make_rep(f"{tmp}/b4", tweak=pc(other=3.4)))   # (7.2 + 34 + 17) ÷ 15 = 3.88
        eq(status, "ok", "상한 아래")
        # (c) /proc/stat 칸 없음(164i까지의 형식) = 하네스 무효
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/c", tweak=pc(stat=False)))
        eq(status, "invalid:pc-stat-missing", out.get("reasons"))
        eq(summarize19.kind_of(status), "harness")

        # (d) 성김 — 판정 구간 안 표본(T0 + 5 · 10 · 15초)의 /proc/stat 칸이 빠짐
        def sparse(d):
            p = d / "timeline-client.jsonl"
            p.write_text("\n".join(json.dumps({k: v for k, v in o.items() if not (T0 + 4000 <= summarize19._pc_ms(o["t"]) <= T0 + 16000 and k == "stat")})
                                   for o in map(json.loads, p.read_text().splitlines())) + "\n")
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/d", tweak=sparse))
        eq(status, "invalid:pc-sample-sparse", out.get("reasons"))
        eq(out["pc"]["windows"][0]["n"], 0)
        # k6가 돌아야 하는 창 안에서 k6 CPU를 못 읽은 표본은 측정 밖 몫을 모른다(0으로 빼지 않는다) → 성김
        out, _ = summarize19.rep_summary(make_rep(f"{tmp}/e", tweak=lambda d: (pc()(d), _null_k6(d))))
        eq((out["pc"]["windows"][0]["n"], out["pc"]["windows"][0]["other_cpu_mean"]), (0, None))
        assert "pc-sample-sparse" in out["reasons"] and "pc-busy" not in out["reasons"], out["reasons"]
    # sse: 누적 CPU(k6_ticks · sse_ticks)로 쓰기 창 · 열기 창 모두 판정 — sse19 연결 프로세스 몫도 측정이다
    pcs = lambda **kw: lambda d: (d / "timeline-client.jsonl").write_text(_pc_lines(T0 - 100_000, T0 + 100_000, ticks=True, **kw))  # noqa: E731
    with tempfile.TemporaryDirectory() as tmp:
        out, status = summarize19.rep_summary(make_sse(f"{tmp}/a", [{"c": 0}, {"c": 1}, {"c": 2}], tweak=pcs(k6=200, sse=2.0, other=0.5)))
        eq(status, "ok", out.get("reasons"))
        eq(len(out["pc"]["windows"]), 2, "쓰기 창 + 열기 창")
        # 측정 밖 0.5코어 고르게 — 경계 구간 보수 계산(재점검 PC 3): 쓰기 창 [T0 − 1초, + 10초]의 머리 구간(창 안 1초) 2.5코어·초를 창 안으로 = 7.5 ÷ 11 ·
        # 열기 창 [T0 − 20초, + 3초]의 꼬리 구간(창 안 3초) = 12.5 ÷ 23
        for w, want in zip(out["pc"]["windows"], (7.5 / 11, 12.5 / 23)):
            near(w["other_cpu_mean"], want, tol=1e-6)
            near(w["sse_mean"], 2.0, tol=1e-6)
        _, status = summarize19.rep_summary(make_sse(f"{tmp}/b", [{"c": 0}, {"c": 1}, {"c": 2}], tweak=pcs(k6=200, sse=0.0, other=4.5)))
        eq(status, "invalid:pc-busy")
    src = (HERE / "run19.sh").read_text()
    fn = src[src.index("k6pid_line19() {"):]
    fn = fn[:fn.index("\n}\n")]
    assert "/proc/stat" in fn and "sse_ticks" in fn and "k6_ticks" in fn, fn
    for bad in ("kill -", "pkill", "renice", "docker"):
        assert bad not in fn.replace("kill -0", ""), bad


def _pc_seq(times, other, k6=0.0, sse=None, ncpu=24, k6_start=7, sse_start=9):
    """pc_check 직접 입력(재점검 PC 1 ~ 5): 표본 시각 times(ms) · 구간(앞 표본 ~ 이 표본)마다 코어 수 other · k6 · sse(수 하나 또는 구간마다 목록 — 길이 len(times) − 1).
    PC는 100 jiffies/s · 누적 틱은 0에서 시작 · 시작 시각 칸(k6_start · sse_start)은 고정. sse = None이면 sse_ticks null. ncpu = 수 또는 표본마다 목록."""
    def at(v, i):
        return v[i] if isinstance(v, list) else v
    out, busy, idle, kt, st = [], 0, 0, 0, 0
    for i, t in enumerate(times):
        nc = at(ncpu, i)
        if i:
            per = (t - times[i - 1]) / 10   # 구간 동안 코어 하나의 jiffies
            on = at(other, i - 1) + at(k6, i - 1) + (at(sse, i - 1) or 0)
            busy += round(on * per)
            idle += round((nc - on) * per)
            kt += round(at(k6, i - 1) * per)
            st += round((at(sse, i - 1) or 0) * per)
        out.append({"t": _iso(t), "k6_pcpu": 1, "mem_avail_kb": 1, "stat": f"cpu  {busy} 0 0 {idle} 0 0 0 0 0 0", "ncpu": nc,
                    "k6_ticks": kt, "k6_start": k6_start, "sse_ticks": st if sse is not None else None, "sse_start": sse_start if sse is not None else None})
    return out


@test
def pc5_unreliable_deltas_are_missing():
    """재점검 PC 1 ~ 5 · 재점검 PC 2(Q/A 44): 차분을 믿을 수 없는 구간(앞 · 뒤 누적 CPU 결손(그 프로세스가 살아 있어야 하는 구간) · 되감김 · PID 시작 시각 다름 ·
    ncpu 다름)이 판정 창과 겹치면 0으로 계산하지도 평균에서 빼고 통과시키지도 않는다 = pc-sample-sparse(하네스 무효 · 재측정).
    평균 = 시간 가중(측정 밖 코어·초 합 ÷ 덮은 초 합)."""
    J = {"pc_other_cpu_max": 2.0, "pc_sample_max_gap_s": 15}
    life = (-10 ** 9, 10 ** 9)   # 판정 내내 살아 있어야 함
    pcc = lambda c, wins, k6w=life, ssew=None: summarize19.pc_check(c, wins, k6w, J, ssew)  # noqa: E731 — ssew None = sse19 없는 단계
    # 1 · 앞 결손: sse 1코어(5초 500틱) · 측정 밖 3코어 · t=10초 sse_ticks만 결손 · t=15초 누적 5,000 — 과거 몫을 빼지 않는다
    c = _pc_seq([0, 5000, 10000, 15000, 20000], other=3.0, sse=1.0)
    c[2]["sse_ticks"] = None
    c[3]["sse_ticks"] = 5000
    for x in c[4:]:
        x["sse_ticks"] += 5000 - 1500
    res, reasons = pcc(c, [(0, 20000)], ssew=life)
    w = res["windows"][0]
    eq((reasons, w["n"], w.get("n_missing")), (["pc-sample-sparse"], 2, 2), w)   # 과거 몫을 빼서 0으로 만들지도(앞 결손) · 결측을 빼고 통과시키지도 않는다
    near(w["other_cpu_mean"], 3.0, tol=1e-6)
    # 2 · 현재 결손: sse 4코어 · 측정 밖 0.5코어 · 뒤 표본 sse_ticks 결손 → 0으로 빼지 않는다(조용한 PC가 pc-busy가 되지 않는다) · 결측 = 성김
    c = _pc_seq([0, 5000, 10000], other=0.5, sse=4.0)
    c[2]["sse_ticks"] = None
    res, reasons = pcc(c, [(0, 10000)], ssew=life)
    w = res["windows"][0]
    eq((reasons, w["n"], w.get("n_missing")), (["pc-sample-sparse"], 1, 1), w)
    near(w["other_cpu_mean"], 0.5, tol=1e-6)
    # 4 · 불규칙 간격 5 · 5 · 14초(측정 밖 0 · 0 · 5코어) — 시간 가중 70 ÷ 24 ≈ 2.92코어 > 2
    c = _pc_seq([0, 5000, 10000, 24000], other=[0.0, 0.0, 5.0])
    res, reasons = pcc(c, [(0, 24000)])
    eq(reasons, ["pc-busy"], res)
    near(res["windows"][0]["other_cpu_mean"], 70 / 24, tol=1e-6)
    # 5 · ncpu 24 → 12 · PID 시작 시각 다름(재사용) · 되감김 · 측정 밖 몫 음수(−0.25코어 아래) — 그 구간 결측 = 성김
    for name, mut in (("ncpu", lambda c: c[2].update(ncpu=12)),
                      ("pid-start", lambda c: c[2].update(k6_start=8, k6_ticks=c[1]["k6_ticks"] + 250)),   # 같은 PID · 다른 프로세스(누적값이 우연히 더 큼)
                      ("rewind", lambda c: c[2].update(k6_ticks=c[1]["k6_ticks"] - 1)),
                      ("negative", lambda c: c[2].update(k6_ticks=c[2]["k6_ticks"] + 2000))):   # k6 6코어 > PC 바쁨 2.5코어 — 측정 밖 몫 음수
        c = _pc_seq([0, 5000, 10000], other=0.5, k6=2.0)
        mut(c)
        res, reasons = pcc(c, [(0, 10000)])
        w = res["windows"][0]
        eq((reasons, w["n"], w.get("n_missing")), (["pc-sample-sparse"], 1, 1), (name, w))
    # 결측이 쌓여 덮이지 않은 시간 > 15초 = pc-sample-sparse(하네스)
    c = _pc_seq([0, 5000, 10000, 15000, 20000, 25000], other=0.5, k6=2.0)
    for x in c[1:4]:
        x["k6_ticks"] = None
    res, reasons = pcc(c, [(0, 25000)])
    eq((reasons, res["windows"][0]["max_gap_ms"]), (["pc-sample-sparse"], 20000), res)
    # 아직 안 떴거나 끝난 뒤가 분명한 구간만 0 — 수명(PID 파일이 있을 수 있는 시각) [12초, 100초]: 0 ~ 10초 둘 다 null = 0 ·
    # 10 ~ 15초 앞 null(10초 + 1초 해상도 < 12초 시작) · 뒤 값 = 시작 뒤 전부
    c = _pc_seq([0, 5000, 10000, 15000, 20000], other=0.5, k6=[0.0, 0.0, 1.2, 2.0])
    for x in c[:3]:
        x["k6_ticks"] = None
    res, reasons = pcc(c, [(0, 20000)], k6w=(12000, 100_000), ssew=None)
    w = res["windows"][0]
    eq((reasons, w["n"], w.get("n_missing")), ([], 4, 0), w)
    near(w["other_cpu_mean"], 0.5, tol=1e-6)
    # 같은 입력에서 수명이 0초부터면(앞 표본 때 살아 있어야 함) 앞 null 구간 3개 모두 결측 = 성김
    res, reasons = pcc(c, [(0, 20000)], k6w=(0, 100_000), ssew=None)
    eq((reasons, res["windows"][0]["n"], res["windows"][0].get("n_missing")), (["pc-sample-sparse"], 1, 3), res)


@test
def pc6_missing_in_window_is_sparse():
    """재점검 PC 2(Q/A 44): ① 판정 창과 겹치는 믿을 수 없는 구간이 하나라도 있으면 pc-sample-sparse — 결측 구간 안에 몰린 측정 밖 부하를 놓치지 않는다
    ② 창 경계에 걸친 구간은 측정 밖 코어·초 전부를 창 안으로(물리 상한 창 안 초 × ncpu — 재점검 PC 3 · pc7) ③ 시작 시각이 양쪽 다 없고 살아 있을 수 있으면 믿을 수 없음 ④ 측정 밖 몫 작은 음수(−0.25코어 이상)는 0 ·
    그 아래는 믿을 수 없음 ⑤ 측정 프로세스가 창 경계에 걸친 구간 안에서 뜨거나 끝나 그 구간 차분만 모르면 그 구간의 창 안 시간은 덮이지 않은 시간(간격 규칙)."""
    J = {"pc_other_cpu_max": 2.0, "pc_sample_max_gap_s": 15}
    life = (-10 ** 9, 10 ** 9)
    pcc = lambda c, wins, k6w=life: summarize19.pc_check(c, wins, k6w, J, None)  # noqa: E731
    # ① 재점검 2 재현: 20초 창 · 표본 0 · 5 · 10 · 15 · 20초 · 10초 표본 k6_ticks 결손 · 그 10초(5 ~ 15초) 측정 밖 5코어 — 창 평균 2.5코어
    c = _pc_seq([0, 5000, 10000, 15000, 20000], other=[0.1, 5.0, 5.0, 0.1], k6=1.0)   # 창 평균 2.55코어
    c[2]["k6_ticks"] = None
    res, reasons = pcc(c, [(0, 20000)])
    eq(reasons, ["pc-sample-sparse"], res)
    eq(res["windows"][0]["n_missing"], 2, res)
    # ② 창 [0, 10초] · 표본 −4 · 1 · 6 · 11초 — 꼬리 구간 6 ~ 11초(측정 밖 3.2코어 × 5초 = 16코어·초)를 전부 창 안으로 = 16 ÷ 10 = 1.6코어(덮지 못한 시간 0)
    c = _pc_seq([-4000, 1000, 6000, 11000], other=[0.0, 0.0, 3.2])
    res, reasons = pcc(c, [(0, 10000)])
    w = res["windows"][0]
    eq((reasons, w["n"], w["max_gap_ms"]), ([], 3, 0), w)
    near(w["other_cpu_mean"], 1.6, tol=1e-3)
    c = _pc_seq([-4000, 1000, 6000, 11000], other=[0.0, 0.0, 4.8])   # 4.8 × 5 ÷ 10 = 2.4 > 2(비례 계산이면 4.8 × 4 ÷ 10 = 1.92로 통과)
    res, reasons = pcc(c, [(0, 10000)])
    eq(reasons, ["pc-busy"], res)
    near(res["windows"][0]["other_cpu_mean"], 2.4, tol=1e-3)
    c = _pc_seq([-4000, 1000, 6000, 11000], other=[3.0, 0.0, 0.0])   # 머리 구간 −4 ~ 1초 3 × 5 = 15코어·초 ≤ 창 안 1초 × 24 → 15 ÷ 10 = 1.5
    res, reasons = pcc(c, [(0, 10000)])
    eq(reasons, [], res)
    near(res["windows"][0]["other_cpu_mean"], 1.5, tol=1e-3)
    # ③ 시작 시각 칸이 양쪽 다 없음 · 살아 있을 수 있음 = 믿을 수 없음 · 수명 밖이면 차분
    c = _pc_seq([0, 5000, 10000], other=0.5, k6=2.0, k6_start=None)
    res, reasons = pcc(c, [(0, 10000)])
    eq((reasons, res["windows"][0]["n_missing"]), (["pc-sample-sparse"], 2), res)
    res, reasons = pcc(c, [(0, 10000)], k6w=(50_000, 60_000))
    eq(reasons, [], res)
    near(res["windows"][0]["other_cpu_mean"], 0.5, tol=1e-6)
    # ④ 측정 밖 몫 음수: −0.2코어(k6 차분을 0.7코어 × 5초 = 350틱 늘림) = 0으로 자르고 넣는다 · −3.5코어 = 믿을 수 없음(성김)
    c = _pc_seq([0, 5000, 10000], other=0.5, k6=2.0)
    c[2]["k6_ticks"] += 350
    res, reasons = pcc(c, [(0, 10000)])
    w = res["windows"][0]
    eq((reasons, w["n"], w["n_missing"]), ([], 2, 0), w)
    near(w["other_cpu_mean"], 0.25, tol=1e-3)
    c = _pc_seq([0, 5000, 10000], other=0.5, k6=2.0)
    c[2]["k6_ticks"] += 2000
    res, reasons = pcc(c, [(0, 10000)])
    eq(reasons, ["pc-sample-sparse"], res)
    # ⑤ 창 [0, 10초] · 표본 −2 · 3 · 8 · 13초 · k6가 9초에 끝남(수명 끝) — 13초 표본 k6_ticks 없음: 꼬리 구간(8 ~ 13초)의 창 안 2초는 덮이지 않은 시간
    c = _pc_seq([-2000, 3000, 8000, 13000], other=0.5, k6=1.0)
    c[3]["k6_ticks"] = None
    res, reasons = pcc(c, [(0, 10000)], k6w=(-10 ** 9, 9000))
    w = res["windows"][0]
    eq((reasons, w["n"], w["max_gap_ms"]), ([], 2, 2000), w)
    near(w["other_cpu_mean"], 5 / 8, tol=1e-6)   # 머리 구간(−2 ~ 3초) 0.5 × 5 = 2.5코어·초를 창 안 3초로(재점검 PC 3) + 3 ~ 8초 2.5 → 5 ÷ 8
    res, reasons = pcc(c, [(0, 10000)])   # 같은 결손인데 k6가 계속 살아 있어야 함 = 믿을 수 없음
    eq(reasons, ["pc-sample-sparse"], res)
    c = _pc_seq([-2000, 3000, 8000, 13000], other=0.5, k6=1.0)
    c[2]["k6_ticks"] = None   # 창 안 구간(3 ~ 8초)과 꼬리 구간 모두 모름 = 성김
    res, reasons = pcc(c, [(0, 10000)], k6w=(-10 ** 9, 9000))
    eq(reasons, ["pc-sample-sparse"], res)
    # 표본 간격 자체가 PC_SAMPLE_MAX_GAP_S를 넘는 구간(창 안 부하를 고르게 펴 버린다) = 성김
    c = _pc_seq([0, 20000], other=0.5)
    res, reasons = pcc(c, [(2000, 18000)])
    eq((reasons, res["windows"][0]["max_gap_ms"]), (["pc-sample-sparse"], 20000), res)


@test
def pc7_edge_interval_is_conservative():
    """재점검 PC 3 새 결함 2(Q/A 44): 창 경계에 걸친 구간은 그 구간의 측정 밖 코어·초 전부가 창 안에 있었다고 본다 — 창 안 몫 = min(구간 측정 밖 코어·초,
    창 안 초 × ncpu) · 평균 분모 = 창 안 시간. 구간 안 부하가 창 안쪽에 몰려도 놓치지 않는다(의심되면 pc-busy — 재측정 쪽)."""
    J = {"pc_other_cpu_max": 2.0, "pc_sample_max_gap_s": 15}
    life = (-10 ** 9, 10 ** 9)
    ts = [-3000, 2000, 7000, 12000, 17000, 22000]
    # 20초 창 · k6 1코어 · 측정 밖이 창 첫 2초만 23코어(머리 구간 −3 ~ 2초 평균 23 × 2 ÷ 5 = 9.2코어) — 실제 창 평균 23 × 2 ÷ 20 = 2.3코어
    # (비례 계산이면 9.2 × 2 ÷ 20 = 0.92코어로 통과했다)
    c = _pc_seq(ts, other=[9.2, 0.0, 0.0, 0.0, 0.0], k6=1.0)
    res, reasons = summarize19.pc_check(c, [(0, 20000)], life, J, None)
    w = res["windows"][0]
    eq((reasons, w["n"], w["max_gap_ms"]), (["pc-busy"], 5, 0), w)
    near(w["other_cpu_mean"], 2.3, tol=1e-3)   # min(9.2 × 5, 2 × 24) = 46코어·초 ÷ 20초
    # 물리 상한: 머리 구간 창 안 0.5초 · 측정 밖 23코어 × 5초 → 창 안 몫은 0.5 × 24 = 12코어·초까지만
    c = _pc_seq([-4500, 500, 5500, 10500, 15500, 20500], other=[23.0, 0.0, 0.0, 0.0, 0.0], k6=1.0)
    res, _ = summarize19.pc_check(c, [(0, 20000)], life, J, None)
    near(res["windows"][0]["other_cpu_mean"], 12 / 20, tol=1e-3)
    # 조용한 회차(측정 밖 0.5코어 고르게) — 경계 구간 두 개의 몫(각 0.5 × 5 = 2.5코어·초)이 창 안 2초 · 3초에 몰린다: (2.5 + 7.5 + 2.5) ÷ 20 = 0.625코어 = 통과
    c = _pc_seq(ts, other=0.5, k6=1.0)
    res, reasons = summarize19.pc_check(c, [(0, 20000)], life, J, None)
    eq(reasons, [], res)
    near(res["windows"][0]["other_cpu_mean"], 0.625, tol=1e-3)


@test
def pc5_proc_ticks_records_start_time():
    """재점검 PC 5: proc_ticks19가 누적 CPU와 함께 프로세스 시작 시각(/proc/<pid>/stat 22번째 칸 — 이름 괄호 뒤로 센다)을 적고 k6pid_line19가 k6_start · sse_start로 남긴다
    (PID 재사용 판별 — 표본기는 읽기만). 이름에 ') '가 든 프로세스도 같은 칸."""
    src = (HERE / "run19.sh").read_text()
    fns = ""
    for name in ("proc_ticks19() {", "k6pid_line19() {"):
        s = src.index(name)
        fns += src[s:src.index("\n}\n", s) + 3]
    with tempfile.TemporaryDirectory() as tmp:
        b = Path(tmp) / "a) b"
        b.mkdir()
        shutil.copy("/bin/sleep", b / "x) y")
        script = (f'client_line14() {{ echo "{{\\"t\\":\\"x\\",\\"k6_pcpu\\":1}}"; }}\n' + fns +
                  f'"{b}/x) y" 30 & P=$!\necho $P > {tmp}/k6.pid\nsleep 0.2\ncat /proc/$P/stat\nproc_ticks19 {tmp}/k6.pid\n'
                  f'SSE_PIDF={tmp}/k6.pid k6pid_line19 {tmp}/k6.pid\nproc_ticks19 {tmp}/none.pid\nkill $P\n')
        out = sh_run(script, timeout=60).stdout.splitlines()
    raw = out[0]
    assert "(x) y)" in raw, raw   # 이름에 ') '가 든 프로세스
    ticks, start = out[1].split()
    eq(int(start), int(raw[raw.rindex(") ") + 2:].split()[19]), "22번째 칸(이름 괄호 뒤 20번째)")
    assert ticks.isdigit() and start.isdigit(), out
    j = json.loads(out[2])
    eq((j["k6_start"], j["sse_start"], j["k6_ticks"] is not None), (int(start), int(start), True), j)
    eq(out[3], "null null")


@test
def pc6_pid_file_start_time_guards_reuse():
    """재점검 PC 2-5: 실행기는 PID 파일에 "PID 시작시각"을 적고(pidfile19 — temp + mv) 표본기는 지금 시작 시각이 다르면(그 PID가 다른 프로세스로 재사용됨)
    k6 칸(k6_pcpu · k6_rss_kb · k6_ticks · k6_start)과 proc_ticks19를 null로 둔다 — kill -0 · ps가 다른 프로세스를 보지 않게. PID만 적힌 파일은 대조 없이(이전 동작)."""
    src = (HERE / "run19.sh").read_text()
    fns = ""
    for name in ("proc_ticks19() {", "pidfile19() {", "k6pid_line19() {"):
        s = src.index(name)
        fns += src[s:src.index("\n}\n", s) + 3]
    for v in ("K6_PIDF", "SSE_PIDF"):
        assert f'pidfile19 "${v}" "$' in src, v
    with tempfile.TemporaryDirectory() as tmp:
        # ps 도중 재사용 흉내: swap 파일이 있으면 client_line14가 PID 파일을 다른 시작 시각으로 바꾼다(ps 뒤 재대조가 잡아야 함)
        script = (f'client_line14() {{ echo "$1" >> {tmp}/ps.calls; [[ -e {tmp}/swap ]] && echo "$1 1" > {tmp}/k6.pid; '
                  f'echo "{{\\"t\\":\\"x\\",\\"k6_pcpu\\":1.5,\\"k6_rss_kb\\":9}}"; }}\n' + fns +
                  f'sleep 30 & P=$!\npidfile19 {tmp}/k6.pid $P\ncat {tmp}/k6.pid\nk6pid_line19 {tmp}/k6.pid\n'
                  f'echo "$P 1" > {tmp}/k6.pid\nk6pid_line19 {tmp}/k6.pid\nproc_ticks19 {tmp}/k6.pid\n'
                  f'echo "$P" > {tmp}/k6.pid\nproc_ticks19 {tmp}/k6.pid\n'
                  f'pidfile19 {tmp}/k6.pid $P\ntouch {tmp}/swap\nk6pid_line19 {tmp}/k6.pid\nrm -f {tmp}/swap\n'
                  f'kill $P\nwc -l < {tmp}/ps.calls\nls {tmp}\n')
        out = sh_run(script, timeout=60).stdout.splitlines()
    pid, start = out[0].split()
    assert pid.isdigit() and start.isdigit(), out
    j = json.loads(out[1])
    eq((j["k6_pcpu"], j["k6_start"], isinstance(j["k6_ticks"], int)), (1.5, int(start), True), j)
    j = json.loads(out[2])   # 시작 시각이 다름 = 다른 프로세스
    eq((j["k6_pcpu"], j["k6_rss_kb"], j["k6_ticks"], j["k6_start"]), (None, None, None, None), j)
    eq(out[3], "null null")
    eq(out[4].split()[1], start, "PID만 적힌 파일 = 대조 없이")
    j = json.loads(out[5])   # ps 도중 재사용 = ps 뒤 재대조로 null
    eq((j["k6_pcpu"], j["k6_ticks"], j["k6_start"]), (None, None, None), j)
    eq(out[6], "2", "시작 시각이 다른 PID에는 ps(client_line14)를 부르지 않는다(첫 표본 · 재사용 흉내 표본만)")
    eq(out[7:], ["k6.pid", "ps.calls"], "temp 파일을 남기지 않는다")


@test
def pc7_sampler_survives_missing_pid_file():
    """smoke19-164j 회귀: run19.sh는 set -uo pipefail로 돈다. k6가 뜨기 전 첫 표본(PID 파일 없음)에서 k6pid_line19 · proc_ticks19가 설정되지 않은 변수를
    참조해 표본 루프가 죽으면 timeline-client.jsonl이 0줄이 된다 — 없으면 k6 칸이 null인 한 줄을 남기고, 나중에 PID 파일이 생겨도 같은 셸에서 줄이 계속 쌓여야 한다."""
    src = (HERE / "run19.sh").read_text()
    assert "\n" + SH_OPTS in src, "selftest SH_OPTS = run19.sh의 셸 옵션"
    fns = ""
    for name in ("proc_ticks19() {", "pidfile19() {", "k6pid_line19() {"):
        s = src.index(name)
        fns += src[s:src.index("\n}\n", s) + 3]
    with tempfile.TemporaryDirectory() as tmp:
        # start_stats19의 client 루프처럼 같은 셸에서 여러 번 부른다 — 첫 표본 뒤에 k6를 띄우고 PID 파일을 적는다(SSE_PIDF = 없는 파일 · resource 단계와 같다)
        script = (f'client_line14() {{ echo "{{\\"t\\":\\"x\\",\\"k6_pcpu\\":1.5,\\"k6_rss_kb\\":9}}"; }}\n' + fns +
                  f'SSE_PIDF={tmp}/sse.pid\n'
                  f'for i in 1 2 3; do k6pid_line19 {tmp}/k6.pid >> {tmp}/client.jsonl; '
                  f'[[ $i == 1 ]] && {{ sleep 30 & P=$!; pidfile19 {tmp}/k6.pid $P; }}; done\n'
                  f'kill $P\nproc_ticks19 {tmp}/none.pid\nproc_ticks19 ""\nunset SSE_PIDF\nk6pid_line19 {tmp}/none.pid\necho end\n')
        r = sh_run(script, timeout=60)
        lines = (Path(tmp) / "client.jsonl").read_text().splitlines() if (Path(tmp) / "client.jsonl").exists() else []
    out = r.stdout.splitlines()
    eq(len(lines), 3, f"PID 파일이 없던 첫 표본 뒤에도 줄이 쌓인다 — stderr {r.stderr.strip()!r}")
    j = [json.loads(x) for x in lines]
    eq((j[0]["k6_pcpu"], j[0]["k6_ticks"], j[0]["k6_start"], j[0]["sse_ticks"]), (None, None, None, None), "PID 파일 없음 = k6 칸 null")
    for x in j[1:]:
        eq((x["k6_pcpu"], isinstance(x["k6_ticks"], int), isinstance(x["k6_start"], int), x["sse_ticks"]), (1.5, True, True, None), x)
    eq(out[:2], ["null null", "null null"], "없는 PID 파일 · 빈 경로")
    eq((json.loads(out[2])["k6_pcpu"], json.loads(out[2])["sse_ticks"], out[3:]), (None, None, ["end"]), out)


def _null_k6(d):
    p = d / "timeline-client.jsonl"
    p.write_text("\n".join(json.dumps(dict(o, k6_pcpu=None, k6_ticks=None)) for o in map(json.loads, p.read_text().splitlines())) + "\n")


def _host_lines(t_from, t_to, other=0.2, step=2000):
    """timeline-host.jsonl 줄 — /proc/stat cpu 줄(16 CPU · 표본마다 바쁨 4코어) · docker stats 전체(측정 밖 컨테이너 llm-x-1 = other 코어)."""
    out, busy, idle = [], 0, 0
    for t in range(t_from, t_to, step):
        busy += 4 * step // 10     # 100 jiffies/s × 4코어 × 초
        idle += 12 * step // 10
        out.append(json.dumps({"t_ms": t, "stat": f"cpu  {busy} 0 0 {idle} 0 0 0 0 0 0", "ncpu": "16",
                               "ctrs": [{"Name": "seatlab-app-1", "CPUPerc": "200.00%"}, {"Name": "seatlab-db-1", "CPUPerc": "50.00%"},
                                        {"Name": "seatlab-redis-1", "CPUPerc": "1.00%"}, {"Name": "llm-x-1", "CPUPerc": f"{other * 100:.2f}%"}]}))
    return "\n".join(out) + "\n"


@test
def qa37_host_other_cpu_is_env_invalid():
    """Q/A 37: 회차 중 .164 호스트 전체 CPU(/proc/stat 차분)와 측정 밖 컨테이너 CPU(docker stats 전체 — 읽기만)를 기록 ·
    측정 밖 컨테이너 CPU 판정 구간 평균 > HOST_OTHER_CPU_MAX(1코어) = 환경 무효 host-busy · 표본 결손 = stats-sparse와 같은 규칙(host-sample-sparse)."""
    eq(plan19.HOST_OTHER_CPU_MAX, 1.0)
    with tempfile.TemporaryDirectory() as tmp:
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/a"))
        eq(status, "ok", out.get("reasons"))
        hw = out["host"]["windows"][0]
        near(hw["other_cpu_mean"], 0.2, tol=1e-9)
        near(hw["host_busy_mean"], 4.0, tol=1e-6)
        near(hw["host_minus_project_mean"], 4.0 - 2.51, tol=1e-6)
        _, status = summarize19.rep_summary(make_rep(f"{tmp}/b", tweak=lambda d: (d / "timeline-host.jsonl").write_text(_host_lines(T0 - 100_000, T0 + 100_000, other=1.5))))
        eq(status, "invalid:host-busy")
        eq(summarize19.kind_of(status), "env")
        _, status = summarize19.rep_summary(make_rep(f"{tmp}/c", tweak=lambda d: (d / "timeline-host.jsonl").unlink()))
        eq(status, "invalid:host-stats-missing")

        def gap(d):   # 판정 구간 안 11초 비움
            p = d / "timeline-host.jsonl"
            p.write_text("\n".join(x for x in p.read_text().splitlines() if not (T0 + 6000 <= json.loads(x)["t_ms"] <= T0 + 17000)) + "\n")
        _, status = summarize19.rep_summary(make_rep(f"{tmp}/d", tweak=gap))
        eq(status, "invalid:host-sample-sparse")
        eq(summarize19.kind_of(status), "harness")
    src = (HERE / "run19.sh").read_text()
    fn = src[src.index("host_line19() {"):]
    fn = fn[:fn.index("\n}\n")]
    assert "/proc/stat" in fn and "docker stats --no-stream" in fn, fn
    for bad in ("docker exec", "docker kill", "docker stop", "docker restart", "docker rm", "docker update", "docker pause"):
        assert bad not in fn, bad
    assert "timeline-host.jsonl" in src[src.index("start_stats19() {"):src.index("k6env_of() {")]


@test
def qa38_false_hold_allowance_4pp():
    eq(plan19.DECIDE_FALSE_HOLD_PP, 4.0)
    dr = summarize19.decide_resource
    d = dr(table_of(none_gzip=(10, 0.30), ttl1_bytes_gzip=(2, 0.34)))
    eq(d["best"], "ttl1-bytes-gzip", "+4%p = 상한 안(부동소수 오차로 떨어뜨리지 않는다)")
    d = dr(table_of(none_gzip=(10, 0.30), ttl1_bytes_gzip=(2, 0.35)))
    eq((d["best"], d["rejected"]["ttl1-bytes-gzip"]), ("none-gzip", "false-hold"))


@test
def f1_no_stale_t500_text():
    """Opus F1: INTERFACE · 하네스 주석의 T 500 · 350MB/s · Q/A 30 표기를 400 · 280MB/s · Q/A 34로(이력 문장은 '→ Q/A 34로 400')."""
    files = [HERE.parent / "INTERFACE.md"] + [p for p in sorted(HERE.glob("*")) if p.suffix in (".py", ".sh") and p.name != "selftest19.py"] \
        + [HERE.parent / "scenarios" / "map19.js"]
    for p in files:
        for n, line in enumerate(p.read_text().splitlines(), 1):
            assert "350MB/s" not in line, (p.name, n, line)
            if "500/s" in line or "T 500" in line:
                assert "Q/A 34로 400" in line, (p.name, n, line)


# ---- 하네스 리뷰 루프 4(P1~P7 · Q/A 41 · JIT 관측) -------------------------------------------------------------------------------------
def _camp(tmp, stage, sim_lines, cid="sim19d"):
    sim = Path(tmp) / f"sim-{stage}.txt"
    sim.write_text("\n".join(sim_lines) + "\n")
    r = subprocess.run(["bash", str(HERE / "campaign19.sh"), "--stage", stage, "--sha", "HEAD", "--simulate", "--worktree", "--results-root", f"{tmp}/res",
                        "--sim-plan", str(sim), "--id", cid], capture_output=True, text=True, timeout=1800)
    log = Path(tmp) / "res" / cid / stage / "CAMPAIGN.log"
    return r, (log.read_text() if log.exists() else "")


@test
def p1_resume_existing_defect_stops():
    """codex 1: 결함(defect:*)이 기록된 자리가 있는 캠페인을 같은 ID로 재개하면 다른 자리를 재지 않고 곧바로 exit 9 · SSE 재측정 대상에서도 결함 자리는 뺀다."""
    first = plan19.order("resource")[0]
    with tempfile.TemporaryDirectory() as tmp:
        lines = [f"resource:{first[1]}:{first[2]}/c1:1=defect:consistency"]
        r, log = _camp(tmp, "resource", lines)
        eq(r.returncode, 9, (r.stdout + r.stderr)[-600:])
        n_run = log.count(" RUN ")
        eq(n_run, 1)
        r, log = _camp(tmp, "resource", lines)
        eq((r.returncode, log.count(" RUN ")), (9, n_run), "재개 — 추가 RUN 없이 exit 9")
        assert "기존 결함" in log, log[-600:]
    with tempfile.TemporaryDirectory() as tmp:
        lines = ["sse:1:sse1000:1=defect:consistency"]
        r, log = _camp(tmp, "sse", lines)
        eq(r.returncode, 9, (r.stdout + r.stderr)[-600:])
        n_run = log.count(" RUN ")
        r, log = _camp(tmp, "sse", lines)
        eq((r.returncode, log.count(" RUN ")), (9, n_run), "SSE 재개 — 결함 자리를 다시 재지 않는다")
        assert "attempt2" not in log, log


@test
def p2_hold_rows_missing_is_harness_invalid():
    """codex 2: 고르는 사용자의 반복 ID로 m 행(선점 후보가 있었던 반복)과 h 행을 대조 — 끝난 반복의 선점 기록 누락 = 하네스 무효 hold-rows-missing ·
    과부하 회차의 끊긴 반복(h · r 둘 다 없음)은 과부하 허용 · 해제 행(r)이 있는데 h가 없으면 과부하여도 무효."""
    drop409 = lambda d: rows_edit(d, lambda rows: [x for x in rows if not (x.get("k") == "h" and x.get("s") == 409)])  # noqa: E731
    drop_h0 = lambda d: rows_edit(d, lambda rows: [x for x in rows if not (x.get("k") == "h" and x.get("it") == 0)])  # noqa: E731
    with tempfile.TemporaryDirectory() as tmp:
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/a", tweak=drop409))
        eq(status, "invalid:hold-rows-missing", out.get("reasons"))
        eq(out["pick"]["hold_rows_missing"], [2])
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/b", tweak=lambda d: (_slow(d), drop409(d))))
        eq(status, "ok", out.get("reasons"))
        assert "hold-rows-missing" in out["overload_tolerated"], out["overload_tolerated"]
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/c", tweak=lambda d: (_slow(d), drop_h0(d))))
        assert "hold-rows-missing" in status, (status, out.get("reasons"))
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/d"))
        eq((status, out["pick"]["hold_rows_missing"]), ("ok", []))


@test
def p3_ambiguous_seats_excluded_from_stale():
    """codex 3: 커밋 순서가 모호한 좌석(겹친 쓰기)은 화면 나이 늦음 판정에서도 빼고 제외 수를 보고(stale.ambiguous_seats)."""
    rows = [{"k": "h", "seat": 1, "s": 201, "t0": 90, "t1": 100}, {"k": "r", "seat": 1, "s": 204, "t0": 200, "t1": 500},
            {"k": "h", "seat": 1, "s": 201, "t0": 300, "t1": 400}, {"k": "h", "seat": 2, "s": 201, "t0": 50, "t1": 60}]
    st = stale19.stale([{"t1": 600, "sold": [1, 2]}], stale19.write_events(rows))
    eq((st["late_pairs"], st["touched_pairs"], st["ambiguous_seats"]), (0, 1, 1), "codex 재현 — 좌석 1(모호) 제외 · 좌석 2는 맞게 보임")
    st = stale19.stale([{"t1": 600, "sold": []}], stale19.write_events(rows))
    eq((st["late_pairs"], st["touched_pairs"], st["ambiguous_seats"]), (1, 1, 1), "모호 아닌 좌석은 그대로 판정")
    eq(summarize19.write_record_check(rows, {"held": [2]})["ambiguous"], 1, "DB 대조와 같은 모호 판정")


def _metric_server(routes):
    import http.server
    import threading

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            name = self.path.split("/actuator/metrics/", 1)[1].split("?", 1)[0]
            code, body = routes.get(name, (200, {"measurements": [{"statistic": "COUNT", "value": 1.0}], "availableTags": []}))
            self.send_response(code)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


@test
def p4_metric_fetch_failure_is_missing():
    """codex 4: 앱 지표 스냅숏에서 등록되지 않은 카운터(404)와 조회 실패를 구별 · 부하 뒤 조회 실패는 결측 → redis_failures None · 하네스 무효 metrics-missing."""
    d = summarize19.app_metric_delta({"seat.seatmap.redis.failures": {"COUNT": 2.0}}, {"seat.seatmap.redis.failures": None})
    eq(summarize19.redis_failures(d), None, "부하 전에 있던 카운터가 부하 뒤 없음 = 결측(0 아님)")
    eq(d["_missing"], ["seat.seatmap.redis.failures"])
    d = summarize19.app_metric_delta({"seat.seatmap.redis.failures": None}, {"seat.seatmap.redis.failures": None})
    eq((summarize19.redis_failures(d), d.get("_missing")), (0, []), "등록되지 않은 카운터(전 · 뒤 모두) = 실패 0")
    d = summarize19.app_metric_delta({}, {"seat.seatmap.redis.failures": None, "_failed": ["seat.seatmap.redis.failures"]})
    eq(summarize19.redis_failures(d), None)
    srv = _metric_server({"seat.seatmap.signal.failures": (404, {}), "seat.seatmap.redis.failures": (500, {})})
    try:
        s = summarize19.snap(f"http://127.0.0.1:{srv.server_address[1]}")
    finally:
        srv.shutdown()
    eq((s["seat.seatmap.signal.failures"], s["seat.seatmap.redis.failures"], s["_failed"]), (None, None, ["seat.seatmap.redis.failures"]))
    with tempfile.TemporaryDirectory() as tmp:
        tw = lambda d: (d / "snap-after.json").write_text(json.dumps({"seat.seatmap.redis.failures": None, "_failed": ["seat.seatmap.redis.failures"]}))  # noqa: E731
        out, status = summarize19.rep_summary(make_rep(tmp, tweak=tw))
        eq(status, "invalid:metrics-missing", out.get("reasons"))
        eq(out["resource"]["redis_failures"], None)


@test
def p5_partial_no_common_pass_needs_human():
    """Opus 1(Q/A 36 취지): 한 회차가 모든 계단을 어겨 no-common-pass인 방식(모든 회차가 최대 계단을 어긴 것은 아님)은 조용히 빼지 않는다 —
    통과한 회차들의 최소 c(T)의 D 추정이 고른 방식 이하이면 needs-human · 표에 표지."""
    dr = summarize19.decide_resource

    def partial(t, name, by_rep, fh=0.30):
        t[name].update({"needed": None, "needed_by_rep": by_rep, "top_fail_reps": [i + 1 for i, v in enumerate(by_rep) if v is None], "at_max": {"false_hold": fh},
                        **summarize19.cell_estimate("ok", None, 400.0, False, all_top_fail=False)})
        return t
    t = partial(table_of(rate=400.0, none_gzip=(8, 0.30)), "ttl1-bytes-gzip", [1, None, 1])
    d = dr(t)
    eq((d["rule"], d["best"], d["flagged_partial"]), ("needs-human", None, ["ttl1-bytes-gzip"]))
    assert "ttl1-bytes-gzip" in d["note"], d["note"]
    t = partial(table_of(rate=400.0, none_gzip=(2, 0.30)), "ttl1-bytes-gzip", [10, None, 4])
    d = dr(t)
    eq((d["rule"], d["best"]), ("least-d-cores", "none-gzip"), "통과 회차 최소 c(T) 4 × 100 > 고른 방식 200 — 표지만(판정 그대로)")
    t = partial(table_of(rate=400.0, none_gzip=(8, 0.30)), "ttl1-bytes-gzip", [1, None, 1], fh=0.40)
    eq(dr(t)["rule"], "least-d-cores", "헛선점 상한 밖이면 이길 수 없다")
    t = partial(table_of(rate=400.0), "ttl1-bytes-gzip", [1, None, 1])
    eq(dr(t)["rule"], "needs-human", "D 추정이 되는 방식이 없어도 일부 회차 통과 방식은 사람 확인")
    with tempfile.TemporaryDirectory() as tmp:
        for rep in (1, 2, 3):
            for c in ((1, 10) if rep != 2 else (1, 2, 4, 8, 10)):
                put(tmp, "ttl1-bytes-gzip", c, rep, ["ok"], passed=rep != 2)
        r = summarize19.resource_table(tmp)["ttl1-bytes-gzip"]
        eq((r["ct_status"], r["needed_by_rep"], r["top_fail_reps"]), ("no-common-pass", [1, None, 1], [2]))
        eq((r["partial_pass"]["min_c"], r["partial_pass"]["reps"]), (1, [1, 3]))
        near(r["partial_pass"]["d_est_cores"], 40000 / 300)
        line = next(x for x in summarize19.table_text({"table": {"ttl1-bytes-gzip": r}, "ladder": L5, "decision": {"rule": "incomplete", "rejected": {}}})
                    if x.startswith("| ttl1-bytes-gzip |"))
        assert "일부 회차 통과" in line, line


@test
def p6_sse_open_window_coverage():
    """Opus 2: SSE 회차의 표본 덮개 · 호스트 감시 창 = 쓰기 창 + 연결 여는 구간과 열기 전 · 뒤 메모리 창 [t_start − SSE_MEM_WIN_S, t_opened + SSE_MEM_WIN_S](따로 판정)."""
    win = plan19.SSE_MEM_WIN_S * 1000
    a, b = T0 - 10000 - win, T0 - 7000 + win   # make_sse: t_start T0 − 10000 · t_opened T0 − 7000

    def gap_db(d):   # 열기 구간 안 db 표본 12초 비움(쓰기 창 T0 − 1000 ~ 밖)
        p = d / "timeline-stats.jsonl"
        p.write_text("\n".join(x for x in p.read_text().splitlines() if not ("-db-" in x and a + 1000 <= json.loads(x)["t_ms"] <= a + 13000)) + "\n")

    def gap_host(d):
        p = d / "timeline-host.jsonl"
        p.write_text("\n".join(x for x in p.read_text().splitlines() if not (a + 1000 <= json.loads(x)["t_ms"] <= a + 13000)) + "\n")
    with tempfile.TemporaryDirectory() as tmp:
        out, status = summarize19.rep_summary(make_sse(f"{tmp}/a", [{"c": 0}, {"c": 1}, {"c": 2}], tweak=gap_db))
        eq(status, "invalid:stats-sparse", out.get("reasons"))
        eq(len(out["coverage"]["stats"]), 2, "쓰기 창 · 열기 창 따로")
        out, status = summarize19.rep_summary(make_sse(f"{tmp}/b", [{"c": 0}, {"c": 1}, {"c": 2}], tweak=gap_host))
        eq(status, "invalid:host-sample-sparse", out.get("reasons"))
        out, status = summarize19.rep_summary(make_sse(f"{tmp}/c", [{"c": 0}, {"c": 1}, {"c": 2}]))
        eq(status, "ok", out.get("reasons"))
        eq(out["coverage"]["windows"], [[T0 - 1000, T0 + 10000], [a, b]])


@test
def p7_host_unreadable_other_container_is_dropped():
    """Opus 3: 측정 밖 컨테이너 CPU를 못 읽으면(CPUPerc '--') 그 컨테이너만 빼고 unreadable 수를 기록 · 이 프로젝트 컨테이너를 못 읽을 때만 표본을 버림.
    루프 5 codex 2: 판정 구간 내내 측정 밖을 하나도 못 읽으면 상한 판정 불가 = host-unreadable(환경 — 일부만 못 읽는 경우는 r5_q2)."""
    def dash(name):
        def tw(d):
            p = d / "timeline-host.jsonl"
            xs = [json.loads(x) for x in p.read_text().splitlines()]
            for x in xs:
                for c in x["ctrs"]:
                    if c["Name"] == name:
                        c["CPUPerc"] = "--"
            p.write_text("\n".join(json.dumps(x) for x in xs) + "\n")
        return tw
    with tempfile.TemporaryDirectory() as tmp:
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/a", tweak=dash("llm-x-1")))
        eq(status, "invalid:host-unreadable", out.get("reasons"))
        hw = out["host"]["windows"][0]
        eq((hw["other_cpu_mean"], hw["n_other"]), (None, 0), hw)   # 전부 결측 — 0으로 두지 않는다(루프 6 Opus 1)
        eq(hw["unreadable"] > 0 and hw["unreadable"] == hw["n"], True, hw)
        _, status = summarize19.rep_summary(make_rep(f"{tmp}/b", tweak=dash("seatlab-db-1")))
        eq(status, "invalid:host-sample-sparse")


@test
def qa41_warmup_matches_measured_rate():
    """Q/A 41: 예열 조회 도착률 = 그 셀의 잰 부하(T · identity 셀 150/s) · 30초 · 쓰기 5/s 그대로 · 판정 제외 구간 20초(Q/A 42로 T 300에도 그대로)."""
    eq((plan19.T_RATE, plan19.RES_WARM_S, plan19.WARMUP), (300, 20, {"s": 30, "w": 5}))
    for cell, rate in (("none-gzip", 300), ("ttl1-objects", 300), ("none-identity", 150), ("event-bytes-identity", 150)):
        w = plan19.render("resource", cell, 1, cpus=1 if not plan19.net_bound(cell) else 10)["warmup"]
        eq(w, {"rate": rate, "s": 30.0, "w": 5}, cell)
    eq(plan19.render("resource", "none-gzip", 1, cpus=1, over={"rate": 300})["warmup"]["rate"], 300, "스모크 --over rate면 그 부하로 예열")
    eq(plan19.render("sse", "sse500", 1)["warmup"]["rate"], 300)
    eq(plan19.render("tfind", "none-gzip", 1)["warmup"]["rate"], 300)
    eq(plan19.render("resource", "none-gzip", 1, cpus=1)["warm_s"], 20.0)
    src = (HERE / "run19.sh").read_text()
    assert src.index("snapjit19 prewarm") < src.index("env \"${K6_RUN[@]}\" CLOCK_OFFSET_MS=0") < src.index("snapjit19 warmed") < src.index("RESET_TIMEOUT=600 reset_with_retry")


@test
def jit_and_warm_ratio_observed():
    """관측(판정에 쓰지 않음): JIT 컴파일 시간 jvm.compilation.time의 구간별 증가(예열 · 시드 · 부하 — ms) · 판정 구간 첫 30초 앱 CPU ÷ 나머지(warm_ratio)."""
    j = summarize19.jit_delta({"prewarm": {"jvm.compilation.time": {"COUNT": 1000.0}}, "warmed": {"jvm.compilation.time": {"COUNT": 9000.0}},
                               "before": {"jvm.compilation.time": {"COUNT": 9500.0}}, "after": {"jvm.compilation.time": {"COUNT": 9800.0}}})
    eq(j, {"warmup_ms": 8000.0, "seed_ms": 500.0, "load_ms": 300.0, "missing": []})
    j = summarize19.jit_delta({"prewarm": None, "warmed": {"jvm.compilation.time": None}, "before": {"jvm.compilation.time": {"COUNT": 1.0}},
                               "after": {"jvm.compilation.time": {"COUNT": 3.0}}})
    eq(j, {"warmup_ms": None, "seed_ms": None, "load_ms": 2.0, "missing": ["prewarm", "warmed"]})
    rows = [(t, "app", 4.0 if t < 30_000 else 2.0, 1.0) for t in range(0, 100_000, 1000)]
    w = summarize19.warm_ratio(rows, 0, 100_000)
    eq((w["first_s"], w["first_mean"], w["rest_mean"], w["ratio"]), (30, 4.0, 2.0, 2.0))
    eq(summarize19.warm_ratio(rows, 0, 20_000)["ratio"], None, "나머지 구간 표본 없음 = 결측")
    with tempfile.TemporaryDirectory() as tmp:
        out, status = summarize19.rep_summary(make_rep(tmp))
        eq(status, "ok", out.get("reasons"))
        eq(out["jit"]["missing"], ["prewarm", "warmed", "before", "after"])
        assert "warm_ratio" in out, out.keys()
    assert "jvm.compilation.time" in summarize19.SNAP_METRICS


FIX164F = HERE / "fixtures19" / "smoke19-164f-none-gzip-c10-rep1"   # .164 smoke19-164f none-gzip c10 rep1의 실제 스냅숏(SHA 603b7c81a — _failed는 태그 값 URL 인코딩 누락의 오탐)


def _snap_server(snapshot, seen):
    """실제 스냅숏(이름 → {statistic: value} · '<이름>{<태그>:<값>}')을 actuator /metrics처럼 돌려주는 서버 — 받은 경로(인코딩된 그대로)를 seen에 적는다."""
    import http.server
    import threading
    import urllib.parse
    base = {k: v for k, v in snapshot.items() if not k.startswith("_") and "{" not in k}
    tags = {}
    for k in snapshot:
        if "{" in k and not k.startswith("_"):
            name, tv = k[:-1].split("{", 1)
            t, v = tv.split(":", 1)
            tags.setdefault(name, {}).setdefault(t, []).append(v)

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.path)
            u = urllib.parse.urlsplit(self.path)
            name = urllib.parse.unquote(u.path.split("/actuator/metrics/", 1)[1])
            q = urllib.parse.parse_qs(u.query).get("tag")
            key = f"{name}{{{q[0]}}}" if q else name
            val = snapshot.get(key) if q else base.get(name)
            if q and key in snapshot and val is None:
                val = {"COUNT": 1.0}   # 실제 회차에서 조회 실패로 값이 없는 태그(앱에는 있었다) — 자리 값
            if not isinstance(val, dict):
                self.send_response(404)
                self.end_headers()
                return
            body = {"name": name, "measurements": [{"statistic": s, "value": x} for s, x in val.items()],
                    "availableTags": [] if q else [{"tag": t, "values": vs} for t, vs in tags.get(name, {}).items()]}
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


@test
def p4b_tag_values_url_encoded():
    """smoke19-164f 오탐: 태그 값의 공백 · 따옴표('end of GC pause' · "CodeHeap 'profiled nmethods'")를 URL 인코딩해 조회한다 — 실제 스냅숏 이름 그대로 다시 받아진다."""
    real = json.loads((FIX164F / "snap-after.json").read_text())
    want = {k for k in real if not k.startswith("_")}
    seen = []
    srv = _snap_server(real, seen)
    try:
        s = summarize19.snap(f"http://127.0.0.1:{srv.server_address[1]}")
    finally:
        srv.shutdown()
    eq(s["_failed"], [], "태그 값 인코딩 — 조회 실패 없음")
    eq({k for k, v in s.items() if not k.startswith("_") and isinstance(v, dict)}, {k for k in want if isinstance(real[k], dict) or "{" in k})
    for path in ("/actuator/metrics/jvm.gc.pause?tag=action:end%20of%20GC%20pause",
                 "/actuator/metrics/jvm.memory.used?tag=id:CodeHeap%20%27profiled%20nmethods%27",
                 "/actuator/metrics/jvm.compilation.time?tag=compiler:HotSpot%2064-Bit%20Tiered%20Compilers"):
        assert path in seen, (path, [x for x in seen if "tag=" in x][:5])


@test
def p4c_metrics_missing_only_judged_metrics():
    """metrics-missing 대상 = 판정 · 보고에 쓰는 지표(seat.seatmap.requests · redis.failures · signal.failures)의 조회 실패만 · gc · memory · compilation은 관측
    (결측 표시만 — observe_missing · 무효 아님) · 부하 전에 없던 태그(부하 뒤에만 생긴 cause 등)는 결측 아님. fixture = smoke19-164f 실제 스냅숏(_failed 포함)."""
    before = json.loads((FIX164F / "snap-before.json").read_text())
    after = json.loads((FIX164F / "snap-after.json").read_text())
    d = summarize19.app_metric_delta(before, after)
    eq(d["_missing"], [], "gc · memory · compilation 태그 조회 실패는 무효 사유가 아니다")
    assert "jvm.gc.pause{action:end of GC pause}" in d["_observe_missing"], d["_observe_missing"]
    eq((before["seat.seatmap.redis.failures"], after["seat.seatmap.redis.failures"], summarize19.redis_failures(d)), (None, None, 0),
       "등록되지 않은 카운터(전 · 뒤 404) = 실패 0")
    with tempfile.TemporaryDirectory() as tmp:
        def tw(dd):
            shutil.copy(FIX164F / "snap-before.json", dd / "snap-before.json")
            shutil.copy(FIX164F / "snap-after.json", dd / "snap-after.json")
        out, status = summarize19.rep_summary(make_rep(tmp, tweak=tw))
        eq(status, "ok", out.get("reasons"))
    after2 = dict(after, _failed=["seat.seatmap.requests{source:db}"])
    after2.pop("seat.seatmap.requests{source:db}")
    eq(summarize19.app_metric_delta(before, after2)["_missing"], ["seat.seatmap.requests{source:db}"], "판정 · 보고 지표의 조회 실패는 그대로 결측")
    b3 = {k: v for k, v in before.items() if k != "seat.seatmap.requests{source:cache}"}
    eq(summarize19.app_metric_delta(b3, after)["_missing"], [], "부하 전에 없던 태그 = 0에서 증가(결측 아님)")


# ---- 하네스 리뷰 루프 5(codex 1~3 · Opus 1 · 2 · OQ2 · OQ4 · Q/A 42 — T 300 · GC · 스로틀 관측) -----------------------------------------------
def _warm_metrics(it, drop):
    """예열 k6 요약 지표 — 조회(view0) it · drop · 고르는 사용자(pick)는 계획(WARMUP w × s) 그대로 · 누락 0(루프 6 codex 1 — 정상 fixture에 pick 지표)."""
    pn = round(plan19.WARMUP["w"] * plan19.WARMUP["s"])
    return {"iterations{scenario:view0}": {"values": {"count": it}}, "dropped_iterations{scenario:view0}": {"values": {"count": drop}},
            "iterations{scenario:pick}": {"values": {"count": pn}}, "dropped_iterations{scenario:pick}": {"values": {"count": 0}}}


def _warm_sum(it, drop):
    return lambda d: (d / "warmup" / "k6-summary.json").write_text(json.dumps({"metrics": _warm_metrics(it, drop)}))


@test
def r5_q1_warmup_short_is_invalid():
    """codex 1: 예열 k6 요약의 계획 대비 실제 반복 · 누락을 검사 · 기록(summary.warmup) — 최대 계단(sse · tfind 포함) 회차의 예열 누락 비율 > WARMUP_DROP_MAX = warmup-short
    (통과 회차는 하네스 무효 · 기준을 어긴 과부하 회차는 overload_tolerated) · 최대 계단 아래는 기록만(작은 앱 CPU는 JIT 컴파일이 예열 CPU를 먹어 누락이 정상 —
    smoke19-164c ttl1-bytes-gzip c2 예열 누락 90%에도 통과) · 예열 요약 없음 = warmup-summary-missing."""
    eq(plan19.WARMUP_DROP_MAX, 0.15)
    with tempfile.TemporaryDirectory() as tmp:
        planned = 30 * 30   # make_rep: 예열 = 잰 부하 30/s × 30초
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/a", cpus=10, tweak=_warm_sum(planned // 2, planned // 2)))
        eq(status, "invalid:warmup-short", out.get("reasons"))
        eq(summarize19.kind_of(status), "harness")
        w = out["warmup"]
        eq((w["planned"], w["iterations"], w["dropped"], w["checked"], w["short"]), (planned, planned // 2, planned // 2, True, True))
        near(w["drop_frac"], 0.5)
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/b", cpus=10, tweak=lambda d: (_warm_sum(planned // 2, planned // 2)(d), _slow(d))))
        eq((status, out["overload_tolerated"]), ("ok", ["warmup-short"]), out.get("reasons"))
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/c", tweak=_warm_sum(20, planned - 20)))   # 앱 CPU 1(최대 계단 아래) — 기록만
        eq((status, out["warmup"]["checked"], out["warmup"]["short"]), ("ok", False, False), out.get("reasons"))
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/d", cpus=10, tweak=_warm_sum(planned - 90, 90)))   # 10% ≤ 15%
        eq(status, "ok", out.get("reasons"))
        _, status = summarize19.rep_summary(make_rep(f"{tmp}/e", cpus=10, tweak=lambda d: (d / "warmup" / "k6-summary.json").unlink()))
        eq(status, "invalid:warmup-summary-missing")
        out, status = summarize19.rep_summary(make_sse(f"{tmp}/f", [{"c": 0}, {"c": 1}, {"c": 2}], tweak=_warm_sum(6000, 6000)))
        eq(status, "invalid:warmup-short", out.get("reasons"))


@test
def r5_q2_host_other_all_unreadable_is_env_invalid():
    """codex 2 · Opus OQ4: 판정 구간 동안 측정 밖 컨테이너 CPU를 하나도 못 읽으면(읽은 값 0 · 못 읽은 값 > 0) 상한 판정 불가 = 환경 무효 host-unreadable(재측정) ·
    일부만 못 읽으면 그 컨테이너만 빼고 수를 기록(ok) · 측정 밖 컨테이너가 없으면(로컬) 읽을 것이 없어 ok."""
    def edit(fn):
        def tw(d):
            p = d / "timeline-host.jsonl"
            xs = [json.loads(x) for x in p.read_text().splitlines()]
            for i, x in enumerate(xs):
                fn(i, x)
            p.write_text("\n".join(json.dumps(x) for x in xs) + "\n")
        return tw

    def all_dash(i, x):
        for c in x["ctrs"]:
            if c["Name"] == "llm-x-1":
                c["CPUPerc"] = "--"

    def half_dash(i, x):
        if i % 2:
            all_dash(i, x)

    def no_other(i, x):
        x["ctrs"] = [c for c in x["ctrs"] if c["Name"] != "llm-x-1"]
    with tempfile.TemporaryDirectory() as tmp:
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/a", tweak=edit(all_dash)))
        eq(status, "invalid:host-unreadable", out.get("reasons"))
        eq(summarize19.kind_of(status), "env")
        eq(out["host"]["windows"][0]["other_readable"], 0)
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/b", tweak=edit(half_dash)))
        eq(status, "ok", out.get("reasons"))
        hw = out["host"]["windows"][0]
        eq(hw["other_readable"] > 0 and hw["unreadable"] > 0, True, hw)
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/c", tweak=edit(no_other)))
        eq(status, "ok", out.get("reasons"))


@test
def r5_q3_sse_window_required():
    """codex 3: SSE sse-window.json과 필수 시각(t_start ≤ t_opened ≤ t_write0 ≤ t_write1)을 검증 — 없거나 순서가 틀리면 하네스 무효 sse-window-missing."""
    def win(**kw):
        def tw(d):
            p = d / "sse-window.json"
            w = json.loads(p.read_text())
            w.update(kw)
            p.write_text(json.dumps({k: v for k, v in w.items() if v is not None}))
        return tw
    conns = [{"c": 0}, {"c": 1}, {"c": 2}]
    with tempfile.TemporaryDirectory() as tmp:
        for name, tw in (("없음", lambda d: (d / "sse-window.json").unlink()), ("t_write1 없음", win(t_write1_ms=None)),
                         ("순서(쓰기 시작 < 첫 맵)", win(t_write0_ms=T0 - 8000)), ("숫자 아님", win(t_opened_ms="x"))):
            out, status = summarize19.rep_summary(make_sse(f"{tmp}/{len(name)}{name[:2]}", conns, tweak=tw))
            eq(status, "invalid:sse-window-missing", f"{name} {out.get('reasons')}")
        eq(summarize19.kind_of("invalid:sse-window-missing"), "harness")


@test
def r5_q4_all_top_fail_with_lower_pass_is_flagged():
    """Opus 1: 모든 회차가 최대 계단만 어기고 아래 계단에서는 회차마다 처음 통과가 있음 — Q/A 36대로 후보 제외(max-fail)는 유지하되 verdict는 사실대로
    ('최대 계단 3회 어김 — 아래 계단 c… 통과 · 단조 아님') · 그 회차별 처음 통과로 계산한 D 추정(최소 c)이 고른 방식 이하이면 needs-human(P5와 같은 처리)."""
    with tempfile.TemporaryDirectory() as tmp:
        for rep in (1, 2, 3):
            put(tmp, "ttl5-bytes-gzip", 1, rep, ["ok"], passed=True, false_hold=0.3)
            put(tmp, "ttl5-bytes-gzip", 10, rep, ["ok"], passed=False, false_hold=0.3)
        r = summarize19.resource_table(tmp)["ttl5-bytes-gzip"]
        eq((r["ct_status"], r["c_t"], r["d_est_cores"], r["needed_by_rep"]), ("max-fail", None, None, [1, 1, 1]))
        assert r["verdict"].startswith("최대 계단 3회 어김 — 아래 계단 c1 · c1 · c1 통과"), r["verdict"]
        assert "단조 아님" in r["verdict"] and "후보 제외" in r["verdict"], r["verdict"]
        pp = r["partial_pass"]
        eq((pp["min_c"], pp["reps"]), (1, [1, 2, 3]))
        near(pp["d_est_cores"], 40000 / 300)
        tt = table_of(rate=300.0, none_gzip=(8, 0.30))
        tt["ttl5-bytes-gzip"].update(r)
        d = summarize19.decide_resource(tt)
        eq((d["rule"], d["best"], d["flagged_partial"]), ("needs-human", None, ["ttl5-bytes-gzip"]))
        eq(d["rejected"]["ttl5-bytes-gzip"], "max-step-fail(최대 계단 실패 — D 추정 불가)", "후보 제외는 그대로")
        tt = table_of(rate=300.0, none_gzip=(1, 0.30))
        tt["ttl5-bytes-gzip"].update(r)
        tt["ttl5-bytes-gzip"]["partial_pass"] = dict(pp, min_c=2, d_est_cores=2 * 40000 / 300)
        eq((summarize19.decide_resource(tt)["rule"], summarize19.decide_resource(tt)["best"]), ("least-d-cores", "none-gzip"), "D 추정이 고른 방식보다 크면 표지만")


@test
def r5_q5_overlapping_writes_excluded_until_next_write():
    """Opus 2(메인 재현 hv5repro): 겹친 쓰기(송신 · 응답 구간이 겹침)가 있는 좌석은 겹침 시작부터 다음 겹치지 않는 쓰기의 응답까지 (표본, 좌석) 쌍을
    늦음 판정에서 빼고 수를 보고(overlap_excluded_pairs) — 선점(0~100) · 해제(1000~1500) ∥ 다른 선점(1100~1200) · 해제(3000~3010)."""
    ev = stale19.write_events([{"k": "h", "seat": 1, "s": 201, "t0": 0, "t1": 100}, {"k": "r", "seat": 1, "s": 204, "t0": 1000, "t1": 1500},
                               {"k": "h", "seat": 1, "s": 201, "t0": 1100, "t1": 1200}, {"k": "r", "seat": 1, "s": 204, "t0": 3000, "t1": 3010}])
    st = stale19.stale([{"t1": 2000, "sold": [1]}], ev)
    eq((st["late_pairs"], st["overlap_excluded_pairs"], st["touched_pairs"]), (0, 1, 0), "메인 재현 4쓰기 사례 → late 0")
    st = stale19.stale([{"t1": 500, "sold": [1]}, {"t1": 1300, "sold": []}, {"t1": 3500, "sold": []}, {"t1": 4000, "sold": [1]}], ev)
    eq((st["late_pairs"], st["overlap_excluded_pairs"], st["touched_pairs"]), (1, 1, 3), "겹침 밖 표본은 그대로 판정(4000의 팔림 = 늦음)")


@test
def r5_q6_metrics_missing_tolerated_when_overloaded():
    """Opus OQ2: 과부하 회차(처음 어긴 계단부터)의 metrics-missing = overload_tolerated · 통과 회차는 하네스 무효 그대로."""
    def miss(d):
        (d / "snap-after.json").write_text(json.dumps({"seat.seatmap.redis.failures": None, "_failed": ["seat.seatmap.redis.failures"]}))
    with tempfile.TemporaryDirectory() as tmp:
        _, status = summarize19.rep_summary(make_rep(f"{tmp}/a", tweak=miss))
        eq(status, "invalid:metrics-missing")
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/b", tweak=lambda d: (miss(d), _slow(d))))
        eq((status, out["overload_tolerated"]), ("ok", ["metrics-missing"]), out.get("reasons"))


@test
def r5_qa42_t300():
    """Q/A 42: T = 300/s(예열 보강 뒤 400/s 5번 중 2번 부하 중간 순간 피크로 실패 — CS-1) · D 추정 = c × 40000 ÷ 300(표는 소수 첫째 자리) ·
    INTERFACE · 주석의 T 400 · 280MB/s 표기 없음(이력 문장은 'Q/A 42로 300')."""
    eq((plan19.T_RATE, plan19.D_RATE), (300, 40_000))
    eq(plan19.render("resource", "none-gzip", 1, cpus=1)["steps"], [300.0])
    eq(plan19.render("resource", "none-gzip", 1, cpus=1)["warmup"]["rate"], 300)
    near(summarize19.cell_estimate("ok", 1, None, False)["d_est_cores"], 40000 / 300)
    eq(summarize19._cores(40000 / 300), "133.3")
    eq(summarize19._cores(800.0), "800")
    files = [HERE.parent / "INTERFACE.md"] + [p for p in sorted(HERE.glob("*")) if p.suffix in (".py", ".sh") and p.name != "selftest19.py"] \
        + [HERE.parent / "scenarios" / "map19.js"]
    for p in files:
        for n, line in enumerate(p.read_text().splitlines(), 1):
            assert "280MB/s" not in line, (p.name, n, line)
            if "400/s" in line or "T 400" in line:
                assert "Q/A 42" in line or "Q/A 41" in line, (p.name, n, line)   # 이력 · 근거 문장만(Q/A 41 · 42와 함께)
    assert "210MB/s" in (HERE.parent / "INTERFACE.md").read_text()


GCLOG = """[2026-11-24T07:17:50.000+0000][10.000s][info][gc,init] Initializing The Z Garbage Collector
[2026-11-24T07:17:55.000+0000][15.000s][info][gc,start    ] GC(3) Minor Collection (Allocation Rate)
[2026-11-24T07:17:55.010+0000][15.010s][info][gc,phases   ] GC(3) Y: Pause Mark Start 0.012ms
[2026-11-24T07:17:55.200+0000][15.200s][info][gc,phases   ] GC(3) Y: Pause Mark End 0.250ms
[2026-11-24T07:17:55.400+0000][15.400s][info][gc          ] GC(3) Minor Collection (Allocation Rate) 1200M(29%)->300M(7%) 0.400s
[2026-11-24T07:18:10.000+0000][30.000s][info][gc,start    ] GC(4) Major Collection (Proactive)
[2026-11-24T07:18:10.050+0000][30.050s][info][gc,phases   ] GC(4) Y: Pause Mark Start (Major) 0.020ms
[2026-11-24T07:18:11.000+0000][31.000s][info][gc,phases   ] GC(4) O: Pause Mark End 1.500ms
[2026-11-24T07:18:12.000+0000][32.000s][info][gc          ] GC(4) Major Collection (Proactive) 1500M(37%)->400M(10%) 2.000s
[2026-11-24T07:20:00.000+0000][140.000s][info][gc          ] GC(9) Minor Collection (Allocation Rate) 1000M(25%)->200M(5%) 0.100s
"""


@test
def r5_gc_and_throttle_observed():
    """Q/A 42 · CS-1(판정 무관 — 관측): 회차 끝 앱 컨테이너 /dev/shm/gc.log(gc.log.gz) → gc{cycles{minor, major}, max_pause_ms, in_window[…]}(판정 구간 · 서버 시각 =
    PC + 시계 차) · timeline-throttle.jsonl(cgroup v2 cpu.stat — 앱 · DB) → throttle{app|db{nr_throttled_delta, throttled_ms_delta, by_window}} · 없으면 missing만(무효 아님) ·
    run19: gc 로그 · cpu.stat은 이 프로젝트 컨테이너에서만 읽는다(상주 컨테이너에 명령 없음)."""
    import datetime
    base = datetime.datetime(2026, 11, 24, 7, 17, 50, tzinfo=datetime.timezone.utc).timestamp() * 1000
    g = summarize19.gc_summary(GCLOG.splitlines(), [(base + 4000, base + 25_000)])
    eq((g["missing"], g["cycles"], g["log_cycles"]), (False, {"minor": 1, "major": 1, "other": 0}, {"minor": 2, "major": 1, "other": 0}))
    near(g["max_pause_ms"], 1.5)
    eq([x[:3] for x in g["in_window"]], [[base + 5000, base + 5400, "minor"], [base + 20_000, base + 22_000, "major"]])
    eq(summarize19.gc_summary([], [(0, 1)])["missing"], True)

    def raw(per, thr, usec):
        return "== app\npath /sys/fs/cgroup/system.slice/docker-a.scope/cpu.stat\nusage_usec 1000\nnr_periods %d\nnr_throttled %d\nthrottled_usec %d\n== db\n" % (per, thr, usec)
    lines = [{"t_ms": 1000 * i, "raw": raw(10 * i, i // 3, 5000 * (i // 3))} for i in range(0, 30)]
    th = summarize19.throttle_summary(lines, [(5000, 20000)], (0, 29000))
    a = th["app"]
    eq((a["nr_throttled_delta"], a["throttled_ms_delta"], a["nr_periods_delta"]), (9, 45.0, 290))
    eq((a["by_window"][0]["nr_throttled_delta"], a["by_window"][0]["throttled_ms_delta"]), (5, 25.0))
    eq((th["db"]["missing"], th["missing"]), (True, ["db"]))
    eq(summarize19.throttle_summary([], [(0, 1)], (0, 1))["missing"], ["app", "db"])
    with tempfile.TemporaryDirectory() as tmp:
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/a"))
        eq((status, out["gc"]["missing"], out["throttle"]["missing"]), ("ok", True, ["app", "db"]), "없으면 결측 표시만")

        def obs(d):
            with gzip.open(d / "gc.log.gz", "wt") as f:
                f.write(GCLOG)
            (d / "timeline-throttle.jsonl").write_text("\n".join(json.dumps({"t_ms": T0 + 1000 * i, "raw": raw(10 * i, i, 1000 * i)}) for i in range(-5, 30)) + "\n")
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/b", tweak=obs))
        eq((status, out["gc"]["missing"], out["gc"]["log_cycles"]["minor"], out["throttle"]["app"]["missing"]), ("ok", False, 2, False), out.get("reasons"))
        eq(out["throttle"]["app"]["by_window"][0]["nr_throttled_delta"], 14)   # 판정 구간 T0 + 4700 ~ T0 + 19700(k6 창 T0 − 300 + 앞 5초) 안 표본 i 5 ~ 19
    src = (HERE / "run19.sh").read_text()
    fn = src[src.index("throttle_line19() {"):]
    fn = fn[:fn.index("\n}\n")]
    assert "cpu.stat" in fn and "docker exec" not in fn and "^[0-9a-f]{64}$" in fn, fn
    gfn = src[src.index("gclog19() {"):]
    gfn = gfn[:gfn.index("\n}\n")]
    assert "docker exec ${PROJECT19}-app-1 cat /dev/shm/gc.log" in gfn, gfn
    for bad in ("docker kill", "docker stop", "docker restart", "docker rm", "docker update", "docker pause", "docker cp"):
        assert bad not in fn and bad not in gfn, bad
    st = src[src.index("start_stats19() {"):src.index("k6env_of() {")]
    assert "timeline-throttle.jsonl" in st and "${PROJECT19}-app-1 ${PROJECT19}-db-1" in st, st
    assert src.index("gclog19\n") < src.index("down19 >> \"$DIR/compose.log\" 2>&1 < /dev/null || hreason compose-down-failed\nif")


# ---- 하네스 리뷰 루프 6(codex 1 · 2 · Opus 1 — 예열 pick · 산출물 손상 · 호스트 결측 표본) -----------------------------------------------------
def _warm_pick(it, drop):
    """예열 요약의 고르는 사용자 지표만 바꾼다(it · drop이 None이면 그 지표를 지운다)."""
    def tw(d):
        p = d / "warmup" / "k6-summary.json"
        s = json.loads(p.read_text())
        for k, v in (("iterations{scenario:pick}", it), ("dropped_iterations{scenario:pick}", drop)):
            if v is None:
                s["metrics"].pop(k, None)
            else:
                s["metrics"][k] = {"values": {"count": v}}
        p.write_text(json.dumps(s))
    return tw


@test
def r6_warmup_pick_missing():
    """루프 6 codex 1: 예열 검사는 조회뿐 아니라 고르는 사용자(pick — 쓰기 5/s × 30초 = 150)도 계획 · 실행 · 누락을 대조 — 최대 계단 회차의 pick 누락 비율 >
    WARMUP_DROP_MAX = warmup-short(통과 회차 = 하네스 무효 · 과부하 회차 = overload_tolerated) · pick 지표가 없으면 실행을 확인하지 못해 short · 그 아래 계단은 기록만."""
    planned = plan19.WARMUP["w"] * plan19.WARMUP["s"]
    with tempfile.TemporaryDirectory() as tmp:
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/n", cpus=10))
        eq(status, "ok", out.get("reasons"))
        p = out["warmup"]["pick"]
        eq((p["planned"], p["iterations"], p["dropped"], p["short"]), (planned, planned, 0, False), p)
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/a", cpus=10, tweak=_warm_pick(0, planned)))
        eq(status, "invalid:warmup-short", out.get("reasons"))
        eq(summarize19.kind_of(status), "harness")
        near(out["warmup"]["pick"]["drop_frac"], 1.0)
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/b", cpus=10, tweak=lambda d: (_warm_pick(0, planned)(d), _slow(d))))
        eq((status, out["overload_tolerated"]), ("ok", ["warmup-short"]), out.get("reasons"))
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/c", tweak=_warm_pick(0, planned)))   # 앱 CPU 1 — 기록만
        eq((status, out["warmup"]["checked"], out["warmup"]["pick"]["short"]), ("ok", False, False), out.get("reasons"))
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/d", cpus=10, tweak=_warm_pick(planned - 15, 15)))   # 10% ≤ 15%
        eq(status, "ok", out.get("reasons"))
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/e", cpus=10, tweak=_warm_pick(None, None)))   # pick 지표 없음 — 실행 확인 불가
        eq(status, "invalid:warmup-short", out.get("reasons"))


@test
def r6_warmup_executed_short():
    """루프 6 재점검: 예열 판정은 누락 수만이 아니라 '계획 대비 모자란 몫' = max(누락, 계획 − 실행) ÷ 계획(음수 0)으로 한다 — 실행 0 · 누락 0도 short
    (k6 iterations는 끝난 반복만 센다 — 끝에 중단된 반복은 실행에도 누락에도 없다). 기록 칸 short_frac(조회 · pick). 정상 회차(실행 = 계획 또는 계획 + 1)는 0."""
    planned = 30 * 30   # make_rep: 예열 = 잰 부하 30/s × 30초
    p_planned = plan19.WARMUP["w"] * plan19.WARMUP["s"]
    with tempfile.TemporaryDirectory() as tmp:
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/n", cpus=10, tweak=_warm_sum(planned + 1, 0)))   # k6는 0초에도 1회 보내 계획 + 1
        eq(status, "ok", out.get("reasons"))
        eq((out["warmup"]["short_frac"], out["warmup"]["pick"]["short_frac"]), (0, 0))
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/a", cpus=10, tweak=_warm_pick(0, 0)))   # pick 실행 0 · 누락 0
        eq(status, "invalid:warmup-short", out.get("reasons"))
        near(out["warmup"]["pick"]["short_frac"], 1.0)
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/b", cpus=10, tweak=_warm_sum(0, 0)))   # 조회 실행 0 · 누락 0
        eq(status, "invalid:warmup-short", out.get("reasons"))
        near(out["warmup"]["short_frac"], 1.0)
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/c", cpus=10, tweak=_warm_sum(planned - 200, 50)))   # 중단 몫 150 — 모자람 200 > 15%
        eq(status, "invalid:warmup-short", out.get("reasons"))
        near(out["warmup"]["short_frac"], 200 / planned)
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/d", cpus=10, tweak=_warm_pick(p_planned - 15, 0)))   # 10% ≤ 15%
        eq(status, "ok", out.get("reasons"))
        near(out["warmup"]["pick"]["short_frac"], 0.1)
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/e", cpus=10, tweak=lambda d: (_warm_sum(0, 0)(d), _slow(d))))   # 과부하 회차 허용 경로 그대로
        eq((status, out["overload_tolerated"]), ("ok", ["warmup-short"]), out.get("reasons"))
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/f", tweak=_warm_sum(0, 0)))   # 최대 계단 아래 — 기록만
        eq((status, out["warmup"]["checked"], out["warmup"]["short"]), ("ok", False, False), out.get("reasons"))
        near(out["warmup"]["short_frac"], 1.0)


@test
def r6_truncated_rows_retry():
    """루프 6 codex 2: 측정 산출물 손상(잘린 · 깨진 gzip · UTF-8 아님 · 깨진 JSON)은 요약기 예외(summarize-failed — 캠페인 멈춤)가 아니라
    하네스 무효 artifact-corrupt:<파일>(재측정 상한에 탄다)."""

    def corrupt(name, data):
        def tw(d):
            (d / name).write_bytes(data(d) if callable(data) else data)
        return tw

    def half(name):
        return lambda d: (d / name).read_bytes()[: len((d / name).read_bytes()) // 2]

    def flip(name):
        def f(d):
            b = bytearray((d / name).read_bytes())
            for i in range(20, min(len(b) - 8, 60)):
                b[i] ^= 0xFF
            return bytes(b)
        return f
    cases = [("rows19.log.gz", b"\x1f\x8b"), ("rows19.log.gz", half("rows19.log.gz")), ("rows19.log.gz", flip("rows19.log.gz")),
             ("rows19.log.gz", gzip.compress(b"\xff\xfe\xfd\n"))]
    with tempfile.TemporaryDirectory() as tmp:
        for i, (name, data) in enumerate(cases):
            out, status = summarize19.rep_summary(make_rep(f"{tmp}/r{i}", tweak=corrupt(name, data)))
            assert status.startswith("invalid:") and f"artifact-corrupt:{name}" in out["reasons"], (i, status)
            eq(summarize19.kind_of(status), "harness")
        for i, (name, data) in enumerate([("sse-frames.jsonl.gz", half("sse-frames.jsonl.gz")), ("sse-frames.jsonl.gz", b"\x1f\x8b"),
                                          ("sse-conns.jsonl", lambda d: (d / "sse-conns.jsonl").read_bytes()[:-20])]):
            out, status = summarize19.rep_summary(make_sse(f"{tmp}/s{i}", [{"c": 0}, {"c": 1}, {"c": 2}], tweak=corrupt(name, data)))
            assert status.startswith("invalid:") and f"artifact-corrupt:{name}" in out["reasons"], (i, status)
            eq(summarize19.kind_of(status), "harness")
        for name in ("k6-summary.json", "warmup/k6-summary.json", "db-dump.json"):
            out, status = summarize19.rep_summary(make_rep(f"{tmp}/j{name.replace('/', '_')}", tweak=corrupt(name, half(name))))
            assert f"artifact-corrupt:{name}" in out["reasons"], (name, status)
        # gc.log.gz(관측 — 판정 무관)가 깨져도 예외 없이 결측으로
        out, status = summarize19.rep_summary(make_rep(f"{tmp}/g", tweak=corrupt("gc.log.gz", flip("rows19.log.gz"))))
        eq(status, "ok", out.get("reasons"))
        # CLI: 요약기 예외(exit 3) 아님 · 마지막 줄 = invalid status
        d = make_rep(f"{tmp}/cli", tweak=corrupt("rows19.log.gz", b"\x1f\x8b"))
        r = subprocess.run([sys.executable, "-I", str(HERE / "summarize19.py"), "--rep", str(d)], capture_output=True, text=True)
        eq((r.returncode, r.stdout.strip().splitlines()[-1].startswith("invalid:")), (0, True), r.stderr)


@test
def r6_host_unread_samples_are_missing():
    """루프 6 Opus 1: 측정 밖 컨테이너가 있는데 하나도 못 읽은 표본(nread 0)은 0으로 평균에 넣지 않고 결측 — 창 평균은 읽은 표본만 ·
    결측을 뺀 표본으로 간격 규칙(host-sample-sparse)을 다시 · 측정 밖 컨테이너가 아예 없는 표본(로컬)은 0."""
    lines = []
    for i in range(30):
        lines.append({"t_ms": i * 1000, "stat": "cpu  %d 0 %d 0 0 0 0 0 0 0" % (1000 + i * 100, 1000 + i * 50), "ncpu": "16",
                      "ctrs": [{"Name": "seatlab-app-1", "CPUPerc": "50%"}, {"Name": "x", "CPUPerc": "200%" if i % 2 == 0 else "--"}]})
    judge = {"host_other_cpu_max": 1.0, "stats_max_gap_s": 10}
    res, reasons = summarize19.host_check(lines, [(0, 29000)], "seatlab", judge)
    w = res["windows"][0]
    eq(reasons, ["host-busy"], w)   # 읽은 표본만 평균 = 2.0코어 > 1(0을 섞으면 1.0 — 상한을 넘지 않는 것처럼 보인다)
    near(w["other_cpu_mean"], 2.0)
    eq((w["other_missing_samples"], w["n_other"]), (15, 15), w)
    # 결측을 빼면 간격 > 10초 → host-sample-sparse(읽은 표본 0 ~ 4초 · 이후 전부 못 읽음은 아님 — 6 ~ 18초 결측)
    gap = [dict(x, ctrs=[x["ctrs"][0], {"Name": "x", "CPUPerc": "--" if 4000 < x["t_ms"] < 18000 else "30%"}]) for x in lines]
    _, reasons = summarize19.host_check(gap, [(0, 29000)], "seatlab", judge)
    eq(reasons, ["host-sample-sparse"])
    # 측정 밖 컨테이너가 없는 표본(로컬) = 0 · 간격 그대로
    loc = [dict(x, ctrs=[x["ctrs"][0]]) for x in lines]
    res, reasons = summarize19.host_check(loc, [(0, 29000)], "seatlab", judge)
    eq((reasons, res["windows"][0]["other_cpu_mean"]), ([], 0.0))
    # 전부 못 읽음 = host-unreadable(환경 — 루프 5 그대로)
    alld = [dict(x, ctrs=[x["ctrs"][0], {"Name": "x", "CPUPerc": "--"}]) for x in lines]
    _, reasons = summarize19.host_check(alld, [(0, 29000)], "seatlab", judge)
    eq(reasons, ["host-unreadable"])


def main():
    ok = 0
    sel = set(sys.argv[1:])   # 이름을 주면 그 시험만(디버그용 — 기본은 전부)
    tests = [fn for fn in TESTS if not sel or fn.__name__ in sel]
    for fn in tests:
        try:
            fn()
            ok += 1
            print(f"통과 {fn.__name__}")
        except (Exception, SystemExit):   # noqa: BLE001 — plan19의 SystemExit도 시험 실패로 센다
            print(f"실패 {fn.__name__}\n{traceback.format_exc()}")
    print(f"selftest19: 통과 {ok} / {len(tests)}")
    return 0 if ok == len(tests) else 1


if __name__ == "__main__":
    sys.exit(main())
