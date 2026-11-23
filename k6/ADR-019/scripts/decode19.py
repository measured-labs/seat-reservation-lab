#!/usr/bin/env python3
"""ADR-019 클라이언트 해제 · 파싱 시간(Q/A 16 · 21 · 하네스 설계 §4 · 계약 INTERFACE.md §6).

    decode19.py <회차 폴더> [반복 수]   → <회차>/decode.json 을 쓰고 같은 JSON을 표준 출력에

입력 = <회차>/samples/ — run19.sh가 자원 계단(resource) 회차 부하 중 curl로 받은 실제 응답(원본 바이트 — curl은 --compressed 없이 받아 gzip을 풀지 않는다 · 머리 제외 본문)
  index.jsonl 줄 {i, t_ms, code, size, ce, time_total, time_starttransfer} · s<i>.body.
측정(부하가 끝난 뒤 · PC에서 · 부하와 섞이지 않게): 표본마다 반복 n번 — 해제(gzip이면 gzip.decompress · 아니면 0) · JSON 파싱(json.loads) 각각 ns 시계.
집계 = 모든 표본의 반복을 합친 p50 · p99(ms) · 본문 바이트(전송 · JSON) 중앙값. 파싱 시간은 Python json의 값이다 — 브라우저 · 앱 파서의 절대값이 아니라 셀 사이 비교용."""
import gzip
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from stale19 import pct  # noqa: E402


def measure(raw, gz, repeat):
    """원본 바이트 하나 → ([해제 ms…], [파싱 ms…], JSON 바이트 수, 좌석 수)."""
    un, pa = [], []
    body = gzip.decompress(raw) if gz else raw
    n = None
    for _ in range(repeat):
        t0 = time.perf_counter_ns()
        b = gzip.decompress(raw) if gz else raw
        t1 = time.perf_counter_ns()
        o = json.loads(b)
        t2 = time.perf_counter_ns()
        un.append((t1 - t0) / 1e6 if gz else 0.0)
        pa.append((t2 - t1) / 1e6)
        n = len(o) if isinstance(o, list) else None
    return un, pa, len(body), n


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
    per, errs = [], []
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
                un, pa, jb, n = measure(raw, gz, repeat)
            except (OSError, ValueError, EOFError) as x:
                errs.append(f"s{e['i']}: {x}")
                continue
            per.append({"i": e["i"], "ce": e.get("ce"), "wire_bytes": len(raw), "curl_size": e.get("size"), "json_bytes": jb, "seats": n,
                        "gunzip_ms": un, "parse_ms": pa, "time_total_s": e.get("time_total")})
    out = {"repeat": repeat, "errors": errs, **aggregate(per),
           "per_sample": [{k: v for k, v in s.items() if k not in ("gunzip_ms", "parse_ms")} for s in per]}
    (d / "decode.json").write_text(json.dumps(out, ensure_ascii=False))
    return out


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    print(json.dumps(run(sys.argv[1], sys.argv[2] if len(sys.argv) == 3 else None), ensure_ascii=False))
