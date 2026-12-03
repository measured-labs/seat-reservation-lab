#!/usr/bin/env bash
# ADR-019 하네스 파일 해시 — run19.sh · campaign19.sh 공통(ADR-018 hhash18.sh와 같은 규칙). ADR-014 · 009 하네스는 source · import로 쓰므로 함께 묶는다
#   (run19.sh → lib14.sh → lib.sh · pclink14.sh · pccheck14.sh / map19.js → lib14.js → common.js / compose: ADR-009 compose.yml · tmpfs · ADR-014 expiry 오버레이 위에 map19 · local19).
#   hhash19.sh --paths   → 하네스 경로(한 줄에 하나 — git diff · git archive · 해시가 같은 목록을 쓴다)
#   hhash19.sh <트리 뿌리> → sha256(64자) 한 줄 — 경로 아래 파일(k6/ADR-019/results · __pycache__ 제외)을 상대 경로 순서로 sha256sum한 목록의 sha256
set -uo pipefail
HPATHS19=(k6/ADR-019 k6/ADR-014/scripts k6/ADR-014/scenarios k6/ADR-014/compose.expiry.yml
          k6/ADR-009/scripts k6/ADR-009/scenarios k6/ADR-009/compose.yml k6/ADR-009/compose.tmpfs.yml)
if [[ "${1:-}" == --paths ]]; then printf '%s\n' "${HPATHS19[@]}"; exit 0; fi
[[ -n "${1:-}" ]] || { echo "인자: <트리 뿌리> | --paths" >&2; exit 2; }
cd "$1" || exit 1
for p in "${HPATHS19[@]}"; do [[ -e "$p" ]] || { echo "hhash19: $1에 $p 없음" >&2; exit 1; }; done
out=$(find "${HPATHS19[@]}" \( -path k6/ADR-019/results -o -name __pycache__ \) -prune -o -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum) || exit 1
out="${out%% *}"
[[ "$out" =~ ^[0-9a-f]{64}$ ]] || exit 1
echo "$out"
