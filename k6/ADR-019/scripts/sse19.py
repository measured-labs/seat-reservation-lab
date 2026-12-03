#!/usr/bin/env python3
"""ADR-019 SSE 클라이언트 · 전파 지연(Q/A 7 · 11 · 20 · 하네스 설계 §5 · 계약 INTERFACE.md §7). 표준 라이브러리만(asyncio — PC에서 돈다).

    sse19.py run --url <BASE_URL> --schedule 1 --conns N --rate C --open-timeout S --out <회차> --offset-ms OFF --stop-file F --max-s M
        연결 N개를 초당 C개로 천천히 연다(첫 맵 폭주를 피함). 연결마다 머리 · 첫 snapshot 도착 시각 · 크기 · change 도착 시각과 좌석을 기록한다.
        모든 연결이 첫 맵을 받았거나(또는 실패) open-timeout이 지나면 <회차>/sse-opened.json을 쓴다(run19.sh가 그 뒤 저속 쓰기를 시작한다).
        stop-file이 생기거나 max-s가 지나면 모두 닫고 <회차>/sse-conns.jsonl · sse-frames.jsonl.gz를 쓴다.
    sse19.py analyze <회차>   → 전파 지연 집계 JSON(rows19.log의 쓰기 + sse 기록) — summarize19.py가 같은 함수(propagation)를 부른다

시각 = PC ms + offset(서버 시계 — map19.js 행과 같은 축). 전파 지연 = change 도착 시각 − 그 좌석 쓰기 응답 받은 시각(쓰기 응답이 커밋보다 늦어 음수가 나올 수 있다 — 그대로 둔다)."""
import argparse
import asyncio
import bisect
import gzip
import json
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from stale19 import READ_ERRORS, ArtifactCorrupt, load_rows, pct  # noqa: E402


class Conn:
    def __init__(self, c):
        self.c, self.t_open, self.t_hdr, self.status, self.t_snap, self.snap_bytes = c, None, None, None, None, None
        self.n_change, self.n_ping, self.err, self.t_close, self.frames = 0, 0, None, None, []

    def row(self):
        return {"c": self.c, "t_open": self.t_open, "t_hdr": self.t_hdr, "status": self.status, "t_snap": self.t_snap, "snap_bytes": self.snap_bytes,
                "n_change": self.n_change, "n_ping": self.n_ping, "err": self.err, "t_close": self.t_close}


def parse_events(buf, start, scan=None):
    """buf(bytearray)에서 완결된 SSE 이벤트들(빈 줄로 끝남)을 꺼낸다 → ([(event, data bytes)], 남은 시작 위치). 주석 줄(':ping')은 event ':'.
    scan = 빈 줄을 찾기 시작할 위치(앞에서 이미 찾아 본 곳은 다시 보지 않는다 — 700KB snapshot을 조각마다 처음부터 훑지 않게). 없으면 start."""
    out = []
    scan = start if scan is None else max(start, scan)
    while True:
        j = buf.find(b"\n\n", scan)
        if j < 0:
            return out, start
        block = bytes(buf[start:j])
        start = scan = j + 2
        name, data = None, []
        for line in block.split(b"\n"):
            if line.startswith(b"event:"):
                name = line[6:].strip().decode()
            elif line.startswith(b"data:"):
                data.append(line[5:])
            elif line.startswith(b":"):
                name = name or ":"
        out.append((name, b"\n".join(data)))


