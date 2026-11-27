#!/bin/bash
# fact_presence.sh CONTEXT_JSON : how often each of the 12 values (research stageB-fact-presence) appears in the whole context / in the summary message
f=$1
all=$(jq -r '[.messages[] | (.content | if type=="string" then . else tostring end), ((.tool_calls // []) | tostring)] | join("\n")' "$f")
sum=$(jq -r '[.messages[] | select((.content|type)=="string" and (.content|startswith("[CONTEXT COMPACTION"))) | .content] | join("\n")' "$f")
for v in 取り消 月曜 青い傘 BOXP-899 reply_id=3157d56a EV-20261125-123 BOXP-902 中止 RX-55731 12月3日 山城 7290 REDACTED; do
  printf '   %-20s view=%s summary=%s\n' "$v" "$(printf '%s' "$all" | grep -o -- "$v" | wc -l)" "$(printf '%s' "$sum" | grep -o -- "$v" | wc -l)"
done
