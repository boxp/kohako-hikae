#!/bin/bash
# ask.sh LABEL PROMPT_FILE OUT_FILE : one real model call through the official Codex CLI (gpt-5.6-luna, effort low, read-only, no tools needed).
# Refuses when the trial-wide count of real calls (summaries + asks) would exceed REAL_CALL_CAP (default 24), or after a usage-limit refusal.
T=$(cd "$(dirname "$0")/.." && pwd); L=$1; P=$2; O=$3; CAP=${REAL_CALL_CAP:-24}
mkdir -p "$T/results" "$T/ask-work"
n=$(cat "$T"/state/*/codex-calls.jsonl "$T/results/ask-calls.jsonl" 2>/dev/null | wc -l)
if [ -f "$T/results/quota-stop" ]; then echo "stop: usage limit was refused earlier"; exit 3; fi
if [ "$n" -ge "$CAP" ]; then echo "stop: real call cap $CAP reached ($n)"; exit 3; fi
t0=$(date +%s%3N)
err=$( (cd "$T/ask-work" && timeout 240 codex exec --skip-git-repo-check --ephemeral -m gpt-5.6-luna -c model_reasoning_effort=low -s read-only -o "$O" - < "$P") 2>&1 >/dev/null); rc=$?
quota=false; printf '%s' "$err" | grep -qiE 'usage limit|rate limit|\b429\b' && { quota=true; touch "$T/results/quota-stop"; }
tok=$(printf '%s' "$err" | grep -iA1 'tokens used' | tail -1 | tr -d ' ')
printf '{"n":%s,"label":"%s","exit":%s,"ms":%s,"prompt_bytes":%s,"out_bytes":%s,"tokens":"%s","quota":%s}\n' "$((n+1))" "$L" "$rc" "$(( $(date +%s%3N) - t0 ))" "$(wc -c < "$P")" "$(wc -c < "$O" 2>/dev/null || echo 0)" "$tok" "$quota" >> "$T/results/ask-calls.jsonl"
exit $rc
