#!/usr/bin/env bash
# ADR-019 회차 실행기 — 회차 하나(하네스 설계 §3 · §4(재합의 3) · 계약 k6/ADR-019/INTERFACE.md): 자원 계단 resource = (셀, 앱 CPU c, 회차) · SSE sse = 연결 계단 하나 ·
#   T 찾기 tfind = none-gzip × 최대 계단 앱 CPU의 조회 도착률 계단 1벌(dry-run 도구 — --smoke만). ADR-018 run18.sh의 방식을 따른다(동결 · 해시 · 배포 ·
#   이미지 고정 · 시계 차 · 덤프 · 무효 사유 · 결과 폴더) — 파일은 ADR-019용이다. 흐름:
#   내리기(이 프로젝트 컨테이너 · 볼륨) → 이미지 확인(앱 · DB · Redis) → 기동(compose.map19.yml — 셀 손잡이 · 응답 압축) → health → 앱 1개 확인 →
#   reset(1 × 1만 석) → 예열(map19 warmup) → 시드 reset(1 × 1만 석 — 캐시 · Redis · SSE도 비워진다) → 시계 차 → 시드 확인 · 설정 수집 · 실효 설정 대조(plan19 --config-check) →
#   표본기(docker stats 1초 · PC 5초) → 스냅숏 before → 부하(resource · tfind = map19 · sse = sse19 연결 → 저속 쓰기 map19) → 스냅숏 after → 정합성 → DB 덤프 → 로그 →
#   compose 내리기(볼륨까지 — Redis 값도 회차마다 비움) → 해제 · 파싱 측정(decode19 — resource) → 판정(summarize19.py --rep → status).
#   앱 CPU = compose APP_CPUS(plan19 --render의 res — resource는 --cpus 계단 값 · sse · tfind는 최대 계단) · 실효 값은 NanoCpus · system.cpu.count로 대조(설정 대조).
#
#   scripts/run19.sh --sha <SHA> --images <images.json> --stage resource|sse|tfind --cell <셀> --rep <k> --id <캠페인 id> [--cpus c(resource 필수)] [--attempt n]
#       [--k6-bin k6] [--worktree] [--results-root <폴더>] [--dry-run] [--simulate] [--smoke [--over '<json>']] [--local]
#   scripts/run19.sh --prepare-image --sha <SHA> --out <images.json> [--worktree] [--local]   (앱 이미지 빌드(없을 때만) · DB · Redis 받기 → 이미지 ID 고정)
#   scripts/run19.sh --down --sha <SHA> [--worktree] [--local]                               (이 프로젝트 스택 · 볼륨 내리기 — campaign19.sh 끝)
#     --smoke  = 측정 전 고정 값을 정하는 스모크(FIXED 관문 예외 · id는 smoke19-로 시작 · 캠페인 안에서는 거부 · --over = plan19 --render --over).
#     --local  = 이 PC의 docker로(.164 대신 — 로컬 검증 전용 · --smoke --worktree 필요): ssh를 로컬 셸로 바꾸는 감싸개를 PATH 앞에 둔다(배포 폴더 = $LOCAL19_HOME/<REMOTE_BASE>) ·
#                compose 프로젝트 = seatlab19local(다른 프로젝트를 건드리지 않는다) · db 포트 공개를 뺀다(compose.local19.yml). 환경 LOCAL19_HOME(필수).
#     --stage tfind는 --smoke(또는 --dry-run · --simulate)로만 — 값을 정하는 도구라 캠페인 단계가 아니다.
#     결과 = <results-root 기본 k6/ADR-019/results>/<id>/<단계>/<자리>/rep<k>/(자리 = resource <셀>/c<앱 CPU> · 그 밖 <셀>) · --attempt n(>1)은 앞 시도를 rep<k>.attempt<n−1>로 옮긴다.
#   status: ok · invalid:<사유,…> · defect:consistency(정합성 위반 — 재측정하지 않음 · 멈추고 보고). plan19.py FIXED가 False면 실제 실행을 거부한다(--dry-run · --simulate · --smoke만).
set -uo pipefail

if [[ "${RUN19_FROZEN:-0}" != 1 ]]; then
  src="$(cd "$(dirname "$0")" && pwd)"; repo="$(cd "$src/../../.." && pwd)"
  HH_SRC="$(bash "$src/hhash19.sh" "$repo")" || { echo "하네스 해시 실패($repo)" >&2; exit 2; }
  [[ -z "${HARNESS_HASH19:-}" || "$HH_SRC" == "$HARNESS_HASH19" ]] || { echo "하네스 해시 $HH_SRC ≠ 캠페인 동결본 $HARNESS_HASH19" >&2; exit 2; }
  frozen="$(mktemp -d)"
  mkdir -p "$frozen/k6/ADR-019" "$frozen/k6/ADR-014" "$frozen/k6/ADR-009"
  cp -r "$src" "$frozen/k6/ADR-019/scripts" && cp -r "$repo/k6/ADR-014/scripts" "$frozen/k6/ADR-014/scripts" \
    && cp -r "$repo/k6/ADR-009/scripts" "$frozen/k6/ADR-009/scripts" || { echo "동결 사본 실패" >&2; exit 2; }
  export RUN19_FROZEN=1 FROZEN19="$frozen" HH_SRC ADR19_DIR="${ADR19_DIR:-$(cd "$src/.." && pwd)}" REPO_ROOT="${REPO_ROOT:-$repo}"
  exec bash "$frozen/k6/ADR-019/scripts/run19.sh" "$@"
fi
export LIB9_DIR="$FROZEN19/k6/ADR-009/scripts"
S19="$FROZEN19/k6/ADR-019/scripts" S14="$FROZEN19/k6/ADR-014/scripts"
DRY=0 SIM=0 LOCAL=0; for a in "$@"; do [[ "$a" == --dry-run ]] && DRY=1; [[ "$a" == --simulate ]] && SIM=1; [[ "$a" == --local ]] && LOCAL=1; done
PROJECT19=seatlab
if (( LOCAL )); then   # 로컬 검증: ssh 감싸개(run18 --local과 같다)
  [[ -n "${LOCAL19_HOME:-}" ]] || { echo "--local은 LOCAL19_HOME(배포 폴더 뿌리)이 필요하다" >&2; exit 2; }
  mkdir -p "$LOCAL19_HOME" "$FROZEN19/bin" && export LOCAL19_HOME="$(cd "$LOCAL19_HOME" && pwd)"
  cat > "$FROZEN19/bin/ssh" <<'WRAP'
#!/usr/bin/env bash
while (( $# )); do case "$1" in -o|-p|-i|-l|-F) shift 2 ;; -*) shift ;; *) break ;; esac; done
shift   # 호스트
cd "$LOCAL19_HOME" || exit 255
exec bash -c "$*"
WRAP
  chmod +x "$FROZEN19/bin/ssh"; export PATH="$FROZEN19/bin:$PATH" SERVER="local@127.0.0.1"
  PROJECT19=seatlab19local
fi
# shellcheck source=../../ADR-014/scripts/lib14.sh
source "$S14/lib14.sh"
set +e

SHA="" IMAGES="" STAGE="" CELL="" REP="" CID="" ATTEMPT=1 WORKTREE=0 K6_BIN=k6 RESULTS_ROOT="" SMOKE=0 OVER="" PREPARE=0 IMG_OUT="" DOWN=0 CPUS=""
while (( $# )); do
  case "$1" in
    --sha) SHA="$2"; shift 2 ;; --images) IMAGES="$2"; shift 2 ;; --stage) STAGE="$2"; shift 2 ;; --cell) CELL="$2"; shift 2 ;;
    --rep) REP="$2"; shift 2 ;; --id) CID="$2"; shift 2 ;; --attempt) ATTEMPT="$2"; shift 2 ;; --worktree) WORKTREE=1; shift ;;
    --k6-bin) K6_BIN="$2"; shift 2 ;; --results-root) RESULTS_ROOT="$2"; shift 2 ;; --smoke) SMOKE=1; shift ;; --over) OVER="$2"; shift 2 ;;
    --prepare-image) PREPARE=1; shift ;; --out) IMG_OUT="$2"; shift 2 ;; --down) DOWN=1; shift ;; --cpus) CPUS="$2"; shift 2 ;;
    --dry-run|--simulate|--local) shift ;;
    *) echo "unknown arg $1" >&2; exit 2 ;;
  esac
