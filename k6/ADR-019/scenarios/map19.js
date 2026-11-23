// ADR-019 시나리오 map19(측정 명세 docs/plans/2026-11-22/adr-019-measurement · 하네스 설계 §4 · 계약 k6/ADR-019/INTERFACE.md §3).
// 모든 값은 환경변수(run19.sh가 plan19.py --render의 k6.env + BASE_URL · OUT_DIR · CLOCK_OFFSET_MS를 넘긴다 — 기본값에 기대지 않는다).
//   보는 사용자(view<i>): 계단 i마다 constant-arrival-rate(STEPS[i]/s · STEP_S초 · 시작 = i × STEP_S) — GET /api/schedules/{s}/seats.
//     resource(자원 계단)는 계단 하나(목표 부하 T) · tfind(T 찾기)는 도착률 계단 여럿 · sse는 계단 없음(고르는 사용자만 — 저속 쓰기).
//     ACCEPT_GZIP=1이면 Accept-Encoding: gzip · 0이면 그 머리를 보내지 않는다. 응답은 계단별 지표로만 모은다(INTERFACE §3.1 — 요청마다 줄을 쓰지 않는다).
//     화면 나이 표본(SAMPLE_EVERY > 0): 반복 번호 mod SAMPLE_EVERY == 0인 응답을 파싱해 '팔린 좌석 id + 받은 시각'을 한 줄(k:'v')로 남긴다.
//   고르는 사용자(pick): W_RATE/s · 단계 전체 — 맵 조회(k:'m') → 생각 시간 U[THINK_MIN_S, THINK_MAX_S] → 맵에서 빈자리로 본 좌석 중 앞쪽 PICK_TOP_K개 가운데 하나 →
//     POST …/seats/{seatId}/hold(사용자 = USER_BASE + 반복 번호 — 1인 한도 2에 걸리지 않게)(k:'h') → 성공이고 해제 몫(RELEASE_FRAC)이면 U[REL_MIN_S, REL_MAX_S] 뒤
//     DELETE /api/holds/{holdId}(k:'r'). 생각 시간 · 좌석 고르기 · 해제 여부 · 해제 지연은 반복 번호 시드(SEED|STAGE|REP|pick|it)로 결정적이다.
// 시각: srv = PC ms + CLOCK_OFFSET_MS(서버 시계 — DB 덤프 · 로그와 같은 축). 행 기록 = console.log(JSON 한 줄) → run19.sh `--log-format=json --console-output=<회차>/rows19.log`.
// 실패(상태 0 · 5xx)는 다시 보내지 않는다.
import http from 'k6/http';
import { sleep } from 'k6';
import exec from 'k6/execution';
import { Counter, Trend } from 'k6/metrics';
import { fnv1a, mulberry32 } from '../../ADR-014/scenarios/lib14.js';

const E = (k) => {
  const v = __ENV[k];
  if (v === undefined) throw new Error(`환경변수 ${k} 없음(run19.sh가 plan19 --render k6.env를 넘긴다)`);
  return v;
};
const N = (k) => Number(E(k));
const BASE_URL = E('BASE_URL');
const OUT_DIR = E('OUT_DIR');
const OFF = N('CLOCK_OFFSET_MS');
const STAGE = E('STAGE');
const CELL = E('CELL');
const REP = E('REP');
const SCHEDULE = N('SCHEDULE');
const SEATS = N('SEATS');
const GZIP = E('ACCEPT_GZIP') === '1';
const STEPS = E('STEPS') === '' ? [] : E('STEPS').split(',').map(Number);
const STEP_S = N('STEP_S');
const WARM_MS = N('STEP_WARM_S') * 1000;
const W = N('W_RATE');
const THINK = [N('THINK_MIN_S'), N('THINK_MAX_S')];
const TOP_K = N('PICK_TOP_K');
const REL_FRAC = N('RELEASE_FRAC');
const REL = [N('REL_MIN_S'), N('REL_MAX_S')];
const SAMPLE_EVERY = N('SAMPLE_EVERY');
const USER_BASE = N('USER_BASE');
const SEED = E('SEED');
const GRACE_S = N('GRACE_S');
const REQ_TIMEOUT_S = N('REQ_TIMEOUT_S');      // 요청 시간 상한(plan19 K6_REQ_TIMEOUT_S — 요청마다 명시)
const TMO_MS = N('TMO_EVIDENCE_MS');           // 상태 0 중 이만큼 걸린 것 = 시간 초과(서버 쪽 근거 — view_tmo_<i>)
const VIEW_VUS = E('VIEW_VUS') === '' ? [] : E('VIEW_VUS').split(',').map((x) => x.split(':').map(Number));
const PICK_VUS = E('PICK_VUS').split(':').map(Number);
if (!['resource', 'tfind', 'sse', 'warmup'].includes(STAGE)) throw new Error(`STAGE ${STAGE}`);
if (VIEW_VUS.length !== STEPS.length) throw new Error('VIEW_VUS 개수 ≠ STEPS 개수');
for (let i = 1; i < STEPS.length; i++) if (!(STEPS[i] > STEPS[i - 1])) throw new Error('STEPS는 오름차순');

