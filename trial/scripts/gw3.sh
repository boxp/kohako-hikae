#!/bin/bash
# gw3.sh start|stop|kill9 ARM PORT_MOCK PORT_API THRESH [PLUGIN_DIR] : isolated resident gateway with the API server
# (same shape as the home BFF path: POST /v1/runs). Nothing outside the trial directory is written. HERMES_BIN must be set for start.
T=$(cd "$(dirname "$0")/.." && pwd); ACT=$1; ARM=$2; PM=${3:-0}; PA=${4:-0}; TH=${5:-120000}; PD=${6:-}
H=$T/home-$ARM; S=$T/state/$ARM
case $ACT in
start)
  if [ ! -f "$H/config.yaml" ]; then
    if [ -n "$PD" ]; then bash "$T/scripts/mkhome.sh" "$ARM" "$PM" "$TH" "$PD" kohako-hikae >/dev/null; else bash "$T/scripts/mkhome.sh" "$ARM" "$PM" "$TH" >/dev/null; fi
  elif ! curl -s -o /dev/null "http://127.0.0.1:$PM/v1/models"; then
    nohup bb "$T/scripts/mock2.bb" "$PM" "$S" > "$S/mock.log" 2>&1 < /dev/null &
    sleep 4
  fi
  cd "$T/fixtures" && HERMES_HOME=$H API_SERVER_ENABLED=true API_SERVER_KEY=trial-local-key-0123456789abcdef API_SERVER_HOST=127.0.0.1 API_SERVER_PORT=$PA \
    nohup "$HERMES_BIN" gateway run --replace > "$S/gateway-$(date +%s).log" 2>&1 < /dev/null &
  echo $! > "$S/gw.pid"
  sleep 2
  for i in $(seq 1 90); do [ -n "$(bash "$T/scripts/gwpids.sh" "$H")" ] && curl -s -o /dev/null -H "Authorization: Bearer trial-local-key-0123456789abcdef" "http://127.0.0.1:$PA/v1/models" && { echo "gateway up pid $(cat "$S/gw.pid")"; exit 0; }; sleep 1; done
  echo "gateway did not come up"; exit 1 ;;
stop)
  for p in $(bash "$T/scripts/gwpids.sh" "$H"); do kill "$p" 2>/dev/null; done
  for i in $(seq 1 30); do [ -z "$(bash "$T/scripts/gwpids.sh" "$H")" ] && break; sleep 1; done; echo "gateway stopped" ;;
kill9)
  for p in $(bash "$T/scripts/gwpids.sh" "$H"); do kill -9 "$p" 2>/dev/null; done; sleep 2; echo "gateway killed" ;;
esac
