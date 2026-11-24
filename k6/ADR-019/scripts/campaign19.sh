#!/usr/bin/env bash
# ADR-019 측정 캠페인 — 단계 하나(resource 자원 계단 = 17방식 × 3회 자리 × 앱 CPU 계단 · sse 3회차 — 단계마다 사용자 확인으로 따로 시작한다 · 명세 Q/A 12 · 27).
#   ADR-018 campaign18.sh의 방식을 따른다: 같은 동결(--sha git archive · 해시) · 이어서 실행 대조(--id만으로 재개) · 재측정 상한(자리마다 환경 2번 · 하네스 2번 따로) ·
#   연속 무효 5회 정지 · 루프 안 실행기 `< /dev/null` · 끝 집계 전 계획 대 실행 대조(exit 6). 계획 = plan19.py --order <단계>(열 = 순번 회차 셀) ·
#   자리 = run19.sh(회차마다 끝에 compose down -v · 끝에 run19.sh --down으로 한 번 더) · 결함(defect:consistency — 정합성 위반 M3)은 재측정하지 않고 멈춘다(exit 9) · 끝 집계 = summarize19.py --campaign.
#   resource(설계 §4): 자리(회차, 셀)마다 앱 CPU 계단을 작은 c부터 오른다(summarize19.py --next — plan19.climb) — 처음 통과하면 그 위 계단(최대 계단 제외)은 건너뛰고
#     '통과한 계단 위라 측정 안 함'으로 CAMPAIGN.log · campaign19.json에 남긴다 · 최대 계단은 모든 방식이 잰다 · 회차(rep)마다 따로 오른다(3회 독립).
#     계단을 오르려면 그 계단의 유효 결과가 있어야 해서 무효 회차는 그 자리에서 곧바로 재측정한다(상한은 같다 — 다 쓰면 그 계단은 stuck · 위는 최대 계단만).
#     네트워크에 막힌 셀(plan19.py --net-bound — identity 셀 · T × 응답 크기 > 1Gbps · Q/A 31)은 최대 계단만 재고 계단을 오르지 않는다 — CAMPAIGN.log에 NETBOUND 사유 줄.
#   sse: 순서대로 한 번씩 → 무효 자리만 원래 순서대로 재측정(라운드).
#   tfind(T 찾기)는 캠페인 단계가 아니다 — run19.sh --stage tfind --smoke.
#
#   scripts/campaign19.sh --stage resource|sse --sha <SHA> --images <images.json> --start-conditions <json> [--id <id>] [--k6-bin k6]
#   scripts/campaign19.sh --stage <단계> --sha <SHA> [--start-conditions <json>] --dry-run
#   scripts/campaign19.sh --stage <단계> --sha <SHA> --simulate --results-root <폴더> [--sim-plan <파일>] [--worktree] [--id <id>]
#   scripts/campaign19.sh --check <단계 폴더>
# 시작 조건(--start-conditions JSON): ⓪ 하네스 동결 · 이미지 고정 ① .164 스모크 smoke.done ② dry-run(plan19 --budget exit 0) ③ k6 PC 점검(pc_check.done + pccheck14.sh)
#   ④ 측정 전 고정(plan19 FIXED = True) ⑤ 측정 SHA 전체 테스트 green tests_green.done · sha ⑥ 단계 확인 stage_confirmed.<단계> = true(사용자 확인 — 단계마다)
# exit: 1 시작 조건 · 2 인자 · 동결 · 3 연속 무효 5회 · 4 재측정을 다 쓴 뒤에도 무효인 자리 · 5 해시 · 6 계획 대 실행 · 7 끝 집계 · 8 요약기 예외 · 9 결함(정합성 위반)
# sim-plan 줄: "<단계>:<회차>:<자리>:<시도>=<값>"(자리 = resource <셀>/c<앱 CPU> · sse <셀> · 값 = status 또는 resource의 pass · fail — run19.sh --simulate)
set -uo pipefail
if [[ "${1:-}" == --check ]]; then CHECK_ONLY="${2:?--check <단계 폴더>}"; fi
if [[ -z "${CHECK_ONLY:-}" && "${CAMPAIGN19_FROZEN:-0}" != 1 ]]; then
  src="$(cd "$(dirname "$0")" && pwd)"; repo="$(cd "$src/../../.." && pwd)"
  sha_arg=HEAD prev="" wt=0 testmode=0
  for a in "$@"; do [[ "$prev" == --sha ]] && sha_arg="$a"; [[ "$a" == --worktree ]] && wt=1; [[ "$a" == --dry-run || "$a" == --simulate ]] && testmode=1; prev="$a"; done
  (( wt && ! testmode )) && { echo "--worktree는 --dry-run · --simulate 전용" >&2; exit 2; }
  if (( ! testmode )) && ! python3 -I "$src/plan19.py" --fixed > /dev/null; then
    echo "plan19.py FIXED = False — 측정 전 고정 커밋 전이라 본 캠페인을 거부한다(--dry-run · --simulate만 — 스모크는 run19.sh --smoke)" >&2; exit 2
  fi
  sha=$(git -C "$repo" rev-parse --short=8 "${sha_arg}^{commit}" 2>/dev/null) || { echo "SHA 해석 실패: $sha_arg" >&2; exit 2; }
  mapfile -t hp < <(bash "$src/hhash19.sh" --paths)
  EX=(':(exclude)k6/ADR-019/results')
  dirty=""
  git -C "$repo" diff --quiet "$sha" -- "${hp[@]}" "${EX[@]}" 2>/dev/null || dirty="작업트리 변경"
  [[ -z "$(git -C "$repo" ls-files --others --exclude-standard -- "${hp[@]}" "${EX[@]}")" ]] || dirty="${dirty:+$dirty · }미추적 파일"
  frozen="$(mktemp -d)"
  if (( wt )); then
    tar -C "$repo" --exclude=k6/ADR-019/results --exclude=__pycache__ -cf - "${hp[@]}" | tar -x -C "$frozen" || { echo "작업트리 사본 실패" >&2; rm -rf "${frozen:?}"; exit 2; }
    dirty="worktree(시험 전용)${dirty:+ · $dirty}"
  else
    git -C "$repo" archive "$sha" -- "${hp[@]}" "${EX[@]}" | tar -x -C "$frozen" \
      && [[ -f "$frozen/k6/ADR-019/scripts/campaign19.sh" ]] || { echo "git archive $sha 동결 실패(그 SHA에 하네스가 없다?)" >&2; rm -rf "${frozen:?}"; exit 2; }
  fi
  hh=$(bash "$frozen/k6/ADR-019/scripts/hhash19.sh" "$frozen") || { echo "동결본 해시 실패" >&2; rm -rf "${frozen:?}"; exit 2; }
  export CAMPAIGN19_FROZEN=1 C19_REPO="$repo" C19_SHA="$sha" C19_FROZEN="$frozen" C19_HHASH="$hh" C19_DIRTY="$dirty" C19_WT="$wt"
  exec bash "$frozen/k6/ADR-019/scripts/campaign19.sh" "$@"