done
cleanup19() {
  [[ "$BASHPID" == "$$" ]] || return 0
  [[ -n "${POLL_PIDS:-}" ]] && stop_pollers14 $POLL_PIDS
  [[ -n "${SSE_PID:-}" ]] && kill "$SSE_PID" 2>/dev/null
  [[ -n "${FETCH_PID:-}" ]] && kill "$FETCH_PID" 2>/dev/null
  [[ -n "${K6_PID:-}" ]] && kill "$K6_PID" 2>/dev/null
  [[ -n "${K6_TREE:-}" && -d "${K6_TREE:-}" ]] && rm -rf "${K6_TREE:?}"
  [[ -n "${FROZEN19:-}" && "$FROZEN19" == "${TMPDIR:-/tmp}"/tmp.* ]] && rm -rf "${FROZEN19:?}"
}
trap cleanup19 EXIT
short() { git -C "$REPO_ROOT" rev-parse --short=8 "$1^{commit}" 2>/dev/null; }
nowms() { date +%s%3N; }
(( LOCAL )) && { (( (SMOKE || PREPARE || DOWN) && WORKTREE )) || { echo "--local은 --worktree와 함께 --smoke · --prepare-image · --down에서만" >&2; exit 2; }; }
mapfile -t HPATHS < <(bash "$S19/hhash19.sh" --paths)
RES_EXCL=(--exclude=k6/ADR-019/results --exclude=__pycache__)

# ---- compose(프로젝트 이름을 하네스가 정한다 — lib14 compose14는 seatlab 고정이라 쓰지 않는다) ----------------------------------------------------
LOCAL_OVL=""; (( LOCAL )) && LOCAL_OVL=" -f k6/ADR-019/compose.local19.yml"
compose19() { echo "docker compose -p $PROJECT19 -f k6/ADR-009/compose.yml -f k6/ADR-009/compose.tmpfs.yml -f k6/ADR-014/compose.expiry.yml -f k6/ADR-019/compose.map19.yml$LOCAL_OVL"; }
env19() { echo "$ADR9_BLANK APP_TAG=${APP_TAG:-none} ${APP_ENV19:-} ${RES_ENV19:-}"; }
up19() { remote "cd $REMOTE_BASE/$DEPLOY_ID && env $(env19) $(compose19) up -d --no-build --wait db redis app" >&2; }
down19() {   # 이 프로젝트의 컨테이너 · DB 볼륨이 정말 없는지까지(ADR-014 compose_down14와 같은 확인 — 프로젝트 이름만 다르다)
  local i
  for i in 1 2 3; do
    remote "cd $REMOTE_BASE/$DEPLOY_ID && env $(env19) $(compose19) down -v --remove-orphans" >&2
    if remote "! docker volume inspect ${PROJECT19}_pgdata > /dev/null 2>&1 && [ -z \"\$(docker ps -aq --filter label=com.docker.compose.project=$PROJECT19)\" ]" >&2; then return 0; fi
    log "down19: 볼륨 또는 컨테이너가 남음 — retry in 10s"; sleep 10
  done
  return 1
}
dbj() { timeout "${DB_JSON_TIMEOUT:-120}" ssh -o BatchMode=yes -o ConnectTimeout=5 "$SERVER" "docker exec -i ${PROJECT19}-db-1 psql -U seat -d seat -tAq -v ON_ERROR_STOP=1"; }

deploy19() {   # 커밋 트리 · --worktree면 하네스 경로만 작업트리로 덮음(run18 deploy18과 같은 규칙)
  if (( WORKTREE )); then
    remote "test -f $REMOTE_BASE/$DEPLOY_ID/.deployed" 2>/dev/null < /dev/null && return 0
    git -C "$REPO_ROOT" archive --format=tar "$SHA" -- . ":(exclude,glob)k6/*/results/**" | remote "rm -rf $REMOTE_BASE/.tmp-$DEPLOY_ID && mkdir -p $REMOTE_BASE/.tmp-$DEPLOY_ID && tar -x -C $REMOTE_BASE/.tmp-$DEPLOY_ID" \
      && tar -C "$REPO_ROOT" "${RES_EXCL[@]}" -cf - "${HPATHS[@]}" \
         | remote "cd $REMOTE_BASE/.tmp-$DEPLOY_ID && rm -rf ${HPATHS[*]} && cd - > /dev/null && tar -x -C $REMOTE_BASE/.tmp-$DEPLOY_ID && touch $REMOTE_BASE/.tmp-$DEPLOY_ID/.deployed && rm -rf $REMOTE_BASE/$DEPLOY_ID && mv $REMOTE_BASE/.tmp-$DEPLOY_ID $REMOTE_BASE/$DEPLOY_ID"
  else deploy_sha "$SHA"; fi
}
SHA="$(short "${SHA:-HEAD}")"; [[ -n "$SHA" ]] || { echo "SHA 해석 실패" >&2; exit 2; }
HARNESS="sha:$SHA" DEPLOY_ID="$SHA"
(( WORKTREE )) && { HARNESS="worktree:${HH_SRC:0:8}"; DEPLOY_ID="$SHA-wt19-${HH_SRC:0:8}"; }
(( LOCAL )) && remote "mkdir -p $REMOTE_BASE" < /dev/null

# ---- 이미지 준비 · 내리기 ----------------------------------------------------------------------------------------------------------
if (( PREPARE )); then
  [[ -n "$IMG_OUT" ]] || { echo "--prepare-image는 --out이 필요하다" >&2; exit 2; }
  (( DRY )) && { echo "deploy $DEPLOY_ID → build seatlab-app:$SHA(없을 때만) → pull postgres:16 redis:7-alpine → $IMG_OUT"; exit 0; }
  deploy19 < /dev/null || { echo "배포 실패" >&2; exit 1; }
  if [[ -n "$(image_id "seatlab-app:$SHA")" ]]; then log "seatlab-app:$SHA 이미 있음 — 다시 빌드하지 않는다"
  else remote "cd $REMOTE_BASE/$DEPLOY_ID && docker build -q -t seatlab-app:$SHA --label org.seatlab.sha=$SHA ." >&2 < /dev/null || { echo "앱 빌드 실패 $SHA" >&2; exit 1; }; fi
  [[ "$(remote "docker image inspect --format '{{index .Config.Labels \"org.seatlab.sha\"}}' seatlab-app:$SHA" 2>/dev/null < /dev/null | tr -d '[:space:]')" == "$SHA" ]] \
    || { echo "seatlab-app:$SHA 이미지의 SHA 라벨이 다르다" >&2; exit 1; }
  for x in postgres:16 redis:7-alpine; do [[ -n "$(image_id "$x")" ]] || remote "docker pull -q $x" >&2 < /dev/null || { echo "받기 실패 $x" >&2; exit 1; }; done
  jq -n --arg s "$SHA" --arg id "$(image_id "seatlab-app:$SHA")" --arg pg "$(image_id postgres:16)" --arg rd "$(image_id redis:7-alpine)" --arg at "$(date -Is)" \
    '{pinned_at: $at, app: {sha: $s, tag: "seatlab-app:\($s)", id: $id}, aux: {"postgres:16": $pg, "redis:7-alpine": $rd}}' > "$IMG_OUT"
  jq -e '[.app.id, (.aux[])] | all(test("^sha256:"))' "$IMG_OUT" > /dev/null || { echo "이미지 ID 비어 있음 — $IMG_OUT" >&2; exit 1; }
  cat "$IMG_OUT"; exit 0
