#!/bin/bash
# gwpids.sh HOME_DIR : pids of `hermes gateway run` processes whose HERMES_HOME is exactly HOME_DIR (read from /proc, no pattern on this shell)
for pid in $(ps -eo pid=,args= | awk '/gateway run/ && !/awk/ {print $1}'); do
  tr '\0' '\n' < "/proc/$pid/environ" 2>/dev/null | grep -qx "HERMES_HOME=$1" && echo "$pid"
done
