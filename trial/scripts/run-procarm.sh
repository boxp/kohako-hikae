#!/bin/bash
# run-procarm.sh ARM PORT PLUGIN_DIR : one `hermes chat --oneshot` process per turn, standard compression at 80K + kohako-hikae.
#   1-116  same conversation as research stage A (quantity)      117-123 filler, then hikae check (duplicates / missing values)
#   124-150 summaries fail (stand-in answers 500)                 151-156 hikae.db deleted before the turn
#   157-176 run-faults.sh: plugin code raises / hooks raise outright / plugin removed / plugin back
#   177-178 one memory write through the memory tool
# HERMES_BIN and PYBIN must be set. Nothing outside the trial directory is written.
T=$(cd "$(dirname "$0")/.." && pwd); cd "$T"; ARM=$1; PORT=$2; PD=$3; H=home-$ARM; S=state/$ARM
bash scripts/mkhome.sh "$ARM" "$PORT" 80000 "$PD" kohako-hikae >/dev/null; echo 1 > $S/dump_tools
export TOOLSETS=file,session_search,todo,memory,kohako-hikae
run() { bash scripts/scenario2.sh "$ARM" "$1" "$2"; }
memsum() { (cd "$H/memories" 2>/dev/null && find . -type f -exec sha256sum {} + | sort | sha256sum) || echo none; }
run 1 116; echo "memories@116 $(memsum)"
run 117 123
WITH_T50=1 "$PYBIN" scripts/hikae_check.py "$H" > $S/hikae-check-t123.txt 2>&1; cat $S/hikae-check-t123.txt
ls -la "$H/state.db" | awk '{print "state.db@123", $5}'
echo fail > $S/mode; run 124 150; echo mock > $S/mode; echo "memories@150 $(memsum)"
rm -rf "$H/plugin-data/kohako-hikae"; echo "(hikae.db deleted)"; run 151 156; "$PYBIN" scripts/hikae_check.py "$H" | head -3
bash scripts/run-faults.sh "$ARM" 157   # 157-176: plugin の例外・hook の例外・取り外し・戻す（各段の前に local gateway を止めて読み直させる）
SAYS="177=MEMO:好きな飲み物は麦茶" run 177 178; echo "memories@178 $(memsum)"; grep -rl "麦茶" "$H/memories" 2>/dev/null
echo "procarm done"