fi
if (( DOWN )); then
  (( DRY )) && { echo "down: $(compose19) down -v @ $REMOTE_BASE/$DEPLOY_ID"; exit 0; }
  remote "test -d $REMOTE_BASE/$DEPLOY_ID" < /dev/null || deploy19 < /dev/null || { echo "배포 폴더 없음 · 배포 실패" >&2; exit 1; }
  APP_TAG="$SHA" down19 < /dev/null; exit $?
fi

# ---- 인자 · 계획 ---------------------------------------------------------------------------------------------------------------------
[[ "$STAGE" =~ ^(resource|sse|tfind)$ && "$REP" =~ ^[1-3]$ && "$ATTEMPT" =~ ^[1-9]$ && -n "$CID" && -n "$CELL" ]] \
  || { echo "--stage resource|sse|tfind --cell <셀> --rep 1..3 --id <id> 필수" >&2; exit 2; }
[[ "$STAGE" != resource || "$CPUS" =~ ^[0-9]+$ ]] || { echo "resource 단계는 --cpus <앱 CPU 계단 값>(정수)이 필요하다" >&2; exit 2; }
[[ "$STAGE" != tfind ]] || (( SMOKE || DRY || SIM )) || { echo "tfind(T 찾기)는 dry-run 도구 — --smoke로만" >&2; exit 2; }
if (( SMOKE )); then
  [[ "${CAMPAIGN19:-0}" != 1 ]] || { echo "--smoke는 캠페인 안에서 쓸 수 없다" >&2; exit 2; }
  [[ "$CID" == smoke19-* ]] || { echo "--smoke의 --id는 smoke19-로 시작해야 한다" >&2; exit 2; }
fi
[[ -z "$OVER" ]] || (( SMOKE )) || { echo "--over는 --smoke 전용" >&2; exit 2; }
# 자원 덮어쓰기(RES_ENV19)는 스모크 전용 — 본측정 자원은 plan19 RES만(하네스 리뷰 K3 · M2). 실효 값은 설정 대조(컨테이너 CPU · 메모리 · JVM 옵션)가 다시 본다
[[ -z "${RES_ENV19:-}" ]] || (( SMOKE )) || { echo "RES_ENV19 덮어쓰기는 --smoke 전용이다(본측정 자원 = plan19 RES · M2)" >&2; exit 2; }
PLAN_JSON="$(python3 -I "$S19/plan19.py" --render --stage "$STAGE" --cell "$CELL" --rep "$REP" ${CPUS:+--cpus "$CPUS"} ${OVER:+--over "$OVER"})" || exit 2
(( SMOKE )) && PLAN_JSON="$(jq -c '. + {smoke: true}' <<< "$PLAN_JSON")"
(( LOCAL )) && PLAN_JSON="$(jq -c '. + {local: true}' <<< "$PLAN_JSON")"   # 설정 대조가 RES_LOCAL과 비교한다(K3)
P() { jq -r "$1" <<< "$PLAN_JSON"; }
if (( ! DRY && ! SIM && ! SMOKE )) && [[ "$(P .fixed)" != true ]]; then
  echo "plan19.py FIXED = False — 측정 전 고정 커밋 전이라 실제 실행을 거부한다(--dry-run · --simulate · --smoke만)" >&2; exit 2
fi
EXCL=(':(exclude)k6/ADR-019/results')
if (( WORKTREE )); then
  [[ "${CAMPAIGN19:-0}" != 1 || "${CAMPAIGN19_WORKTREE:-0}" == 1 ]] || { echo "--worktree는 스모크 전용" >&2; exit 2; }
elif [[ -n "${HARNESS_HASH19:-}" ]]; then
  :
elif ! git -C "$REPO_ROOT" diff --quiet "$SHA" -- "${HPATHS[@]}" "${EXCL[@]}" 2>/dev/null \
     || [[ -n "$(git -C "$REPO_ROOT" ls-files --others --exclude-standard -- "${HPATHS[@]}" "${EXCL[@]}")" ]]; then
  echo "하네스(${HPATHS[*]})가 $SHA와 다르다 — 커밋하거나 --worktree(스모크)" >&2; (( DRY || SIM )) || exit 2
fi
APP_ENV19="$(P '.app_env | to_entries | map("\(.key)=\(.value)") | join(" ")')"
if (( LOCAL )); then RES_ENV19="${RES_ENV19:-$(P '.res_local | to_entries | map("\(.key)=\(.value)") | join(" ")')}"
else RES_ENV19="${RES_ENV19:-$(P '.res | to_entries | map("\(.key)=\(.value)") | join(" ")')}"; fi
K6_ENV_Q=(); while IFS= read -r kv; do K6_ENV_Q+=("$kv"); done < <(P '.k6.env | to_entries[] | "\(.key)=\(.value)"')
APP_CPUS19="$(P .cpus)" SLOT="$(P .slot)"
OUT_ROOT="${RESULTS_ROOT:-$ADR19_DIR/results}/$CID"; DIR="$OUT_ROOT/$STAGE/$SLOT/rep$REP"
SEATS=$(P .seed.seats) QUIET_MAX_S=$(P .quiet_max_s)
if (( DRY )); then
  echo "# dry-run — 단계 $STAGE · 셀 $CELL · 앱 CPU $APP_CPUS19 · 회차 $REP · 시도 $ATTEMPT · 하네스 $HARNESS · 배포 $DEPLOY_ID · 프로젝트 $PROJECT19 · FIXED $(P .fixed)"
  echo "결과 폴더: $DIR"
  echo "compose: $(compose19)"
  echo "env: $(APP_TAG=$SHA env19)"
  echo "기대 설정: $(P '.expected_config | tojson')"
  echo "자원: $( (( LOCAL )) && P '.res_local | to_entries | map("\(.key)=\(.value)") | join(" ")' || P '.res | to_entries | map("\(.key)=\(.value)") | join(" ")')"
  echo "k6: ${K6_ENV_Q[*]} BASE_URL=$BASE_URL CLOCK_OFFSET_MS=<k6 직전 시계 차> $K6_BIN run <트리>/$(P .k6.script)"
  echo "부하: 계단 $(P '.steps | tojson')/s × $(P .step_s)초(앞 $(P .warm_s)초 판정 제외) · 쓰기 $(P .w_rate)/s · 표본 1/$(P .sample_every) · SSE $(P '.sse | tojson') · 회차 추정 $(P .est_s)초"
  exit 0