async def one(conn, host, port, path, now, stop):
    conn.t_open = now()
    writer = None
    try:
        reader, writer = await asyncio.open_connection(host, port, limit=1 << 24)
        writer.write(f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nAccept: text/event-stream\r\nConnection: keep-alive\r\n\r\n".encode())
        await writer.drain()
        line = await reader.readline()
        conn.status = int(line.split()[1]) if len(line.split()) > 1 else None
        chunked = False
        while True:
            h = await reader.readline()
            if h in (b"\r\n", b"\n", b""):
                break
            if h.lower().startswith(b"transfer-encoding:") and b"chunked" in h.lower():
                chunked = True
        conn.t_hdr = now()
        if conn.status != 200:
            conn.err = f"http {conn.status}"
            return
        buf, pos = bytearray(), 0
        while not stop.is_set():
            if chunked:
                sz = await reader.readline()
                if not sz:
                    conn.err = "eof"
                    return
                n = int(sz.split(b";")[0].strip() or b"0", 16)
                if n == 0:
                    conn.err = "end"
                    return
                piece = await reader.readexactly(n)
                await reader.readexactly(2)
            else:
                piece = await reader.read(1 << 16)
                if not piece:
                    conn.err = "eof"
                    return
            scan = max(pos, len(buf) - 1)
            buf += piece
            evs, pos = parse_events(buf, pos, scan)
            if evs:
                t = now()
                for name, data in evs:
                    if name == "snapshot":
                        conn.t_snap, conn.snap_bytes = t, len(data)
                    elif name == "change":
                        conn.n_change += 1
                        conn.frames.append((t, [[x["seatId"], bool(x["available"])] for x in json.loads(data)]))
                    elif name == ":":
                        conn.n_ping += 1
                if pos > (1 << 20):
                    del buf[:pos]
                    pos = 0
    except asyncio.CancelledError:
        pass
    except (OSError, ValueError, asyncio.IncompleteReadError) as e:
        conn.err = f"{type(e).__name__}: {e}"[:200]
    except Exception as e:   # noqa: BLE001 — 파싱 · 형식 예외(change 원소 키 누락 KeyError · TypeError 등)도 연결 기록에 남긴다(하네스 리뷰 루프 3 codex 5 → sse-client-error)
        conn.err = f"{type(e).__name__}: {e}"[:200]
    finally:
        conn.t_close = now()
        if writer is not None:
            writer.close()


async def run(a):
    off = float(a.offset_ms)
    now = lambda: time.time() * 1000 + off  # noqa: E731
    u = urlparse(a.url)
    host, port = u.hostname, u.port or 80
    path = f"/api/schedules/{a.schedule}/seats/stream"
    out = Path(a.out)
    stop = asyncio.Event()
    conns, tasks = [Conn(i) for i in range(a.conns)], []
    t_start = time.monotonic()
    for c in conns:
        tasks.append(asyncio.create_task(one(c, host, port, path, now, stop)))
        await asyncio.sleep(1.0 / a.rate)
    t_all_sent = now()
    deadline = time.monotonic() + a.open_timeout
    while time.monotonic() < deadline and any(c.t_snap is None and c.t_close is None for c in conns):
        await asyncio.sleep(0.2)
    ready = sum(1 for c in conns if c.t_snap is not None and c.t_close is None)
    (out / "sse-opened.json").write_text(json.dumps({"t_ms": now(), "t_all_sent": t_all_sent, "conns": a.conns, "ready": ready,
                                                     "failed": sum(1 for c in conns if c.t_close is not None),
                                                     "timeout": any(c.t_snap is None and c.t_close is None for c in conns)}))
    stop_file = Path(a.stop_file)
    while not stop_file.exists() and time.monotonic() - t_start < a.max_s:
        await asyncio.sleep(0.2)
    stop.set()
    for t in tasks:
        t.cancel()
    task_errors(conns, await asyncio.gather(*tasks, return_exceptions=True))
    with open(out / "sse-conns.jsonl", "w") as f:
        for c in conns:
            f.write(json.dumps(c.row()) + "\n")
    with gzip.open(out / "sse-frames.jsonl.gz", "wt") as f:
        for c in conns:
            for t, s in c.frames:
                f.write(json.dumps({"c": c.c, "t": t, "s": s}) + "\n")


def task_errors(conns, results):
    """gather(return_exceptions=True) 결과의 태스크 예외(취소 제외)를 그 연결의 err로 남긴다(하네스 리뷰 루프 3 codex 5 — 조용히 버리지 않는다).
    이미 적힌 사유는 덮지 않는다. 'task <예외 이름>: …' → summarize19.sse_side = client(sse-client-error)."""
    for c, r in zip(conns, results):
        if isinstance(r, BaseException) and not isinstance(r, asyncio.CancelledError) and not c.err:
            c.err = f"task {type(r).__name__}: {r}"[:200]


def writes_of(rows):
    """쓰기 결과 → [(좌석, 바뀐 뒤 빔 여부, 보낸 시각 t0, 받은 시각 t1)] — 선점 201 · 해제 204."""
    out = []
    for r in rows:
        if r.get("k") == "h" and r.get("s") == 201:
            out.append((r["seat"], False, r["t0"], r["t1"]))
        elif r.get("k") == "r" and r.get("s") == 204:
            out.append((r["seat"], True, r["t0"], r["t1"]))
    return sorted(out, key=lambda w: w[2])


def propagation(conns, frames, writes):
    """conns = [{c, t_snap, t_close}] · frames = [{c, t, s:[[좌석, 빔]…]}] · writes = writes_of().
    연결 c가 쓰기 w를 받아야 하는 조건 = 첫 맵을 w 송신(t0) 전에 받았고 w 응답(t1) 전에 닫히지 않았다.
    찾기 = c의 그 좌석 change 중 t0 이후 · 같은 좌석에 같은 값을 다시 쓰는 다음 쓰기의 송신 전(없으면 끝까지) 처음으로 w의 값을 실은 것 → 지연 = 그 도착 − t1
    (그 창 안의 같은 값 change는 w 말고는 낼 쓰기가 없다 — 사이의 다른 값 쓰기와 응답 순서가 엇갈려도 w에 붙는다).
    못 찾으면: 그 창 안에 그 좌석 change가 있었으면 '합쳐짐'(coalesced — 보내기 전에 다음 값으로 덮임) · 아예 없으면 '놓침'(missed)."""
    per = {}
    for f in frames:
        d = per.setdefault(f["c"], {})
        for seat, avail in f["s"]:
            d.setdefault(seat, []).append((f["t"], avail))
    for d in per.values():
        for v in d.values():
            v.sort()
    nxt = {}
    by_seat = {}
    for w in writes:
        by_seat.setdefault(w[0], []).append(w)
    for ws in by_seat.values():
        for i, a in enumerate(ws):
            b = next((x for x in ws[i + 1:] if x[1] == a[1]), None)
            if b is not None:
                nxt[id(a)] = b[2]
    lat, expected, missed, coalesced = [], 0, 0, 0
    for c in conns:
        if c.get("t_snap") is None:
            continue
        d = per.get(c["c"], {})
        for w in writes:
            seat, avail, t0, t1 = w
            if not (c["t_snap"] <= t0 and (c.get("t_close") is None or c["t_close"] >= t1)):
                continue
            expected += 1
            end = nxt.get(id(w), float("inf"))
            evs = d.get(seat, [])
            k = bisect.bisect_left(evs, (t0, False))
            found = seen = False
            while k < len(evs) and evs[k][0] < end:
                seen = True
                if evs[k][1] == avail:
                    lat.append(evs[k][0] - t1)
                    found = True
                    break
                k += 1
            if not found:
                if seen:
                    coalesced += 1
                else:
                    missed += 1
    return {"expected": expected, "delivered": len(lat), "coalesced": coalesced, "missed": missed,
            "miss_frac": (missed / expected) if expected else None, "lat_ms_p50": pct(lat, 50), "lat_ms_p99": pct(lat, 99),
            "lat_ms_max": max(lat) if lat else None}


def load_sse(rep_dir):
    """sse-conns.jsonl · sse-frames.jsonl.gz → (연결 목록, 프레임 목록). 잘린 · 깨진 파일(gzip · UTF-8 · JSON 줄 · 객체 아닌 줄)은
    ArtifactCorrupt(파일 이름 — 하네스 리뷰 루프 6 codex 2)."""
    d = Path(rep_dir)

    def objs(name, read):
        try:
            out = [json.loads(x) for x in read().splitlines() if x.strip()]
        except READ_ERRORS + (ValueError,) as e:
            raise ArtifactCorrupt(name) from e
        if not all(isinstance(x, dict) for x in out):
            raise ArtifactCorrupt(name)
        return out

    def frames_text():
        with gzip.open(d / "sse-frames.jsonl.gz", "rt") as f:
            return f.read()
    return objs("sse-conns.jsonl", (d / "sse-conns.jsonl").read_text), objs("sse-frames.jsonl.gz", frames_text)


def analyze(rep_dir):
    conns, frames = load_sse(rep_dir)
    rows, _ = load_rows(Path(rep_dir) / "rows19.log")
    ready = [c for c in conns if c.get("t_snap") is not None]
    snap_ms = [c["t_snap"] - c["t_open"] for c in ready]
    return {"conns": len(conns), "ready": len(ready), "errors": sum(1 for c in conns if c.get("err") not in (None,) and c.get("t_snap") is None),
            "snap_ms_p50": pct(snap_ms, 50), "snap_ms_p99": pct(snap_ms, 99), "snap_bytes_p50": pct([c["snap_bytes"] for c in ready], 50),
            "propagation": propagation(conns, frames, writes_of(rows))}


def main(argv):
    if argv[1:2] == ["analyze"] and len(argv) == 3:
        print(json.dumps(analyze(argv[2]), ensure_ascii=False))
        return 0
    if argv[1:2] != ["run"]:
        print(__doc__, file=sys.stderr)
        return 2
    p = argparse.ArgumentParser()
    for k in ("--url", "--out", "--stop-file"):
        p.add_argument(k, required=True)
    p.add_argument("--schedule", type=int, default=1)
    p.add_argument("--conns", type=int, required=True)
    p.add_argument("--rate", type=float, required=True)
    p.add_argument("--open-timeout", type=float, required=True)
    p.add_argument("--offset-ms", type=float, default=0.0)
    p.add_argument("--max-s", type=float, required=True)
    asyncio.run(run(p.parse_args(argv[2:])))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