fi
SRC="$(cd "$(dirname "$0")" && pwd)"
st_of() { cat "$ROOT/$2/rep$1/status" 2>/dev/null; }   # 인자: rep 자리
# sse 자리의 실효 status(하네스 리뷰 루프 3 codex 1): status가 있어도 회차 plan.json · meta.json이 고정 계획과 다르면(스모크 · 다른 부하 등) invalid:plan-mismatch
#   — 재측정 대상(앞 시도로 옮겨 남김 · 결과에 섞지 않음). resource는 summarize19.py --next(stair_state)가 같은 대조를 한다
sst_of() { local st; st="$(st_of "$1" "$2")"
  if [[ -n "$st" ]] && ! python3 -I "$SRC/summarize19.py" --plan-check "$ROOT/$2/rep$1" sse "$2" "$1" > /dev/null 2>&1; then echo "invalid:plan-mismatch"; else echo "$st"; fi; }
next_of() { python3 -I "$SRC/summarize19.py" --next "$ROOT" "$1" "$2"; }   # 인자: rep cell(resource)
# 계획 대 실행: sse = 자리마다 status · resource = 자리마다 계단 오르기가 끝남(next = done …)
missing_of() { local seq k c; while read -r seq k c; do [[ -n "$seq" ]] || continue
  if [[ "$STAGE_OF" == resource ]]; then [[ "$(next_of "$k" "$c")" == done* ]] || echo "#$seq rep$k $c"; else [[ -n "$(st_of "$k" "$c")" ]] || echo "#$seq rep$k $c"; fi; done; }
