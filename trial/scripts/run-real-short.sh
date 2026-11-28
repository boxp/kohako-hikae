#!/bin/bash
# run-real-short.sh ARM PORT PLUGIN_DIR : 27 turns with real summaries (cap set in state/ARM/codex_cap), then 3 scripted recall turns.
T=$(cd "$(dirname "$0")/.." && pwd); cd "$T"; ARM=$1
bash scripts/mkhome.sh "$ARM" "$2" 80000 "$3" kohako-hikae >/dev/null
export TOOLSETS=file,session_search,todo,kohako-hikae
bash scripts/scenario2.sh "$ARM" 1 27; cp "state/$ARM/last-main.json" "state/$ARM/context-t27.json"
SAYS='28=前の記録を探して。RECALL:青い傘;29=前の記録を探して。RECALL:RX-55731;30=前の記録を探して。RECALL:暗証' bash scripts/scenario2.sh "$ARM" 28 30