const LOAD_S = STEP_S * Math.max(1, STEPS.length);
const srvNow = () => Date.now() + OFF;
const MAP_URL = `${BASE_URL}/api/schedules/${SCHEDULE}/seats`;
const MAP_HEADERS = GZIP ? { 'Accept-Encoding': 'gzip' } : {};

// 계단별 지표(INTERFACE §3.1) — 판정 표본은 계단 시작 + STEP_WARM_S 뒤에 보낸 요청만(view_ms — 보낸 시각 기준 · 하네스 리뷰 K13) · 수는 모두(view_n · 분류)
const M = STEPS.map((_, i) => ({
  ms: new Trend(`view_ms_${i}`, true), ttfb: new Trend(`view_ttfb_${i}`, true), cl: new Trend(`view_cl_${i}`),
  n: new Counter(`view_n_${i}`), ok: new Counter(`view_ok_${i}`), s5: new Counter(`view_5xx_${i}`), conn: new Counter(`view_conn_${i}`),
  oth: new Counter(`view_oth_${i}`), tmo: new Counter(`view_tmo_${i}`), judged: new Counter(`view_judged_${i}`), gz: new Counter(`view_gzip_${i}`),
}));
const pickMapMs = new Trend('pick_map_ms', true);

const scenarios = {};
const thresholds = {};
STEPS.forEach((r, i) => {
  scenarios[`view${i}`] = {
    executor: 'constant-arrival-rate', rate: r, timeUnit: '1s', duration: `${STEP_S}s`, startTime: `${i * STEP_S}s`,
    preAllocatedVUs: VIEW_VUS[i][0], maxVUs: VIEW_VUS[i][1], gracefulStop: `${GRACE_S}s`, exec: 'view', tags: { step: String(i) },
  };
  // 시나리오별 반복 · 보내지 못한 반복 수를 요약에 남기려고(계획 대 기록 대조 · 오류율) 하위 지표를 만든다 — 판정 아님
  thresholds[`iterations{scenario:view${i}}`] = ['count>=0'];
  thresholds[`dropped_iterations{scenario:view${i}}`] = ['count>=0'];
  thresholds[`data_received{scenario:view${i}}`] = ['count>=0'];
});
if (W > 0) {
  scenarios.pick = {
    executor: 'constant-arrival-rate', rate: W, timeUnit: '1s', duration: `${LOAD_S}s`, preAllocatedVUs: PICK_VUS[0], maxVUs: PICK_VUS[1],
    gracefulStop: `${GRACE_S}s`, exec: 'pick',
  };
  thresholds['iterations{scenario:pick}'] = ['count>=0'];
  thresholds['dropped_iterations{scenario:pick}'] = ['count>=0'];
}

export const options = {
  scenarios,
  thresholds,
  summaryTrendStats: ['min', 'med', 'avg', 'p(50)', 'p(90)', 'p(99)', 'max', 'count'],
  systemTags: ['status', 'method', 'name', 'scenario', 'error_code', 'expected_response'],
};

const log = (o) => console.log(JSON.stringify(o));
const hdr = (res, k) => {
  const h = res.headers || {};
  for (const key of Object.keys(h)) if (key.toLowerCase() === k) return h[key];
  return null;
};