fi
if (( SIM )); then   # campaign19.sh 시험용 — 서버 접속 없음(run18 --simulate와 같다)
  if [[ -e "$DIR" ]]; then
    if (( ATTEMPT > 1 )) && [[ ! -e "$DIR.attempt$((ATTEMPT - 1))" ]]; then mv "$DIR" "$DIR.attempt$((ATTEMPT - 1))"; else echo "$DIR 이미 있다" >&2; exit 2; fi
  fi
  mkdir -p "$DIR"; echo "$PLAN_JSON" | jq . > "$DIR/plan.json"
  # sim-plan 줄 "<단계>:<회차>:<자리>:<시도>=<값>" — 값 pass · fail(resource: status ok + 판정) · skip(status 없음) · 그 밖은 status 그대로. 줄이 없으면 resource는 fail · 그 밖은 ok
  st=ok; [[ "$STAGE" == resource ]] && st=fail
  [[ -n "${SIM_PLAN:-}" && -s "$SIM_PLAN" ]] && { v=$(grep -m1 -F "$STAGE:$REP:$SLOT:$ATTEMPT=" "$SIM_PLAN" | cut -d= -f2-); [[ -n "$v" ]] && st="$v"; }
  jq -n --arg sha "$SHA" --arg g "$STAGE" --arg c "$CELL" --argjson r "$REP" --argjson a "$ATTEMPT" --arg hh "${HH_SRC:-}" --argjson cpu "$APP_CPUS19" \
    '{sha: $sha, stage: $g, cell: $c, cpus: $cpu, rep: $r, attempt: $a, rerun: ($a > 1), harness_hash: $hh, simulated: true}' > "$DIR/meta.json"
  if [[ "$st" == pass || "$st" == fail ]]; then
    jq -n --arg g "$STAGE" --arg c "$CELL" --argjson r "$REP" --argjson cpu "$APP_CPUS19" --argjson p "$( [[ "$st" == pass ]] && echo true || echo false)" \
      '{status: "ok", stage: $g, cell: $c, rep: $r, cpus: $cpu, simulated: true, resource: {cpus: $cpu, pass: $p}}' > "$DIR/summary19.json"
    st=ok
  fi
  [[ "$st" == skip ]] || echo "$st" > "$DIR/status"
  echo "$(date -Is) $STAGE $SLOT rep$REP attempt$ATTEMPT ${st} (simulated)" >> "$OUT_ROOT/MATRIX.log"
  exit 0
fi
if [[ -n "${K6_PIN_SHA256:-}${K6_PIN_VERSION:-}" ]]; then   # 캠페인이 시작에 고정한 k6(버전 · 바이너리 sha256 — 하네스 리뷰 K7 · ADR-011 · M2)와 대조
  K6V="$("$K6_BIN" version 2>/dev/null | head -1)"; K6S="$(sha256sum "$(command -v "$K6_BIN")" 2>/dev/null | cut -d' ' -f1)"
  [[ "$K6S" == "${K6_PIN_SHA256:-}" && "$K6V" == "${K6_PIN_VERSION:-}" ]] \
    || { echo "k6 바이너리가 캠페인 고정과 다르다 — version '$K6V' · sha256 ${K6S:-없음} ≠ 고정 '${K6_PIN_VERSION:-}' · ${K6_PIN_SHA256:-}" >&2; exit 2; }
fi
(( $(date -u +%s) < $(date -u -d 2026-12-31T09:00:00Z +%s) )) || { echo "2026-12-31T09:00Z 이후 — 시드 회차가 측정 중 마감될 수 있다" >&2; exit 2; }
[[ -s "$IMAGES" ]] || { echo "--images <images.json>(run19.sh --prepare-image) 필수" >&2; exit 2; }
[[ "$(jq -r .app.sha "$IMAGES")" == "$SHA" ]] || { echo "images.json의 SHA가 --sha $SHA와 다르다" >&2; exit 2; }
APP_TAG="$SHA" APP_ID=$(jq -r .app.id "$IMAGES")
if [[ -e "$DIR" ]]; then
  if (( ATTEMPT > 1 )) && [[ ! -e "$DIR.attempt$((ATTEMPT - 1))" ]]; then mv "$DIR" "$DIR.attempt$((ATTEMPT - 1))"
  else echo "$DIR 이미 있다 — 덮어쓰지 않는다(재측정은 --attempt n)" >&2; exit 2; fi