invalid_of() { local seq k c st; while read -r seq k c; do [[ -n "$seq" ]] || continue
  if [[ "$STAGE_OF" == resource ]]; then st="$(next_of "$k" "$c")"; [[ "$st" == *stuck:* || "$st" == *defect:* ]] && echo "#$seq rep$k $c $st"
  else st="$(sst_of "$k" "$c")"; [[ -z "$st" || "$st" == ok ]] || echo "#$seq rep$k $c $st"; fi; done; }
if [[ -n "${CHECK_ONLY:-}" ]]; then
  ROOT="$(cd "$CHECK_ONLY" && pwd)" || exit 2
  [[ -s "$ROOT/order.txt" && -s "$ROOT/plan.json" ]] || { echo "order.txt · plan.json 없음 — $ROOT" >&2; exit 2; }
  STAGE_OF="$(jq -r .stage "$ROOT/plan.json")"
  want="$(python3 -I "$SRC/plan19.py" --order "$STAGE_OF")" || exit 2
  [[ "$(cat "$ROOT/order.txt")" == "$want" ]] || { echo "order.txt가 plan19.py --order와 다르다" >&2; exit 2; }
  missing=$(missing_of < "$ROOT/order.txt")
  if [[ -n "$missing" ]]; then echo "계획 대 실행: 실행되지 않은 자리 $(wc -l <<< "$missing")개 — $(tr '\n' ' ' <<< "$missing")" >&2; exit 6; fi
  bad=$(invalid_of < "$ROOT/order.txt")
  if [[ -n "$bad" ]]; then echo "유효성: 무효로 남은 자리 $(wc -l <<< "$bad")개 — $(tr '\n' ' ' <<< "$bad")" >&2; exit 4; fi
  echo "계획 대 실행: $(grep -c . "$ROOT/order.txt")자리 모두 끝(status ok$([[ "$STAGE_OF" == resource ]] && echo " · 계단 오르기 끝"))"; exit 0
fi
trap '[[ "$C19_FROZEN" == "${TMPDIR:-/tmp}"/tmp.* ]] && rm -rf "${C19_FROZEN:?}"' EXIT
REPO="$C19_REPO"; ADR19="$REPO/k6/ADR-019"
STAGE="" SHA="" IMAGES="" START="" CID="" K6_BIN=k6 DRY=0 SIMU=0 RESULTS_ROOT="" SIM_PLAN_F=""
while (( $# )); do
  case "$1" in
    --stage) STAGE="$2"; shift 2 ;; --sha) SHA="$2"; shift 2 ;; --images) IMAGES="$2"; shift 2 ;; --start-conditions) START="$2"; shift 2 ;;
    --id) CID="$2"; shift 2 ;; --k6-bin) K6_BIN="$2"; shift 2 ;; --results-root) RESULTS_ROOT="$2"; shift 2 ;;
    --sim-plan) SIM_PLAN_F="$2"; shift 2 ;; --dry-run) DRY=1; shift ;; --simulate) SIMU=1; shift ;; --worktree) shift ;;
    *) echo "unknown arg $1" >&2; exit 2 ;;
  esac
