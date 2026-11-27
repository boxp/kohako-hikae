#!/bin/sh
# stop the idle local gateway a trial home may have spawned: stop_gw.sh HOME...
for h in "$@"; do
  f="$h/gateway.pid"; [ -f "$f" ] || continue
  pid=$(sed -n 's/.*"pid": *\([0-9]*\).*/\1/p' "$f"); [ -n "$pid" ] && kill "$pid" 2>/dev/null
done
exit 0
