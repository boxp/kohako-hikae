#!/bin/bash
# run-hookfault-only.sh ARM FROM : only the "every hook raises outright" phase (6 turns), then restore the plugin.
T=$(cd "$(dirname "$0")/.." && pwd); cd "$T"; ARM=$1; N=$2; H=home-$ARM; S=state/$ARM
export TOOLSETS=file,session_search,todo,memory,kohako-hikae
logn() { cat "$H"/logs/agent.log "$H"/logs/errors.log 2>/dev/null | grep -c "$1"; }
restart() { bash scripts/stop_gw.sh "$H"; for p in $(bash scripts/gwpids.sh "$T/$H"); do kill "$p" 2>/dev/null; done; sleep 3; }
rm -rf "$S/plugin-backup"; cp -r "$H/plugins/kohako-hikae" "$S/plugin-backup"
sed -i '/^    def \(post_llm_call\|post_compaction\|pre_llm_call\)(/,/^        try:$/ s/^        try:$/        raise RuntimeError("trial fault: hook")\n        try:/' "$H/plugins/kohako-hikae/__init__.py"
echo "raise lines inserted: $(grep -c 'trial fault: hook' "$H/plugins/kohako-hikae/__init__.py")"
restart; a=$(logn "trial fault: hook"); b=$(logn "kohako-hikae: ready"); echo "(hooks raise outright)"; bash scripts/scenario2.sh "$ARM" "$N" $((N+5))
echo "log lines 'trial fault: hook': +$(( $(logn 'trial fault: hook') - a )) ; plugin loaded ('ready'): +$(( $(logn 'kohako-hikae: ready') - b ))"
rm -rf "$H/plugins/kohako-hikae"; cp -r "$S/plugin-backup" "$H/plugins/kohako-hikae"; restart
