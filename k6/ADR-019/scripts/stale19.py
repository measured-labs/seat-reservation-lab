#!/usr/bin/env python3
"""ADR-019 화면 나이 · 헛선점 계산(명세 M5 · Q/A 4 · 하네스 설계 §4 · 계약 INTERFACE.md §5).

    stale19.py <회차 폴더>   → <회차>/stale.json {false_hold, stale} 을 쓰고 같은 JSON을 표준 출력에

입력 = rows19.log(.gz — map19.js 행: k = v 표본 · m 고르는 맵 · h 선점 · r 해제).
- 좌석 상태 기록(바뀐 시각) = k6 쓰기 결과: 선점 201 → 팔림(시각 = 응답 받은 시각 t1) · 해제 204 → 빔(t1). 응답 받은 시각은 커밋보다 늦다(M5 한계 —
  늦음을 작게 잰다). 회차 시작 상태 = 모든 좌석 빔(시드 대조가 확인).
- 표본 v(받은 시각 t1 · 팔린 좌석 목록)마다, t1까지 한 번이라도 바뀐 좌석(touched)에 대해: 보인 값 ≠ t1의 실제 값이면
    · 다음 쓰기(응답이 t1 뒤)를 표본 받기 전에 보냈고(쓰기 t0 < 표본 t1) 그 값이 보인 값이면 '앞섬'(ahead — 그 쓰기의 응답 시간 [t0, t1] 안에 커밋이 있어
      표본이 먼저 볼 수 있다 · 늦음 아님 — 하네스 리뷰 K9: 표본 뒤에 보낸 쓰기는 앞섬 근거가 아니다)
    · 아니면 늦음 = t1 − (마지막 바뀐 시각)(그 좌석이 보인 값과 다른 값으로 바뀐 뒤 줄곧 다른 값이었다).
  한 번도 바뀌지 않은 좌석을 팔림으로 보이면 '설명 안 됨'(unexplained — k6가 모르는 쓰기)으로 센다.
  커밋 순서가 모호한 좌석(같은 좌석의 쓰기 구간이 겹쳐 마지막 커밋이 갈림 — DB 대조의 '모호'와 같은 규칙)은 늦음 판정에서 빼고 수를 ambiguous_seats로 적는다(루프 4 P3).
  겹친 쓰기(송신 · 응답 구간 [t0, t1]이 겹침 — 그 사이 커밋 순서를 응답 순서로 알 수 없다)가 있는 좌석은 겹침 시작(가장 이른 t0)부터 다음 겹치지 않는 쓰기의
  응답(t1)까지 받은 표본의 (표본, 좌석) 쌍을 늦음 판정에서 빼고 수를 overlap_excluded_pairs로 적는다(하네스 리뷰 루프 5 Opus 2 — 끝의 쓰기가 갈리지 않아
  좌석 전체가 모호는 아니어도 중간의 겹침이 늦음을 지어낸다).
- 지표: late_frac = 늦은 (표본, 좌석) ÷ touched (표본, 좌석) · late_ms p50 · p99(늦은 쌍만) · resp_late_ms p50 · p99(표본마다 가장 늦은 좌석 — 없으면 0).
- 헛선점 = SEAT_NOT_AVAILABLE ÷ 응답 받은 선점(201 · 409 — 하네스 리뷰 루프 2 L8: 상태 0 · 5xx는 '빈자리로 본 좌석이 이미 팔렸나'에 답하지 않아 분모에서 뺀다).
  회차 전체 h 행(예열 구간 포함 · 모든 셀 같은 방식) — 판정 구간만이 아니다."""
import bisect
import gzip
import json
import sys
import zlib
from pathlib import Path

# 산출물을 읽다 나는 손상 오류(하네스 리뷰 루프 6 codex 2): 잘린 gzip(EOFError) · 깨진 gzip(BadGzipFile ⊂ OSError · zlib.error) · UTF-8 아님(UnicodeDecodeError)
READ_ERRORS = (OSError, EOFError, zlib.error, UnicodeDecodeError)


class ArtifactCorrupt(Exception):
    """측정 산출물 손상 — args[0] = 파일 이름. summarize19가 하네스 무효 artifact-corrupt:<파일>로 바꾼다(요약기 예외 = summarize-failed가 아니다 — 재측정 상한에 탄다)."""


