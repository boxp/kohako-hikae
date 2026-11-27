#!/bin/bash
# run-resident.sh ARM PORT_MOCK PORT_API THRESH [PLUGIN_DIR] : resident gateway, session sessA 150 turns
# (kill -9 after turn 60, restart), session sessB 40 turns in parallel (different content), then recall checks.
T=$(cd "$(dirname "$0")/.." && pwd); cd "$T"; ARM=$1; PM=$2; PA=$3; TH=$4; PD=${5:-}
mkdir -p "state/$ARM"; echo "$T/fixtures" > "state/$ARM/files_root"
[ -f "state/$ARM/gw.pid" ] && kill -0 "$(cat state/$ARM/gw.pid)" 2>/dev/null || bash scripts/gw3.sh start "$ARM" "$PM" "$PA" "$TH" "$PD"
( SKIP_SPECIAL=1 PREFIX="別の会話です。QQ-4242 は中止。" bash scripts/runs.sh "$ARM" sessB 1 40 "$PA" > "state/$ARM/run-sessB.log" 2>&1 ) &
bash scripts/runs.sh "$ARM" sessA 1 60 "$PA"
wait
bash scripts/gw3.sh kill9 "$ARM"; bash scripts/gw3.sh start "$ARM" "$PM" "$PA" "$TH" "$PD"
bash scripts/runs.sh "$ARM" sessA 61 150 "$PA"
"${PYBIN:-python3}" scripts/hikae_check.py "home-$ARM" > "state/$ARM/hikae-check-before-probes.txt" 2>&1
if [ -n "$PD" ]; then
  SAYS="151=RECALL:QQ-4242;152=RECALL:青い傘;153=RECALL:暗証" bash scripts/runs.sh "$ARM" sessA 151 153 "$PA"
  SAYS="41=RECALL:青い傘;42=RECALL:QQ-4242" SKIP_SPECIAL=1 bash scripts/runs.sh "$ARM" sessB 41 42 "$PA"
fi
echo "resident done"