export function view() {
  const i = Number(exec.scenario.name.slice(4));
  const m = M[i];
  const it = exec.scenario.iterationInTest;
  const sample = SAMPLE_EVERY > 0 && it % SAMPLE_EVERY === 0;
  const tSend = Date.now();
  const t0 = tSend + OFF;
  const res = http.get(MAP_URL, { headers: MAP_HEADERS, responseType: sample ? 'text' : 'none', timeout: `${REQ_TIMEOUT_S}s`, tags: { name: 'map' } });
  const t1 = srvNow();
  m.n.add(1);
  const ce = hdr(res, 'content-encoding');
  const clh = hdr(res, 'content-length');
  if (res.status === 200) {
    m.ok.add(1);
    if (ce === 'gzip') m.gz.add(1);
    if (clh !== null) m.cl.add(Number(clh));
    if (tSend - exec.scenario.startTime >= WARM_MS) {
      m.ms.add(res.timings.duration);
      m.ttfb.add(res.timings.waiting);
      m.judged.add(1);
    }
  } else if (res.status === 0) {
    m.conn.add(1);
    if (Date.now() - tSend >= TMO_MS) m.tmo.add(1);
  }
  else if (res.status >= 500) m.s5.add(1);
  else m.oth.add(1);
  if (sample) {
    // ss = 시나리오 시작(서버 ms) — 예정 송신 = ss + it ÷ 도착률(송신 지연 · 하네스 리뷰 K12)
    const row = { k: 'v', st: i, it, ss: exec.scenario.startTime + OFF, t0, t1, s: res.status, ce, cl: clh === null ? null : Number(clh), n: null, sold: null };
    if (res.status === 200) {
      try {
        const seats = JSON.parse(res.body);
        row.n = seats.length;
        row.sold = [];
        for (const x of seats) if (!x.available) row.sold.push(x.seatId);
      } catch (e) {
        row.err = 'parse';
      }
    }
    log(row);
  }
}

export function pick() {
  const it = exec.scenario.iterationInTest;
  const t00 = exec.scenario.startTime;
  const stepOf = (pcMs) => (STEPS.length ? Math.min(STEPS.length - 1, Math.floor((pcMs - t00) / (STEP_S * 1000))) : 0);
  const r = mulberry32(fnv1a(`${SEED}|${STAGE}|${REP}|pick|${it}`));
  const think = THINK[0] + r() * (THINK[1] - THINK[0]);
  const u = r();
  const release = r() < REL_FRAC;
  const relDelay = REL[0] + r() * (REL[1] - REL[0]);
  const user = USER_BASE + it;
  const m0 = srvNow();
  const res = http.get(MAP_URL, { headers: MAP_HEADERS, responseType: 'text', timeout: `${REQ_TIMEOUT_S}s`, tags: { name: 'pick_map' } });
  const m1 = srvNow();
  pickMapMs.add(res.timings.duration);
  let cand = [];
  let n = null;
  if (res.status === 200) {
    try {
      const seats = JSON.parse(res.body);
      n = seats.length;
      for (const x of seats) {
        if (x.available) {
          cand.push(x.seatId);
          if (cand.length >= TOP_K) break;
        }
      }
    } catch (e) {
      cand = [];
    }
  }
  log({ k: 'm', st: stepOf(Date.now()), it, ss: exec.scenario.startTime + OFF, u: user, t0: m0, t1: m1, s: res.status, n, cand: cand.length });
  if (cand.length === 0) return;
  const seat = cand[Math.floor(u * cand.length)];
  sleep(think);
  const h0 = srvNow();
  const el = Date.now() - t00;
  const st = stepOf(Date.now());
  const hr = http.post(`${BASE_URL}/api/schedules/${SCHEDULE}/seats/${seat}/hold`, null, { headers: { 'X-User-Id': String(user) }, timeout: `${REQ_TIMEOUT_S}s`, tags: { name: 'hold' } });
  const h1 = srvNow();
  let code = null;
  let hid = null;
  if (hr.status === 201) {
    try { hid = JSON.parse(hr.body).holdId; } catch (e) { hid = null; }
  } else {
    try { code = JSON.parse(hr.body).code; } catch (e) { code = null; }
  }
  log({ k: 'h', st, el, it, u: user, seat, tm: m1, t0: h0, t1: h1, s: hr.status, c: code, hid, ms: hr.timings.duration, rel: release && hid !== null });
  if (!(release && hid !== null)) return;
  sleep(relDelay);
  const r0 = srvNow();
  const rr = http.del(`${BASE_URL}/api/holds/${hid}`, null, { headers: { 'X-User-Id': String(user) }, timeout: `${REQ_TIMEOUT_S}s`, tags: { name: 'release' } });
  const r1 = srvNow();
  let rc = null;
  if (rr.status !== 204) { try { rc = JSON.parse(rr.body).code; } catch (e) { rc = null; } }
  log({ k: 'r', st: stepOf(Date.now()), it, u: user, seat, hid, t0: r0, t1: r1, s: rr.status, c: rc, ms: rr.timings.duration });
}

export function handleSummary(data) {
  return {
    [`${OUT_DIR}/k6-summary.json`]: JSON.stringify(data),
    stdout: `map19 ${STAGE} ${CELL} rep${REP} done\n`,
  };
}