def pct(xs, q):
    """가장 가까운 순위 백분위(정렬 · ⌈q/100 × n⌉번째) — 빈 목록은 None."""
    if not xs:
        return None
    s = sorted(xs)
    k = max(1, -(-q * len(s) // 100))
    return s[min(len(s), int(k)) - 1]


def load_rows(path):
    """rows19.log(.gz) → 행 목록. k6 --log-format=json 줄의 msg가 행 JSON이다. 깨진 줄은 bad로 센다 · 파일 자체를 끝까지 못 읽으면(잘린 · 깨진 gzip ·
    UTF-8 아님) ArtifactCorrupt(파일 이름)."""
    p = Path(path)
    if not p.exists():
        gz = Path(str(p) + ".gz")
        p = gz if gz.exists() else p
    opener = gzip.open if str(p).endswith(".gz") else open
    rows, bad = [], 0
    try:
        with opener(p, "rt") as f:
            lines = f.read().splitlines()
    except READ_ERRORS as e:
        raise ArtifactCorrupt(p.name) from e
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            o = json.loads(line)
            msg = o.get("msg") if isinstance(o, dict) and "msg" in o else None
            r = json.loads(msg) if msg is not None else o
            if isinstance(r, dict) and "k" in r:
                rows.append(r)
            else:
                bad += 1
        except (ValueError, TypeError):
            bad += 1
    return rows, bad


def write_events(rows):
    """좌석 → [(t1 응답 받은 시각, 빔 여부, t0 보낸 시각)] 응답 시각순 — 선점 201 = 팔림(False) · 해제 204 = 빔(True)."""
    ev = {}
    for r in rows:
        if r.get("k") == "h" and r.get("s") == 201:
            ev.setdefault(r["seat"], []).append((r["t1"], False, r.get("t0", r["t1"])))
        elif r.get("k") == "r" and r.get("s") == 204:
            ev.setdefault(r["seat"], []).append((r["t1"], True, r.get("t0", r["t1"])))
    for v in ev.values():
        v.sort()
    return ev


def last_writes(evs):
    """좌석 하나의 쓰기 [(t1, 빔 여부, t0)] → 마지막으로 커밋됐을 수 있는 쓰기들의 결과(빔 여부) 집합: 같은 좌석의 다른 쓰기 중 그 응답(t1) 뒤에 보낸(t0) 것이 없는 쓰기.
    집합 원소가 둘이면 커밋 순서가 모호하다(겹친 쓰기 — 하네스 리뷰 루프 3 codex 4 · summarize19.write_record_check와 같은 규칙)."""
    return {avail for (t1, avail, _t0) in evs if not any(b[2] > t1 for b in evs)}


def ambiguous_seats(events):
    """write_events() → 커밋 순서가 모호한 좌석 집합(last_writes 원소 둘)."""
    return {seat for seat, evs in events.items() if len(last_writes(evs)) > 1}


def overlap_spans(evs):
    """좌석 하나의 쓰기 [(t1, 빔 여부, t0)] → 늦음 판정에서 뺄 구간 [(시작, 끝)](하네스 리뷰 루프 5 Opus 2): 송신 · 응답 구간 [t0, t1]이 겹치는(다음 쓰기의 t0 < 앞 쓰기들의
    가장 늦은 t1) 쓰기 묶음마다 (묶음의 가장 이른 t0, 다음 묶음 첫 쓰기의 t1 — 없으면 무한대). 쓰기 하나뿐인 묶음은 구간이 없다."""
    ws = sorted(evs, key=lambda e: (e[2], e[0]))
    groups, cur, end = [], [], None
    for e in ws:
        if cur and e[2] < end:
            cur.append(e)
            end = max(end, e[0])
        else:
            if cur:
                groups.append(cur)
            cur, end = [e], e[0]
    if cur:
        groups.append(cur)
    out = []
    for i, g in enumerate(groups):
        if len(g) > 1:
            out.append((min(e[2] for e in g), groups[i + 1][0][0] if i + 1 < len(groups) else float("inf")))
    return out


def stale(samples, events):
    """samples = [{t1, sold:[…]}] · events = write_events(). 반환 = 집계 dict(모듈 머리말).
    커밋 순서가 모호한 좌석(ambiguous_seats — 겹친 쓰기)은 응답 순서가 실제 좌석 상태 순서가 아닐 수 있어 늦음 판정에서 뺀다(하네스 리뷰 루프 4 P3 ·
    DB 대조와 같은 좌석) — 제외 좌석 수 = ambiguous_seats."""
    amb = ambiguous_seats(events)
    events = {s: v for s, v in events.items() if s not in amb}
    times = {s: [e[0] for e in v] for s, v in events.items()}
    spans = {s: sp for s, v in events.items() if (sp := overlap_spans(v))}   # 겹친 쓰기 구간(루프 5 Opus 2)
    late, resp_late = [], []
    touched = ahead = unexplained = n_samples = excluded = 0
    for v in samples:
        if v.get("sold") is None:
            continue
        n_samples += 1
        t, sold = v["t1"], set(v["sold"])
        worst = 0.0
        for seat, evs in events.items():
            if seat in spans and any(a <= t < b for a, b in spans[seat]):
                excluded += 1   # 겹친 쓰기 뒤 다음 겹치지 않는 쓰기의 응답 전 — 좌석 값을 응답 순서로 정할 수 없다
                continue
            k = bisect.bisect_right(times[seat], t)
            shown_avail = seat not in sold
            if k == 0:
                if not shown_avail:   # 아직 응답 전인 좌석을 팔림으로 — 표본 받기 전에 보낸 선점이면 앞섬
                    if evs[0][1] is False and evs[0][2] < t:
                        ahead += 1
                    else:
                        unexplained += 1
                continue
            touched += 1
            if evs[k - 1][1] == shown_avail:
                continue
            if k < len(evs) and evs[k][1] == shown_avail and evs[k][2] < t:
                ahead += 1
                continue
            d = t - evs[k - 1][0]
            late.append(d)
            worst = max(worst, d)
        unexplained += len([s for s in sold if s not in events and s not in amb])
        resp_late.append(worst)
    return {"samples": n_samples, "ambiguous_seats": len(amb), "overlap_seats": len(spans), "overlap_excluded_pairs": excluded, "touched_pairs": touched, "late_pairs": len(late), "ahead_pairs": ahead, "unexplained": unexplained,
            "late_frac": (len(late) / touched) if touched else None, "late_ms_p50": pct(late, 50), "late_ms_p99": pct(late, 99),
            "resp_late_ms_p50": pct(resp_late, 50), "resp_late_ms_p99": pct(resp_late, 99)}


def false_hold(rows, step=None):
    """헛선점 = SEAT_NOT_AVAILABLE ÷ 응답 받은 선점(201 · 409 — h 행 · step을 주면 그 계단만). attempts = h 행 전부(선점 시도 0 = no-holds) ·
    failed = 상태 0 · 5xx(분모에서 뺌) · other = 그 밖 409 · 4xx."""
    hs = [r for r in rows if r.get("k") == "h" and (step is None or r.get("st") == step)]
    n = len(hs)
    resp = sum(1 for r in hs if r.get("s") in (201, 409))
    ok = sum(1 for r in hs if r.get("s") == 201)
    na = sum(1 for r in hs if r.get("s") == 409 and r.get("c") == "SEAT_NOT_AVAILABLE")
    failed = sum(1 for r in hs if r.get("s") == 0 or (isinstance(r.get("s"), (int, float)) and r["s"] >= 500))
    return {"attempts": n, "responded": resp, "failed": failed, "ok": ok, "not_available": na, "other": n - ok - na - failed,
            "ratio": (na / resp) if resp else None}


def run(rep_dir):
    d = Path(rep_dir)
    rows, bad = load_rows(d / "rows19.log")
    samples = [r for r in rows if r.get("k") == "v"]
    out = {"bad_rows": bad, "false_hold": false_hold(rows), "stale": stale(samples, write_events(rows)) if samples else None}
    (d / "stale.json").write_text(json.dumps(out, ensure_ascii=False))
    return out


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    print(json.dumps(run(sys.argv[1]), ensure_ascii=False))