done
[[ "$STAGE" =~ ^(resource|sse)$ ]] || { echo "--stage resource|sse 필수(tfind는 run19.sh --stage tfind --smoke)" >&2; exit 2; }
[[ "$CID" != smoke19-* ]] || { echo "--id $CID — smoke19- id는 스모크(run19.sh --smoke) 전용이다(캠페인 결과에 스모크 회차가 섞이지 않게 — 하네스 리뷰 루프 3)" >&2; exit 2; }
STAGE_OF="$STAGE"
SHA=$(git -C "$REPO" rev-parse --short=8 "${SHA:-HEAD}^{commit}") || exit 2
[[ "$SHA" == "$C19_SHA" ]] || { echo "동결 SHA $C19_SHA ≠ --sha $SHA" >&2; exit 2; }
FIXED_RC=0; python3 -I "$SRC/plan19.py" --fixed > /dev/null || FIXED_RC=1
if (( ! DRY && ! SIMU && FIXED_RC )); then echo "plan19.py FIXED = False — 본 캠페인을 거부한다(--dry-run · --simulate만)" >&2; exit 2; fi
LADDER="$(python3 -I "$SRC/plan19.py" --ladder)" || { echo "앱 CPU 계단(plan19.py --ladder) 실패" >&2; exit 2; }
ID_GIVEN=0; [[ -n "$CID" ]] && ID_GIVEN=1
if (( ! DRY && ! SIMU )) && [[ -z "$CID" ]]; then CID="$(date +%Y%m%d)-adr019-$SHA"; fi
CID="${CID:-sim-$SHA}"
ROOT="${RESULTS_ROOT:-$ADR19/results}/$CID/$STAGE"
if (( ! DRY && ! ID_GIVEN )) && [[ -e "$ROOT" ]]; then echo "자동 ID $CID의 결과 폴더가 이미 있다($ROOT) — 재개는 --id $CID로" >&2; exit 2; fi
ORDER="$(python3 -I "$SRC/plan19.py" --order "$STAGE")" || { echo "계획(plan19.py --order) 실패" >&2; exit 2; }
BUDJ="$(python3 -I "$SRC/plan19.py" --budget --json)"; BUD_RC=$?
jflag() { [[ -s "$START" ]] && [[ "$(jq -r "$1 // false" "$START" 2>/dev/null)" == true ]]; }
cond_lines() {
  local ok=1
  if [[ -z "$C19_DIRTY" ]]; then echo "⓪ 하네스 = $SHA(무변경 · 미추적 없음) · 동결본 해시 ${C19_HHASH:0:12} → 통과"; else echo "⓪ 하네스 = $SHA 아님($C19_DIRTY) → 막음"; ok=0; fi
  if [[ -s "$IMAGES" ]] && jq -e --arg s "$SHA" '.app.sha == $s and ([.app.id, (.aux[])] | all(test("^sha256:")))' "$IMAGES" > /dev/null 2>&1; then echo "⓪ 이미지 고정 → 통과"
  else echo "⓪ 이미지 고정 — --images 없음 · SHA 다름 → 막음"; ok=0; fi
  jflag .smoke.done && echo "① .164 스모크 → 통과" || { echo "① .164 스모크 — smoke.done 아님 → 막음"; ok=0; }
  if (( BUD_RC == 0 )); then echo "② dry-run(plan19 --budget) 문제 0 · 예상 $(jq -r ".stages.$STAGE | (.est_hours // \"\(.est_hours_min)~\(.est_hours_max)\")" <<< "$BUDJ")시간(이 단계) → 통과"
  else echo "② dry-run 문제 $(jq -c .problems <<< "$BUDJ" 2>/dev/null) → 막음"; ok=0; fi
  local pcj; pcj="$(bash "$C19_FROZEN/k6/ADR-014/scripts/pccheck14.sh" 2>/dev/null)"; local pcrc=$?
  if ! jflag .pc_check.done; then echo "③ k6 PC 점검 — pc_check.done 아님 → 막음"; ok=0
  elif (( pcrc == 0 )) && [[ "$(jq -r .ok <<< "$pcj" 2>/dev/null)" == true ]]; then echo "③ k6 PC 점검 → 통과"
  else echo "③ k6 PC 점검 — $(jq -r '.why | join(" · ")' <<< "$pcj" 2>/dev/null || echo "pccheck14 출력 못 읽음") → 막음"; ok=0; fi
  (( FIXED_RC == 0 )) && echo "④ 측정 전 고정(plan19 FIXED) → 통과" || { echo "④ 측정 전 고정 — plan19 FIXED = False(잠정 값) → 막음"; ok=0; }
  if jflag .tests_green.done && [[ "$(jq -r '.tests_green.sha // ""' "$START" | cut -c1-8)" == "$SHA" ]]; then echo "⑤ 전체 테스트 green @ $SHA → 통과"
  else echo "⑤ 전체 테스트 green — tests_green.done · sha = $SHA 아님 → 막음"; ok=0; fi
  jflag ".stage_confirmed.$STAGE" && echo "⑥ 단계 $STAGE 사용자 확인 → 통과" || { echo "⑥ 단계 $STAGE 사용자 확인 — stage_confirmed.$STAGE 아님 → 막음"; ok=0; }
  return $(( ! ok ))
}
if (( DRY )); then
  echo "# ADR-019 캠페인 계획 — 단계 $STAGE · id $CID · 하네스 $SHA · 결과 $ROOT$([[ "$STAGE" == resource ]] && echo " · 앱 CPU 계단 $LADDER(자리마다 작은 c부터 — 통과하면 위는 최대 계단만 · 네트워크에 막힌 셀은 최대 계단만)")"
  python3 -I "$SRC/plan19.py" --budget
  echo "# 순서(순번 회차 셀)"; echo "$ORDER"
  echo "# 시작 조건"; cond_lines; echo "시작 조건 판정: $( (( $? == 0 )) && echo 시작 가능 || echo 시작하지 않음)"
  exit 0
fi
COND_TMP="$(mktemp)"
if (( ! SIMU )); then
  cond_lines > "$COND_TMP"; crc=$?; cat "$COND_TMP" >&2
  (( crc == 0 )) || { echo "시작 조건 미충족 — 시작하지 않는다" >&2; rm -f "$COND_TMP"; exit 1; }
elif (( ! C19_WT )) && [[ -n "$C19_DIRTY" ]]; then echo "simulate: 하네스 dirty($C19_DIRTY) — --worktree로" >&2; rm -f "$COND_TMP"; exit 2; fi
# k6 고정(하네스 리뷰 K7 · ADR-011 · M2): 캠페인 시작에 버전 · 바이너리 sha256을 plan.json에 적고 재개 · 회차마다 대조한다(다르면 멈춤)
k6_now() { K6V_NOW="$("$K6_BIN" version 2>/dev/null | head -1)"; K6S_NOW="$(sha256sum "$(command -v "$K6_BIN" 2>/dev/null)" 2>/dev/null | cut -d' ' -f1)"; }
k6_now
(( SIMU )) || [[ "$K6S_NOW" =~ ^[0-9a-f]{64}$ && -n "$K6V_NOW" ]] || { echo "k6 바이너리($K6_BIN)의 버전 · sha256을 읽지 못함" >&2; exit 2; }
mkdir -p "$ROOT"
if [[ -s "$ROOT/order.txt" ]]; then
  [[ "$(cat "$ROOT/order.txt")" == "$ORDER" ]] || { echo "이어서: order.txt가 다시 계산한 순서와 다르다" >&2; exit 2; }
  [[ "$(jq -r .sha "$ROOT/plan.json")" == "$SHA" ]] || { echo "이어서: 계획 SHA가 다르다" >&2; exit 2; }
  [[ "$(jq -r .harness_hash "$ROOT/plan.json")" == "$C19_HHASH" ]] || { echo "이어서: 동결본 해시가 계획과 다르다" >&2; exit 2; }
  [[ "$(jq -r '.ladder // ""' "$ROOT/plan.json")" == "$LADDER" ]] || { echo "이어서: 앱 CPU 계단이 계획과 다르다" >&2; exit 2; }
  (( SIMU )) || cmp -s "$IMAGES" "$ROOT/images.json" || { echo "이어서: images.json이 계획과 다르다" >&2; exit 2; }
  [[ "$(jq -r '.k6_version // ""' "$ROOT/plan.json")" == "$K6V_NOW" && "$(jq -r '.k6_sha256 // ""' "$ROOT/plan.json")" == "$K6S_NOW" ]] \
    || { echo "이어서: k6 바이너리가 캠페인 시작과 다르다 — 지금 '$K6V_NOW' · ${K6S_NOW:-없음} ≠ 시작 '$(jq -r '.k6_version // ""' "$ROOT/plan.json")' · $(jq -r '.k6_sha256 // ""' "$ROOT/plan.json")" >&2; exit 2; }
else
  echo "$ORDER" > "$ROOT/order.txt"
  (( SIMU )) || { cp "$IMAGES" "$ROOT/images.json"; cp "$START" "$ROOT/start-conditions.json"; }
  jq -n --arg sha "$SHA" --arg st "$STAGE" --arg k6 "$K6_BIN" --arg at "$(date -Is)" --arg hh "$C19_HHASH" --argjson bud "$BUDJ" --argjson sim "$SIMU" --arg lad "$LADDER" \
        --arg k6v "$K6V_NOW" --arg k6s "$K6S_NOW" \
    '{sha: $sha, stage: $st, k6_bin: $k6, k6_version: $k6v, k6_sha256: $k6s, created: $at, harness_hash: $hh, fixed: $bud.fixed, budget: $bud.stages[$st], ladder: $lad,
      simulate: ($sim == 1)}' > "$ROOT/plan.json"
fi
[[ -s "$COND_TMP" ]] && cp "$COND_TMP" "$ROOT/start-conditions.log"; rm -f "$COND_TMP"
LOG="$ROOT/CAMPAIGN.log"
RUN_MODE=(); (( SIMU )) && RUN_MODE=(--simulate) && (( C19_WT )) && RUN_MODE+=(--worktree)
# 분류(summarize19.kind_of와 같은 규칙): defect:* = 결함 · invalid 중 환경 사유(k6-conn-error · pc-mem-low · pc-link-down · k6-send-lag · k6-cpu-saturated ·
#   sse-conn-error · host-busy)가 하나라도 있으면 env · 그 밖 무효와 status 없는 시도는 harness · ok는 valid
kind_of() {
  case "$1" in "") echo harness; return ;; defect:*) echo defect; return ;; invalid:*) ;; *) echo valid; return ;; esac
  local r rs; IFS=, read -ra rs <<< "${1#invalid:}"
  for r in "${rs[@]}"; do case "$r" in pc-link-down|pc-mem-low|k6-conn-error|k6-send-lag|k6-cpu-saturated|sse-conn-error|host-busy|host-unreadable|pc-busy) echo env; return ;; esac; done
  echo harness
}
attempts_of() { local d="$ROOT/$2/rep$1" n; for n in $(ls -d "$d".attempt* 2>/dev/null | sed 's/.*\.attempt//' | sort -n); do cat "$d.attempt$n/status" 2>/dev/null || echo; done; [[ -d "$d" ]] && { cat "$d/status" 2>/dev/null || echo; }; }
final_down() { (( SIMU )) && return 0; REPO_ROOT="$REPO" bash "$SRC/run19.sh" --down --sha "$SHA" < /dev/null >> "$ROOT/runner.log" 2>&1 || echo "$(date -Is) 끝 내리기 실패 — 서버 확인" | tee -a "$LOG" >&2; }
K6_PIN_VERSION="$(jq -r '.k6_version // ""' "$ROOT/plan.json")" K6_PIN_SHA256="$(jq -r '.k6_sha256 // ""' "$ROOT/plan.json")"
run_one() {   # 인자: rep cell attempt [cpus] — 자리 = cell(sse) · cell/c<cpus>(resource)
  local slot="$2"; [[ -n "${4:-}" ]] && slot="$2/c$4"
  k6_now
  [[ "$K6V_NOW" == "$K6_PIN_VERSION" && "$K6S_NOW" == "$K6_PIN_SHA256" ]] \
    || { echo "멈춤: rep$1 $slot 앞 — k6 바이너리가 캠페인 시작과 다르다('$K6V_NOW' · ${K6S_NOW:-없음})" | tee -a "$LOG" >&2; final_down; exit 2; }
  echo "$(date -Is) RUN rep$1 $slot attempt$3" >> "$LOG"
  CAMPAIGN19=1 CAMPAIGN19_WORKTREE="$C19_WT" HARNESS_HASH19="$C19_HHASH" REPO_ROOT="$REPO" ADR19_DIR="$ADR19" SIM_PLAN="$SIM_PLAN_F" \
    K6_PIN_VERSION="$K6_PIN_VERSION" K6_PIN_SHA256="$K6_PIN_SHA256" \
    bash "$SRC/run19.sh" --sha "$SHA" --images "${IMAGES:-/dev/null}" --stage "$STAGE" --cell "$2" --rep "$1" --id "$CID" --attempt "$3" \
    ${4:+--cpus "$4"} --k6-bin "$K6_BIN" --results-root "$(dirname "$(dirname "$ROOT")")" "${RUN_MODE[@]}" < /dev/null >> "$ROOT/runner.log" 2>&1
  local st; st="$(st_of "$1" "$slot")"
  echo "$(date -Is) END rep$1 $slot attempt$3 ${st:-<status 없음>}" >> "$LOG"
  if [[ "$st" == *summarize-failed* ]]; then echo "멈춤: rep$1 $slot 요약기 예외(summarize-failed) — 사용자 보고 대상(재측정하지 않는다)" | tee -a "$LOG" >&2; final_down; exit 8; fi
  if [[ "$(kind_of "$st")" == defect ]]; then echo "멈춤: rep$1 $slot $st — 결함(M3) · 재측정하지 않고 보고" | tee -a "$LOG" >&2; final_down; exit 9; fi
  if [[ "$(kind_of "$st")" != valid ]]; then streak=$((streak + 1)); else streak=0; fi
  (( streak >= 5 )) && { echo "멈춤: 무효 연속 5회 — 환경 확인" | tee -a "$LOG" >&2; final_down; exit 3; }
  return 0
}
streak=0
# 재개 전 기존 결함(하네스 리뷰 루프 4 P1 · M3): 앞 실행이 남긴 defect:* 자리가 있으면 다른 자리를 재지 않고 곧바로 멈춘다(exit 9 — 추가 RUN 없음)
defects=$(while read -r seq k c; do [[ -n "$seq" ]] || continue
  if [[ "$STAGE" == resource ]]; then a="$(next_of "$k" "$c")"; [[ "$a" == *defect:* ]] && echo "#$seq rep$k $c $a"
  else [[ "$(kind_of "$(st_of "$k" "$c")")" == defect ]] && echo "#$seq rep$k $c $(st_of "$k" "$c")"; fi; done <<< "$ORDER")
