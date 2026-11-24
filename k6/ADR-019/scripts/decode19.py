#!/usr/bin/env python3
"""ADR-019 클라이언트 해제 · 파싱 시간(Q/A 16 · 21 · 하네스 설계 §4 · 계약 INTERFACE.md §6).

    decode19.py <회차 폴더> [반복 수]   → <회차>/decode.json 을 쓰고 같은 JSON을 표준 출력에

입력 = <회차>/samples/ — run19.sh가 자원 계단(resource) 회차 부하 중 curl로 받은 실제 응답(원본 바이트 — curl은 --compressed 없이 받아 gzip을 풀지 않는다 · 머리 제외 본문)
  index.jsonl 줄 {i, t_ms, code, size, ce, time_total, time_starttransfer} · s<i>.body.
측정(부하가 끝난 뒤 · PC에서 · 부하와 섞이지 않게): 표본마다 반복 n번 — 해제(gzip이면 gzip.decompress · 아니면 0) · JSON 파싱(json.loads) 각각 ns 시계.
집계 = 모든 표본의 반복을 합친 p50 · p99(ms) · 본문 바이트(전송 · JSON) 중앙값. 파싱 시간은 Python json의 값이다 — 브라우저 · 앱 파서의 절대값이 아니라 셀 사이 비교용.
표본마다 좌석 수 · 형태를 시드 · 계약과 대조(하네스 리뷰 루프 2 L6 · 루프 3 codex 7): 배열 · 원소 = 1단계 계약 §2의 필드 다섯(seatId · section · rowNo · seatNo · available —
  이름 · 형식) · seatId 오름차순(중복 없음) · 길이 = plan.json seed.seats(1만) —
  어긋나면 shape_errors에 적는다(summarize19 → decode-shape-mismatch — 다른 크기의 본문이 1만 석 결과로 집계되지 않게)."""
import gzip
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import plan19  # noqa: E402
from stale19 import pct  # noqa: E402


def shape_error(o, seats):
    """파싱한 맵 응답 → None(계약 · 시드와 같은 모양) · 어긋난 내용(문자열): 배열 · 원소 = 1단계 계약 §2의 필드 정확히 다섯(plan19.SEAT_MAP_FIELDS —
    seatId 정수 · section 문자열 · rowNo · seatNo 정수 · available 참거짓) · seatId 오름차순(중복 없음) · 길이 = seats(하네스 리뷰 루프 3 codex 7)."""
    if not isinstance(o, list):
        return f"배열 아님({type(o).__name__})"
    if len(o) != seats:
        return f"좌석 수 {len(o)} ≠ 시드 {seats}"
    want = set(plan19.SEAT_MAP_FIELDS)
    prev = None
    for x in o:
        if not isinstance(x, dict) or set(x) != want:
            return f"원소 필드 다름({str(x)[:80]})"
        for k, t in zip(plan19.SEAT_MAP_FIELDS, plan19.SEAT_MAP_TYPES):
            if type(x[k]) is not t:
                return f"{k} 형식 다름({x[k]!r})"
        if prev is not None and x["seatId"] <= prev:
            return f"seatId 오름차순 아님({prev} 뒤 {x['seatId']})"
        prev = x["seatId"]
    return None


def measure(raw, gz, repeat, seats=None):
    """원본 바이트 하나 → ([해제 ms…], [파싱 ms…], JSON 바이트 수, 좌석 수, 모양 어긋남(seats를 주면 — None = 같음))."""
    un, pa = [], []
    body = gzip.decompress(raw) if gz else raw
    n = bad = None
    for k in range(repeat):
        t0 = time.perf_counter_ns()
        b = gzip.decompress(raw) if gz else raw
        t1 = time.perf_counter_ns()
        o = json.loads(b)
        t2 = time.perf_counter_ns()
        un.append((t1 - t0) / 1e6 if gz else 0.0)
        pa.append((t2 - t1) / 1e6)
        n = len(o) if isinstance(o, list) else None
        if k == 0 and seats is not None:
            bad = shape_error(o, seats)
    return un, pa, len(body), n, bad


def aggregate(per_sample):
    """per_sample = [{gunzip_ms:[…], parse_ms:[…], wire_bytes, json_bytes}] → 합친 p50 · p99 · 바이트 중앙값 · 클라이언트 해제+파싱 p50 · p99(같은 반복끼리 더함)."""
    un = [x for s in per_sample for x in s["gunzip_ms"]]
    pa = [x for s in per_sample for x in s["parse_ms"]]
    both = [a + b for s in per_sample for a, b in zip(s["gunzip_ms"], s["parse_ms"])]
    return {"samples": len(per_sample), "measurements": len(pa), "gunzip_ms_p50": pct(un, 50), "gunzip_ms_p99": pct(un, 99),
            "parse_ms_p50": pct(pa, 50), "parse_ms_p99": pct(pa, 99), "decode_ms_p50": pct(both, 50), "decode_ms_p99": pct(both, 99),
            "wire_bytes_p50": pct([s["wire_bytes"] for s in per_sample], 50), "json_bytes_p50": pct([s["json_bytes"] for s in per_sample], 50)}


def run(rep_dir, repeat=None):
    d = Path(rep_dir)
    plan = json.loads((d / "plan.json").read_text())
    repeat = int(repeat or plan.get("decode", {}).get("repeat", 50))
    idx = d / "samples" / "index.jsonl"
    seats = (plan.get("seed") or {}).get("seats")
    per, errs, shape = [], [], []
    if idx.exists():
        for line in idx.read_text().splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                errs.append("index 줄 깨짐")
                continue
            f = d / "samples" / f"s{e['i']}.body"
            if e.get("code") != 200 or not f.exists():
                errs.append(f"s{e.get('i')}: code {e.get('code')}")
                continue
            raw = f.read_bytes()
            gz = (e.get("ce") or "").lower() == "gzip"
            try:
                un, pa, jb, n, bad = measure(raw, gz, repeat, seats)
            except (OSError, ValueError, EOFError) as x:
                errs.append(f"s{e['i']}: {x}")
                continue
            if seats is None or bad:
                shape.append(f"s{e['i']}: {bad or '시드 좌석 수 없음(plan.json seed.seats)'}")
            per.append({"i": e["i"], "ce": e.get("ce"), "wire_bytes": len(raw), "curl_size": e.get("size"), "json_bytes": jb, "seats": n, "shape": bad,
                        "gunzip_ms": un, "parse_ms": pa, "time_total_s": e.get("time_total")})
    out = {"repeat": repeat, "errors": errs, "shape_errors": shape, **aggregate(per),
           "per_sample": [{k: v for k, v in s.items() if k not in ("gunzip_ms", "parse_ms")} for s in per]}
    (d / "decode.json").write_text(json.dumps(out, ensure_ascii=False))
    return out


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    print(json.dumps(run(sys.argv[1], sys.argv[2] if len(sys.argv) == 3 else None), ensure_ascii=False))
