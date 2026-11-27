#!/bin/bash
# stopmock.sh PORT... : stop the stand-in servers listening on the given ports (matched by exact argv, not by pattern on this shell)
for port in "$@"; do
  for pid in $(ps -eo pid=,args= | awk -v p="$port" '$0 ~ /mock2\.bb/ && $(NF-1)==p {print $1}'); do kill "$pid" 2>/dev/null; done
done