if [[ -n "$defects" ]]; then echo "$(date -Is) 멈춤: 기존 결함 자리 $(wc -l <<< "$defects")개 — $(tr '\n' ' ' <<< "$defects")(M3 · 재측정하지 않고 보고)" | tee -a "$LOG" >&2; final_down; exit 9; fi
if [[ "$STAGE" == resource ]]; then
  MAX_RUNS_PER_SLOT=$(( $(wc -w <<< "$LADDER") * 5 ))   # 계단마다 처음 1 + 환경 2 + 하네스 2 — 넘으면 하네스 결함(무한 반복 방지)
  while read -r seq k c; do
    [[ -n "$seq" ]] || continue
    n=0
    while :; do
      act="$(next_of "$k" "$c")" || { echo "멈춤: summarize19.py --next 실패(rep$k $c)" | tee -a "$LOG" >&2; final_down; exit 8; }
      [[ "$act" == run\ * ]] || break
      read -r _ cpus att <<< "$act"
      n=$((n + 1)); (( n <= MAX_RUNS_PER_SLOT )) || { echo "멈춤: rep$k $c 계단 오르기가 끝나지 않음($n회)" | tee -a "$LOG" >&2; final_down; exit 2; }
      run_one "$k" "$c" "$att" "$cpus"
    done
    [[ "$act" == *defect:* ]] && { echo "멈춤: rep$k $c $act — 결함(M3) · 재측정하지 않고 보고" | tee -a "$LOG" >&2; final_down; exit 9; }
    [[ "$act" == done* ]] || { echo "멈춤: rep$k $c 다음 단계 판정 '$act'" | tee -a "$LOG" >&2; final_down; exit 2; }
    for tok in $act; do
      case "$tok" in
        skipped:*) echo "$(date -Is) SKIP rep$k $c 앱 CPU ${tok#skipped:} — 통과한 계단 위라 측정 안 함" >> "$LOG" ;;
        skipped_stuck:*) echo "$(date -Is) SKIP rep$k $c 앱 CPU ${tok#skipped_stuck:} — 무효로 남은 계단 위라 측정 안 함" >> "$LOG" ;;
        stuck:*) echo "$(date -Is) STUCK rep$k $c 앱 CPU ${tok#stuck:} — 재측정 상한을 다 써도 무효(판정 불가)" | tee -a "$LOG" >&2 ;;
        net_bound:*) echo "$(date -Is) NETBOUND rep$k $c 앱 CPU ${tok#net_bound:} 측정 안 함($(python3 -I "$SRC/plan19.py" --net-bound "$c"))" >> "$LOG" ;;
      esac
    done
    echo "$(date -Is) CLIMB rep$k $c $act" >> "$LOG"
  done <<< "$ORDER"
