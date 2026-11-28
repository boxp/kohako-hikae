#!/bin/bash
# run-faults.sh ARM FROM : fault phases, each after stopping the local gateway so the changed plugin/config is loaded again.
# (The hook fault is put only at the top of the three hook functions, before their own try. A raise placed in register()
#  makes the plugin fail to load instead, which Hermes also survives.)
#   +0..5  the plugin's own code raises (caught by the plugin)     +6..11  every hook raises outright (isolated by Hermes)
#   +12..17 plugin removed from the config                         +18..19 plugin back
# Prints, per phase, the turn results and how many fault lines the log gained.
T=$(cd "$(dirname "$0")/.." && pwd); cd "$T"; ARM=$1; N=$2; H=home-$ARM; S=state/$ARM
export TOOLSETS=file,session_search,todo,memory,kohako-hikae
run() { bash scripts/scenario2.sh "$ARM" "$1" "$2"; }
logn() { cat "$H"/logs/agent.log "$H"/logs/errors.log 2>/dev/null | grep -c "$1"; }
restart() { bash scripts/stop_gw.sh "$H"; for p in $(bash scripts/gwpids.sh "$T/$H"); do kill "$p" 2>/dev/null; done; sleep 3; }
rm -rf "$S/plugin-backup"; cp -r "$H/plugins/kohako-hikae" "$S/plugin-backup"
sed -i 's/^    text = clean_text(flatten(role, content))$/    raise RuntimeError("trial fault: extract")/' "$H/plugins/kohako-hikae/core.py"
grep -q 'raise RuntimeError("trial fault: extract")' "$H/plugins/kohako-hikae/core.py" || { echo "fault not inserted: the line to replace was not found in core.py (update the sed above)" >&2; exit 1; }
restart; a=$(logn "trial fault: extract"); echo "(plugin code raises)"; run "$N" $((N+5)); echo "log lines 'trial fault: extract': +$(( $(logn 'trial fault: extract') - a )) / 'kohako-hikae: .* skipped' total $(logn 'kohako-hikae: .* skipped')"
rm -rf "$H/plugins/kohako-hikae"; cp -r "$S/plugin-backup" "$H/plugins/kohako-hikae"
sed -i '/^    def \(post_llm_call\|post_compaction\|pre_llm_call\)(/,/^        try:$/ s/^        try:$/        raise RuntimeError("trial fault: hook")\n        try:/' "$H/plugins/kohako-hikae/__init__.py"
restart; a=$(logn "trial fault: hook"); echo "(hooks raise outright)"; run $((N+6)) $((N+11)); echo "log lines 'trial fault: hook': +$(( $(logn 'trial fault: hook') - a ))"
rm -rf "$H/plugins/kohako-hikae"; cp -r "$S/plugin-backup" "$H/plugins/kohako-hikae"
sed -i 's/^  enabled: \[kohako-hikae\]$/  enabled: []/' "$H/config.yaml"
restart; a=$(logn "kohako-hikae: ready"); echo "(plugin removed)"; run $((N+12)) $((N+17)); echo "log lines 'kohako-hikae: ready': +$(( $(logn 'kohako-hikae: ready') - a )) ; deferred catalog has recall: $(jq -r '.tools[] | select(.function.name=="tool_search") | .function.description' $S/last-main.json | grep -c 'recall:')"
sed -i 's/^  enabled: \[\]$/  enabled: [kohako-hikae]/' "$H/config.yaml"
restart; a=$(logn "kohako-hikae: ready"); echo "(plugin back)"; run $((N+18)) $((N+19)); echo "log lines 'kohako-hikae: ready': +$(( $(logn 'kohako-hikae: ready') - a )) ; deferred catalog has recall: $(jq -r '.tools[] | select(.function.name=="tool_search") | .function.description' $S/last-main.json | grep -c 'recall:')"
echo "faults done"
