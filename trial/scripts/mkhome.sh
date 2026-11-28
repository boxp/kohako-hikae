#!/bin/bash
# mkhome.sh ARM PORT THRESH [PLUGIN_DIR PLUGIN_NAME] : isolated HERMES_HOME + stand-in server. EXTRA_YAML appended.
T=$(cd "$(dirname "$0")/.." && pwd); ARM=$1; PORT=$2; TH=$3; PD=${4:-}; PN=${5:-}
H=$T/home-$ARM; S=$T/state/$ARM; mkdir -p "$H/plugins" "$S"
{ cat <<Y
model:
  provider: custom
  default: mock-sol
  base_url: http://127.0.0.1:$PORT/v1
  api_key: dummy-local
  context_length: 272000
compression:
  enabled: true
  threshold_tokens: $TH
Y
[ -n "$PN" ] && printf 'plugins:\n  enabled: [%s]\n' "$PN"
printf '%s\n' "${EXTRA_YAML:-}"; } > "$H/config.yaml"
[ -n "$PD" ] && { rm -rf "$H/plugins/$PN"; cp -r "$PD" "$H/plugins/$PN"; }
[ -f "$S/mode" ] || echo mock > "$S/mode"
if ! curl -s -o /dev/null "http://127.0.0.1:$PORT/v1/models"; then
  nohup bb "$T/scripts/mock2.bb" "$PORT" "$S" > "$S/mock.log" 2>&1 < /dev/null &
  for i in $(seq 1 30); do curl -s -o /dev/null "http://127.0.0.1:$PORT/v1/models" && break; sleep 1; done
fi
echo "home $H mock:$PORT"