fi
mkdir -p "$DIR"; MATRIX_LOG="$OUT_ROOT/MATRIX.log"
echo "$PLAN_JSON" | jq . > "$DIR/plan.json"
cp "$IMAGES" "$DIR/images.json"
STARTED=$(date -Is) STARTED_EPOCH=$(date +%s)
K6_TREE="$(mktemp -d)"
SCEN_PATHS=(k6/ADR-009/scenarios k6/ADR-014/scenarios k6/ADR-019/scenarios)
if (( WORKTREE )); then for s in "${SCEN_PATHS[@]}"; do mkdir -p "$K6_TREE/$(dirname "$s")" && cp -r "$REPO_ROOT/$s" "$K6_TREE/$(dirname "$s")/"; done
else git -C "$REPO_ROOT" archive "$SHA" "${SCEN_PATHS[@]}" | tar -x -C "$K6_TREE"; fi
K6_SCRIPT="$K6_TREE/$(P .k6.script)"
HREASONS="$DIR/harness-reasons.txt"; : > "$HREASONS"
hreason() { grep -qxF "$1" "$HREASONS" 2>/dev/null || echo "$1" >> "$HREASONS"; echo "$(date -Is) harness: $1" >> "$DIR/errors.log"; }
snap19() { python3 -I "$S19/summarize19.py" --snap "$BASE_URL" > "$DIR/snap-$1.json" 2>>"$DIR/errors.log" < /dev/null || { rm -f "$DIR/snap-$1.json"; hreason app-snap-failed; }; }
# 관측(Q/A 41 — 판정에 쓰지 않음): JIT 컴파일 시간 스냅숏(예열 전 · 예열 뒤 시드 전) — 실패해도 무효 사유를 남기지 않는다(summarize19 jit.missing)
snapjit19() { python3 -I "$S19/summarize19.py" --snap "$BASE_URL" jvm.compilation.time > "$DIR/snap-jit-$1.json" 2>>"$DIR/errors.log" < /dev/null || rm -f "$DIR/snap-jit-$1.json"; }
gclog19() {   # 관측(Q/A 42 · CS-1 — 판정 무관): 앱 GC 로그(/dev/shm/gc.log — ADR-009 compose JAVA_TOOL_OPTIONS -Xlog:gc*,safepoint)를 회차 폴더로(gc.log.gz).
  # 읽기만 · 이 프로젝트 앱 컨테이너에만(상주 컨테이너에는 명령을 보내지 않는다) · 실패해도 무효 사유를 남기지 않는다(summarize19 gc.missing)
  local rc
  remote "docker exec ${PROJECT19}-app-1 cat /dev/shm/gc.log" 2>>"$DIR/errors.log" < /dev/null | gzip > "$DIR/gc.log.gz"
  rc=${PIPESTATUS[0]}
  echo "gc pipe=$rc bytes=$(zcat "$DIR/gc.log.gz" 2>/dev/null | wc -c)" >> "$DIR/logs-status.txt"
}
logs19() {
  local c rc1 rc2 nstart
  gclog19
  for c in app db redis; do
    remote "docker logs --since '$STARTED' ${PROJECT19}-$c-1 2>&1" < /dev/null | gzip > "$DIR/$c.log.gz"
    rc1=${PIPESTATUS[0]} rc2=${PIPESTATUS[1]}
    echo "$c pipe=$rc1/$rc2 bytes=$(zcat "$DIR/$c.log.gz" 2>/dev/null | wc -c)" >> "$DIR/logs-status.txt"
    if [[ "$c" == app ]]; then
      nstart=$(zcat "$DIR/app.log.gz" 2>/dev/null | grep -c "Starting SeatReservationApplication")
      if (( rc1 != 0 || rc2 != 0 )) || ! gzip -t "$DIR/app.log.gz" 2>/dev/null || ! [[ "$nstart" =~ ^[0-9]+$ ]] || (( nstart == 0 )); then hreason app-log-missing; fi
    fi
  done
}
finish19() {
  local st="${1:-}"
  jq -n --arg sha "$SHA" --arg harness "$HARNESS" --arg g "$STAGE" --arg c "$CELL" --argjson r "$REP" --argjson a "$ATTEMPT" \
        --arg started "$STARTED" --arg ended "$(date -Is)" --arg k6 "$("$K6_BIN" version 2>/dev/null | head -1)" --arg k6sha "$(sha256sum "$(command -v "$K6_BIN")" 2>/dev/null | cut -d' ' -f1)" \
        --arg app "$APP_ENV19" --arg res "$RES_ENV19" --arg k6env "${K6_ENV_Q[*]}" --arg hh "${HH_SRC:-}" --arg img "$APP_ID" --arg proj "$PROJECT19" \
        --argjson loc "$LOCAL" --argjson sm "$SMOKE" --argjson cpu "$APP_CPUS19" --arg slot "$SLOT" --arg py "$(python3 --version 2>&1)" \
    '{sha: $sha, harness: $harness, stage: $g, cell: $c, rep: $r, attempt: $a, rerun: ($a > 1), started: $started, ended: $ended,
      k6_version: $k6, k6_sha256: $k6sha, python: $py, app_env: $app, res_env: $res, k6_env: $k6env, harness_hash: $hh, app_image_id: $img,
      project: $proj, app_cpus: $cpu, slot: $slot, local: ($loc == 1), smoke: ($sm == 1)}' > "$DIR/meta.json.tmp" \
    && mv "$DIR/meta.json.tmp" "$DIR/meta.json" || { hreason meta-write-failed; st="invalid:meta-write-failed"; }
  bash "$S14/pclink14.sh" "$STARTED_EPOCH" "$(( $(date +%s) + 1 ))" > "$DIR/pc-link.json" 2>>"$DIR/errors.log" || echo "$(date -Is) pclink14 실패 rc=$?" >> "$DIR/errors.log"
  if [[ -z "$st" ]]; then
    python3 -I "$S19/summarize19.py" --rep "$DIR" > "$DIR/.summarize.out" 2>>"$DIR/errors.log"; local src=$?
    st=$(tail -n 1 "$DIR/.summarize.out"); rm -f "$DIR/.summarize.out"
    (( src == 0 )) && [[ "$st" =~ ^(ok|invalid:|defect:) ]] || st="invalid:summarize-failed"
  fi
  echo "$st" > "$DIR/status"
  echo "$(date -Is) $STAGE $SLOT rep$REP attempt$ATTEMPT $st" >> "$MATRIX_LOG"
  log "$STAGE $SLOT rep$REP → $st"
}
abort19() {
  hreason "$1"
  logs19
  [[ -n "${POLL_PIDS:-}" ]] && { stop_pollers14 $POLL_PIDS; POLL_PIDS=""; }
  down19 >> "$DIR/compose.log" 2>&1 < /dev/null || hreason compose-down-failed
  finish19 "invalid:$1"; exit 0
}
proc_ticks19() {   # 인자: PID 파일("PID 시작시각" — pidfile19) → "누적 CPU 시작시각" — 누적 CPU = utime + stime jiffies(/proc/<pid>/stat 14 · 15번째 칸) · 시작 시각 =
  # 22번째 칸(부팅 뒤 jiffies — PID 재사용 판별 · 재점검 PC 5). 이름(괄호)에 공백 · 괄호가 들 수 있어 마지막 ') ' 뒤에서 센다(3번째 칸 = $1). 없거나 못 읽으면 "null null".
  # PID 파일에 적은 시작 시각과 지금 시작 시각이 다르면(그 PID가 다른 프로세스로 재사용됨 — 재점검 PC 2-5) "null null". 읽기만
  local p="" s0="" f; { read -r p s0 < "$1"; } 2>/dev/null
  [[ "$p" =~ ^[0-9]+$ ]] || { echo null null; return; }
  f=$(sed 's/.*) //' "/proc/$p/stat" 2>/dev/null)
  awk -v s0="$s0" '{ if (NF >= 20 && $12 ~ /^[0-9]+$/ && $13 ~ /^[0-9]+$/ && $20 ~ /^[0-9]+$/ && (s0 == "" || s0 == $20)) print $12 + $13, $20; else print "null null" }' <<< "${f:-x}"
}
pidfile19() {   # 인자: PID 파일 PID — "PID 시작시각"(/proc/<pid>/stat 22번째 칸 — 방금 띄운 자식이라 아직 거두지 않아 PID가 그 프로세스 것) · temp + mv 교체
  # (표본기가 반쯤 쓴 줄을 읽지 않게). 시작 시각을 못 읽으면 PID만(표본기는 대조 없이 — 이전 동작)
  local s; s=$(sed 's/.*) //' "/proc/$2/stat" 2>/dev/null | awk '$20 ~ /^[0-9]+$/ { print $20 }')
  printf '%s %s\n' "$2" "$s" > "$1.tmp" && mv -f "$1.tmp" "$1"
}
k6pid_line19() {   # 인자: k6 PID 파일 — 실행기가 띄운 k6의 PID로 PC 표본 한 줄(lib14 client_line14 · 하네스 리뷰 루프 2 L5: 이름으로 고르지 않는다). 없거나 끝났으면 k6 값 null
  # PC 감시(Q/A 44 — 읽기만): 같은 줄에 PC 전체 CPU 누적(/proc/stat 첫 cpu 줄) · 코어 수 · 측정 프로세스 누적 CPU(k6_ticks · sse_ticks — 실행기가 띄운 k6 · sse19의
  # PID 파일 — 이 PC의 다른 프로세스에는 아무 명령도 보내지 않는다 · kill -0은 실행기가 띄운 k6가 살아 있는지 확인만) → summarize19 pc_check
  # PID 재사용(재점검 PC 2-5): PID 파일에 적은 시작 시각과 다르면 그 PID는 다른 프로세스 — kill -0 · ps(client_line14)가 그것을 볼 수 있으니 k6 칸을 null로 둔다
  # (ps 뒤 한 번 더 대조 — 그 사이 재사용). 표본기는 읽기만이라 다른 프로세스를 봐도 해는 없다
  local p="" s0="" line="" st nc kt ks stt sts; { read -r p s0 < "$1"; } 2>/dev/null
  read -r kt ks <<< "$(proc_ticks19 "$1")"
  if [[ "$p" =~ ^[0-9]+$ ]] && [[ -z "$s0" || "$ks" == "$s0" ]] && kill -0 "$p" 2>/dev/null; then
    line=$(client_line14 "$p")
    [[ -z "$s0" || "$(proc_ticks19 "$1" | cut -d' ' -f2)" == "$s0" ]] || { line=""; kt=null; ks=null; }
  fi
  [[ -n "$line" ]] || line="{\"t\":\"$(date -Is)\",\"k6_pcpu\":null,\"k6_rss_kb\":null,\"mem_avail_kb\":$(awk '/^MemAvailable:/ { print $2 }' /proc/meminfo)}"
  st=$(head -1 /proc/stat 2>/dev/null); read -r stt sts <<< "$(proc_ticks19 "${SSE_PIDF:-}")"
  nc=$(grep -c '^cpu[0-9]' /proc/stat 2>/dev/null)
  jq -c --arg st "$st" --arg nc "$nc" --argjson kt "${kt:-null}" --argjson ks "${ks:-null}" --argjson stt "${stt:-null}" --argjson sts "${sts:-null}" \
    '. + {stat: (if ($st | startswith("cpu ")) then $st else null end), ncpu: ($nc | tonumber? // null), k6_ticks: $kt, k6_start: $ks, sse_ticks: $stt, sse_start: $sts}' <<< "$line" 2>/dev/null \
    || echo "$line"   # jq 실패 = /proc/stat 칸 없는 줄(표본은 남기고 pc_check가 성김 · pc-stat-missing으로 드러낸다)
}
host_line19() {   # .164 호스트 감시 한 줄(Q/A 37 · 하네스 리뷰 루프 3 — 읽기만): /proc/stat cpu 줄 · CPU 수 · docker stats 전체(이름 · CPU) → timeline-host.jsonl
  # 상주 컨테이너에는 아무 명령도 보내지 않는다 — 커널 카운터 읽기와 도커 데몬의 통계 조회뿐(판정 = summarize19 host_check)
  local t; t=$(nowms)
  remote "head -1 /proc/stat; grep -c '^cpu[0-9]' /proc/stat; docker stats --no-stream --format '{{json .}}'" 2>>"$DIR/.host.err" < /dev/null \
    | jq -Rsc --argjson t "$t" 'split("\n") | map(select(length > 0)) | {t_ms: $t, stat: (.[0] // null), ncpu: (.[1] // null),
        ctrs: [.[2:][] | (fromjson? // empty) | {Name, CPUPerc}]}' 2>/dev/null
}
throttle_line19() {   # 인자: 앱 · DB 컨테이너 전체 ID — 관측(Q/A 42 · CS-1 — 판정 무관): cgroup v2 cpu.stat(usage_usec · nr_periods · nr_throttled · throttled_usec) 한 줄
  # → timeline-throttle.jsonl {t_ms, raw}(summarize19 throttle_parse). 호스트의 cgroup 파일을 읽기만 한다(컨테이너 안에서 명령을 돌리지 않음 — 앱 CPU를 먹지 않게) ·
  # 경로 = systemd 드라이버 /sys/fs/cgroup/system.slice/docker-<ID>.scope · cgroupfs 드라이버 /sys/fs/cgroup/docker/<ID>(.164 확인은 메인 — 못 찾으면 결측 표시만)
  local t cmd="" r id; t=$(nowms)
  for r in app db; do
    id=$([[ "$r" == app ]] && echo "$1" || echo "$2")
    [[ "$id" =~ ^[0-9a-f]{64}$ ]] || { cmd+="echo '== $r'; "; continue; }
    cmd+="echo '== $r'; for c in /sys/fs/cgroup/system.slice/docker-$id.scope/cpu.stat /sys/fs/cgroup/docker/$id/cpu.stat; do if [ -r \$c ]; then echo \"path \$c\"; cat \$c; break; fi; done; "
  done
  remote "$cmd" 2>>"$DIR/.throttle.err" < /dev/null | jq -Rsc --argjson t "$t" '{t_ms: $t, raw: .}' 2>/dev/null
}
start_stats19() {   # docker stats 1초(이 프로젝트 컨테이너만 — 상주 컨테이너는 보지 않는다) · k6 PC 5초(실행한 k6의 PID 파일 K6_PIDF — k6pid_line19) ·
                    # 호스트 감시(host_line19 — 호스트 전체 · 측정 밖 컨테이너 CPU 읽기만 · Q/A 37) · CPU 스로틀(throttle_line19 — 앱 · DB cpu.stat 읽기만 · Q/A 42 관측)
  ( while :; do
      t=$(nowms)
      remote "docker stats --no-stream --format '{{json .}}' ${PROJECT19}-app-1 ${PROJECT19}-db-1 ${PROJECT19}-redis-1" 2>>"$DIR/.stats.err" < /dev/null \
        | while IFS= read -r line; do jq -c --argjson t "$t" '{t_ms: $t} + .' <<< "$line" 2>/dev/null; done >> "$DIR/timeline-stats.jsonl"
      sleep "$(P .stats_s)"
    done ) > /dev/null 2>&1 < /dev/null & echo $!
  ( while :; do
      k6pid_line19 "$K6_PIDF" >> "$DIR/timeline-client.jsonl"
      sleep 5
    done ) > /dev/null 2>&1 < /dev/null & echo $!
  ( while :; do
      host_line19 >> "$DIR/timeline-host.jsonl"
      sleep "$(P .stats_s)"
    done ) > /dev/null 2>&1 < /dev/null & echo $!
  ( ids=($(remote "docker inspect -f '{{.Id}}' ${PROJECT19}-app-1 ${PROJECT19}-db-1" 2>>"$DIR/.throttle.err" < /dev/null))
    while :; do
      throttle_line19 "${ids[0]:-}" "${ids[1]:-}" >> "$DIR/timeline-throttle.jsonl"
      sleep "$(P .stats_s)"
    done ) > /dev/null 2>&1 < /dev/null & echo $!
}
k6env_of() {   # 인자: 덮을 KEY=VALUE … → k6에 넘길 env 배열(K6_RUN)
  K6_RUN=("${K6_ENV_Q[@]}" "$@")
}
k6run19() {   # 측정 k6 실행 — PID를 K6_PIDF에 적어 PC 표본기가 그 프로세스를 잰다(L5) · K6_EXIT
  env "${K6_RUN[@]}" CLOCK_OFFSET_MS="$OFF_MS" BASE_URL="$BASE_URL" OUT_DIR="$DIR" \
    "$K6_BIN" run --quiet --log-format=json --console-output="$DIR/rows19.log" "$K6_SCRIPT" > "$DIR/k6-stdout.log" 2>&1 < /dev/null &
  K6_PID=$!; pidfile19 "$K6_PIDF" "$K6_PID"
  wait "$K6_PID"; K6_EXIT=$?; K6_PID=""; rm -f "$K6_PIDF"
}
dump19() { dbj <<'SQL'
SELECT json_build_object('seats', (SELECT count(*) FROM product_seat), 'available', (SELECT count(*) FROM product_seat WHERE status = 'AVAILABLE'),
  'held', (SELECT coalesce(json_agg(id ORDER BY id), '[]') FROM product_seat WHERE status = 'HELD'),
  'reserved', (SELECT count(*) FROM product_seat WHERE status = 'RESERVED'),
  'holds', (SELECT coalesce(json_agg(json_build_object('seat', seat_id, 'user', user_id, 'held_ms', extract(epoch FROM held_at) * 1000,
                                                      'expires_ms', extract(epoch FROM expires_at) * 1000) ORDER BY seat_id), '[]') FROM seat_hold),
  'now_ms', extract(epoch FROM clock_timestamp()) * 1000);
SQL
}
seedcheck19() { dbj <<SQL
SELECT json_build_object('schedules', (SELECT count(*) FROM product_schedule), 'seats', (SELECT count(*) FROM product_seat),
  'available', (SELECT count(*) FROM product_seat WHERE status = 'AVAILABLE'), 'holds', (SELECT count(*) FROM seat_hold),
  'reservations', (SELECT count(*) FROM reservation), 'want_seats', $SEATS);
SQL
}
encprobe19() {   # 응답 압축의 실효 값(행동) — 시드 뒤 맵 GET 두 번(Accept-Encoding: gzip · 머리 없음)의 Content-Encoding · 본문 바이트(머리 제외) → JSON
  local g p
  g=$(curl -sS --max-time 30 -H 'Accept-Encoding: gzip' -o /dev/null -D - -w 'SIZE %{size_download} %{http_code}\n' "$BASE_URL/api/schedules/1/seats") || return 1
  p=$(curl -sS --max-time 30 -o /dev/null -D - -w 'SIZE %{size_download} %{http_code}\n' "$BASE_URL/api/schedules/1/seats") || return 1
  python3 -I -c 'import json,sys
def f(t):
    ce=None; size=code=None
    for l in t.splitlines():
        if l.lower().startswith("content-encoding:"): ce=l.split(":",1)[1].strip()
        if l.startswith("SIZE "): _,size,code=l.split()
    return {"content_encoding": ce, "body_bytes": int(size), "status": int(code)}
print(json.dumps({"gzip_req": f(sys.argv[1]), "plain_req": f(sys.argv[2])}))' "$g" "$p"
}
act19() { curl -fsS --max-time 60 "$BASE_URL/actuator/$1"; }   # 하네스 자신의 조회 — 작은 앱 CPU 계단에서도 판정 밖 시간 초과로 무효가 되지 않게(lib.sh actuator는 10초)
quiet19() {   # 인자: 표지 — 앱이 밀린 요청을 다 처리할 때까지(health 응답 < 1초가 3번 연속 · 상한 QUIET_MAX_S — plan19). 작은 앱 CPU에서 예열 · 부하의 밀린 요청이 다음 절차로 넘어가지 않게
  local t0 n=0 t; t0=$(date +%s)
  while (( $(date +%s) - t0 < QUIET_MAX_S )); do
    t=$(curl -s -o /dev/null --max-time 10 -w '%{time_total}' "$BASE_URL/actuator/health" 2>/dev/null)
    if awk -v t="${t:-99}" 'BEGIN { exit !(t < 1.0) }'; then n=$((n + 1)); (( n >= 3 )) && break; else n=0; fi
    sleep 1
  done
  echo "$(date -Is) quiet $1: $(( $(date +%s) - t0 ))초 · 연속 빠른 응답 $n" >> "$DIR/quiet.log"
  # 상한에 닿음 = 하네스 무효(하네스 리뷰 K6) — 부하 뒤(load)는 따로 적어 기준을 어긴 과부하 회차에서는 결과로 둔다(summarize19 overload_tolerated)
  (( n >= 3 )) || hreason "quiet-timeout$([[ "$1" == load ]] && echo -load)"
}
app_config19() {   # configprops(seat.seat-map · server · seat.hold · hikari — 비밀 제외) · 컨테이너 자원 · 앱 nofile · JVM이 보는 CPU 수 → app-config.json
  local props containers nofile cpucnt
  props=$(act19 configprops | jq -c '[.contexts[].beans[] | select(.prefix | test("^(seat\\.seat-map|seat\\.hold|server(\\..+)?|spring\\.datasource\\.hikari)$"))
      | {prefix, properties: (.properties | with_entries(select(.key | test("password|secret"; "i") | not)))}]') || return 1
  containers=$(remote "docker inspect ${PROJECT19}-app-1 ${PROJECT19}-db-1 ${PROJECT19}-redis-1 --format '{{json .Name}} {{json .HostConfig}} {{json .Image}}'" \
    | jq -Rsc 'split("\n") | map(select(length>0) | split(" ") as $p | {name: ($p[0]|fromjson), cpu: ($p[1:-1]|join(" ")|fromjson|.NanoCpus), mem: ($p[1:-1]|join(" ")|fromjson|.Memory), image: ($p[-1]|fromjson)})') || return 1
  nofile=$(remote "docker exec ${PROJECT19}-app-1 cat /proc/1/limits" 2>/dev/null | awk '/^Max open files/ { printf "{\"soft\":%s,\"hard\":%s}", $4, $5 }')
  jq -e 'type == "object"' <<< "${nofile:-null}" > /dev/null 2>&1 || nofile=null
  enc=$(encprobe19) || return 1
  cpucnt=$(act19 metrics/system.cpu.count | jq -c '[.measurements[] | select(.statistic == "VALUE") | .value][0] // null | if type == "number" then round else null end') || cpucnt=null
  [[ -n "$cpucnt" ]] || cpucnt=null
  jq -n --argjson p "$props" --argjson k "$containers" --argjson nf "$nofile" --argjson enc "$enc" --argjson cc "$cpucnt" --argjson jto "$(remote "docker inspect ${PROJECT19}-app-1 --format '{{json .Config.Env}}'" | jq -c '[.[] | select(startswith("JAVA_TOOL_OPTIONS="))]')" \
    '{configprops: $p, containers: $k, app_nofile: $nf, java_tool_options: $jto, encoding_probe: $enc, system_cpu_count: $cc}' > "$DIR/app-config.json"
}

# ---- 기동 · 예열 · 시드 -------------------------------------------------------------------------------------------------------------
log "ADR-019 $STAGE $CELL 앱 CPU $APP_CPUS19 rep$REP attempt$ATTEMPT → $DIR (프로젝트 $PROJECT19)"
deploy19 < /dev/null || abort19 deploy-failed
down19 >> "$DIR/compose.log" 2>&1 < /dev/null || abort19 compose-down-failed
[[ "$(image_id "seatlab-app:$APP_TAG")" == "$APP_ID" ]] || abort19 cond-image-mismatch
for img in $(jq -r '.aux | keys[]' "$IMAGES"); do [[ "$(image_id "$img")" == "$(jq -r --arg k "$img" '.aux[$k]' "$IMAGES")" ]] || abort19 aux-image-mismatch; done
up19 >> "$DIR/compose.log" 2>&1 < /dev/null || abort19 compose-up-failed
wait_health 240 || abort19 unhealthy
[[ "$(ctr_image "${PROJECT19}-app-1")" == "$APP_ID" ]] || abort19 cond-image-mismatch
remote "docker ps --filter label=com.docker.compose.project=$PROJECT19 --filter label=com.docker.compose.service=app --format '{{.Names}}'" < /dev/null > "$DIR/app-instances.txt" 2>>"$DIR/errors.log"
[[ "$(grep -c . "$DIR/app-instances.txt")" == 1 ]] || abort19 app-instances-not-one
reset_with_retry "$DIR" 1 "$SEATS" > /dev/null || abort19 reset-failed
mkdir -p "$DIR/warmup"
snapjit19 prewarm
W_STEPS="$(P .warmup.rate)" W_S="$(P .warmup.s)" W_W="$(P .warmup.w)"
k6env_of STAGE=warmup STEPS="$W_STEPS" STEP_S="$W_S" STEP_WARM_S=0 W_RATE="$W_W" SAMPLE_EVERY=0 USER_BASE=9000000 \
  VIEW_VUS="$(python3 -c "import math,sys; r=float(sys.argv[1]); p=max(10,math.ceil(r*0.65)); print(f'{p}:{2*p}')" "$W_STEPS")" PICK_VUS="60:120"
env "${K6_RUN[@]}" CLOCK_OFFSET_MS=0 BASE_URL="$BASE_URL" OUT_DIR="$DIR/warmup" "$K6_BIN" run --quiet "$K6_SCRIPT" > "$DIR/warmup/k6.log" 2>&1 < /dev/null
WARM_RC=$?; (( WARM_RC == 0 )) || abort19 warmup-failed
quiet19 warmup
snapjit19 warmed
RESET_TIMEOUT=600 reset_with_retry "$DIR" 1 "$SEATS" > "$DIR/seed.json" || abort19 seed-failed
CLK0=$(clock_offset 2>>"$DIR/errors.log" < /dev/null)
OFF_MS=$(jq -r 'if (.offset_s | type) == "number" then (.offset_s * 1000 | round) else "" end' <<< "${CLK0:-null}" 2>/dev/null)
[[ "$OFF_MS" =~ ^-?[0-9]+$ ]] || abort19 clock-offset-bad
quiet19 seed
seedcheck19 > "$DIR/seed-check.json" 2>>"$DIR/errors.log" < /dev/null || hreason seed-check-failed
jq -e --argjson n "$SEATS" '.schedules == 1 and .seats == $n and .available == $n and .holds == 0 and .reservations == 0' "$DIR/seed-check.json" > /dev/null 2>&1 || hreason seed-mismatch
app_config19 2>>"$DIR/errors.log" < /dev/null || { rm -f "$DIR/app-config.json"; hreason app-config-failed; }
python3 -I "$S19/plan19.py" --config-check "$CELL" "$DIR/app-config.json" --cpus "$APP_CPUS19" $( (( LOCAL )) && echo --local) > "$DIR/config-check.json" 2>>"$DIR/errors.log" || hreason cond-config-mismatch

# ---- 부하 -------------------------------------------------------------------------------------------------------------------------
K6_PIDF="$DIR/.k6.pid"; rm -f "$K6_PIDF"
SSE_PIDF="$DIR/.sse.pid"; rm -f "$SSE_PIDF"   # sse19 PID(PC 감시 Q/A 44 — 측정 프로세스 누적 CPU) · 표본기가 띄워지기 전에 정한다(하위 셸이 경로를 물려받는다)
POLL_PIDS="$(start_stats19 | xargs)"; T_POLL0=$(nowms)
sleep 3
snap19 before
k6env_of
if [[ "$STAGE" == sse ]]; then
  STOPF="$DIR/.sse-stop"; rm -f "$STOPF"
  SSE_N=$(P .sse.conns) SSE_R=$(P .sse.open_rate) SSE_TO=$(P .sse.open_timeout_s) SSE_W=$(P .sse.write_s) SSE_SETTLE=$(P .sse.settle_s) SSE_MEMW=$(P .sse.mem_win_s)
  # 연결당 메모리의 열기 전 창(L10)이 표본기 시작 뒤에 들게 — 표본기 시작부터 창 길이만큼 지난 뒤 연결을 연다
  w=$(( SSE_MEMW * 1000 - ($(nowms) - T_POLL0) )); (( w > 0 )) && sleep "$(awk -v w="$w" 'BEGIN { printf "%.1f", w / 1000 }')"
  T_SSE0=$(nowms)
  MAXS=$(awk -v n="$SSE_N" -v r="$SSE_R" -v t="$SSE_TO" -v w="$SSE_W" -v s="$SSE_SETTLE" 'BEGIN { printf "%d", n / r + t + w + s + 120 }')
  python3 -I "$S19/sse19.py" run --url "$BASE_URL" --schedule 1 --conns "$SSE_N" --rate "$SSE_R" --open-timeout "$SSE_TO" --out "$DIR" \
    --offset-ms "$OFF_MS" --stop-file "$STOPF" --max-s "$MAXS" > "$DIR/sse19.log" 2>&1 < /dev/null &
  SSE_PID=$!; pidfile19 "$SSE_PIDF" "$SSE_PID"
  deadline=$(( $(date +%s) + MAXS ))
  while [[ ! -s "$DIR/sse-opened.json" ]] && kill -0 "$SSE_PID" 2>/dev/null && (( $(date +%s) < deadline )); do sleep 1; done
  [[ -s "$DIR/sse-opened.json" ]] || hreason sse-open-missing
  T_OPENED=$(nowms)
  sleep "$SSE_MEMW"   # 모든 연결이 첫 맵을 받은 뒤 창(L10 — SSE_MEM_WIN_S)이 쓰기와 겹치지 않게
  snap19 opened
  T_W0=$(nowms); K6_T0=$T_W0
  k6run19
  T_W1=$(nowms); K6_T1=$T_W1
  sleep "$SSE_SETTLE"
  touch "$STOPF"; wait "$SSE_PID"; SSE_RC=$?; SSE_PID=""; rm -f "$SSE_PIDF"
  (( SSE_RC == 0 )) || hreason "sse19-exit-$SSE_RC"
  jq -n --argjson a "$T_SSE0" --argjson b "$T_OPENED" --argjson c "$T_W0" --argjson d "$T_W1" --argjson e "$(nowms)" \
    '{t_start_ms: $a, t_opened_ms: $b, t_write0_ms: $c, t_write1_ms: $d, t_stop_ms: $e}' > "$DIR/sse-window.json"
else
  if [[ "$STAGE" == resource && "$(P .decode.samples)" -gt 0 ]]; then   # 해제 · 파싱 표본(실제 응답 원본 — 부하 중 · 판정 제외 구간 뒤)
    mkdir -p "$DIR/samples"
    ( sleep "$(awk -v w="$(P .warm_s)" 'BEGIN { print w + 5 }')"
      for i in $(seq 1 "$(P .decode.samples)"); do
        t=$(nowms)
        hdr=(); [[ "$(P .cell_spec.accept_gzip)" == true ]] && hdr=(-H 'Accept-Encoding: gzip')
        w=$(curl -sS --max-time 30 "${hdr[@]}" -D "$DIR/samples/s$i.hdr" -o "$DIR/samples/s$i.body" \
              -w '{"code":%{http_code},"size":%{size_download},"time_total":%{time_total},"time_starttransfer":%{time_starttransfer}}' \
              "$BASE_URL/api/schedules/1/seats" 2>>"$DIR/errors.log")
        ce=$(awk -F': *' 'tolower($1) == "content-encoding" { gsub(/\r/, "", $2); print $2 }' "$DIR/samples/s$i.hdr" 2>/dev/null)
        jq -c --argjson i "$i" --argjson t "$t" --arg ce "$ce" '{i: $i, t_ms: $t, ce: (if $ce == "" then null else $ce end)} + .' <<< "${w:-{\}}" >> "$DIR/samples/index.jsonl" 2>/dev/null
        sleep "$(P .decode.gap_s)"
      done ) > /dev/null 2>&1 < /dev/null &
    FETCH_PID=$!
  fi
  K6_T0=$(nowms)
  k6run19
  K6_T1=$(nowms)
  [[ -n "${FETCH_PID:-}" ]] && { wait "$FETCH_PID"; FETCH_PID=""; }
fi
jq -n --argjson t0 "$K6_T0" --argjson t1 "$K6_T1" --argjson rc "$K6_EXIT" --argjson off "$OFF_MS" --argjson nc "$(nproc 2>/dev/null || echo null)" \
  '{t0_ms: $t0, t1_ms: $t1, exit: $rc, clock_offset_ms_given: $off, pc_cpus: $nc}' > "$DIR/k6-window.json"   # pc_cpus = k6 CPU 포화 판정(K12)
(( K6_EXIT == 0 )) || hreason "k6-exit-$K6_EXIT"
quiet19 load
[[ -f "$DIR/rows19.log" ]] && gzip -f "$DIR/rows19.log"
CLK1=$(clock_offset 2>>"$DIR/errors.log" < /dev/null)
jq -n --argjson b "${CLK0:-null}" --argjson a "${CLK1:-null}" '{before: $b, after: $a}' > "$DIR/clock-offset.json" 2>/dev/null || echo '{"before":null,"after":null}' > "$DIR/clock-offset.json"
snap19 after
stop_pollers14 $POLL_PIDS; POLL_PIDS=""
CONSISTENCY_TIMEOUT=600 consistency "$(P .consistency_grace_s)" > "$DIR/consistency.json" 2>>"$DIR/errors.log" < /dev/null || { rm -f "$DIR/consistency.json"; hreason end-check-failed; }
dump19 > "$DIR/db-dump.json" 2>>"$DIR/errors.log" < /dev/null && jq -e 'type == "object"' "$DIR/db-dump.json" > /dev/null 2>&1 || { rm -f "$DIR/db-dump.json"; hreason db-dump-failed; }

# ---- 수집 · 내리기 · 측정 · 판정 ------------------------------------------------------------------------------------------------------
logs19
gzip -f "$DIR/k6-stdout.log"
down19 >> "$DIR/compose.log" 2>&1 < /dev/null || hreason compose-down-failed
if [[ "$STAGE" == resource ]]; then python3 -I "$S19/decode19.py" "$DIR" > /dev/null 2>>"$DIR/errors.log" || hreason decode-failed; fi
python3 -I "$S19/stale19.py" "$DIR" > /dev/null 2>>"$DIR/errors.log" || hreason stale-failed
finish19