else
  while read -r seq k c; do
    if [[ -z "$(st_of "$k" "$c")" ]]; then
      att=$(( $(attempts_of "$k" "$c" | wc -l) + 1 ))
      run_one "$k" "$c" "$att"
    fi
  done <<< "$ORDER"
  for round in 1 2 3 4; do   # 재측정 — invalid만 · 자리마다 환경 2번 · 하네스 2번(따로) · 원래 순서대로
    ran=0
    while read -r seq k c; do
      st=$(sst_of "$k" "$c"); kd=$(kind_of "$st")
      [[ "$kd" == valid || "$kd" == defect ]] && continue   # 결함 자리는 재측정하지 않는다(P1 — 위 기존 결함 검사 · run_one exit 9가 먼저 멈춘다)
      hist=$(attempts_of "$k" "$c"); n=$(wc -l <<< "$hist")
      used=$(head -n $(( n - 1 )) <<< "$hist" | while IFS= read -r s; do kind_of "$s"; done | grep -cx "$kd"); (( n > 1 )) || used=0
      (( used < 2 )) || continue
      run_one "$k" "$c" $(( n + 1 )); ran=1
    done <<< "$ORDER"
    (( ran )) || break
  done
fi
final_down
missing=$(missing_of <<< "$ORDER")
if [[ -n "$missing" ]]; then echo "멈춤: 실행되지 않은 자리 $(wc -l <<< "$missing")개 — $(tr '\n' ' ' <<< "$missing")" | tee -a "$LOG" >&2; exit 6; fi
bad=$(find "$ROOT" -path '*/rep*/meta.json' -print 2>/dev/null | while IFS= read -r mf; do [[ "$(jq -r '.harness_hash // ""' "$mf")" == "$C19_HHASH" ]] || echo "$mf"; done)
if [[ -n "$bad" ]]; then echo "멈춤: 동결본과 다른 하네스 해시의 회차 — $bad" | tee -a "$LOG" >&2; exit 5; fi
bad=$(invalid_of <<< "$ORDER")
[[ -n "$bad" ]] && echo "무효로 남은 자리 $(wc -l <<< "$bad")개(재측정 상한 소진) — $(tr '\n' ' ' <<< "$bad")" | tee -a "$LOG" >&2
if (( SIMU )); then
  echo "simulate: $(grep -c . <<< "$ORDER")자리 모두 끝 · 해시 일치($ROOT)" | tee -a "$LOG"
  [[ "$STAGE" == resource ]] && { python3 -I "$SRC/summarize19.py" --campaign "$ROOT" > "$ROOT/campaign19.out" 2>&1 || { echo "끝 집계 실패(simulate) — $ROOT/campaign19.out" >&2; exit 7; }; }
  [[ -n "$bad" ]] && exit 4; exit 0
fi
python3 -I "$SRC/summarize19.py" --campaign "$ROOT" >> "$LOG" 2>&1 || { echo "끝 집계 실패 — $LOG" >&2; exit 7; }
echo "끝 — $ROOT/campaign19.json(기본값 결정은 사람이 한다)"
[[ -n "$bad" ]] && exit 4
exit 0
