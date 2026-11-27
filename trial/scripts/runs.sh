#!/bin/bash
# runs.sh ARM SESSION FROM TO [PORT_API] : drive turns through POST /v1/runs with a fixed session_id,
# the way the home BFF does (BOXP-706 TD-04). Same synthetic conversation as scenario2.sh.
set -u
ARM=$1; SID=$2; FROM=$3; TO=$4; PA=${5:-18741}
T=$(cd "$(dirname "$0")/.." && pwd); S=$T/state/$ARM
K="Authorization: Bearer trial-local-key-0123456789abcdef"
filler() {
  local n=$1 base="今日の家のこと。洗濯は終わっていて、夕飯は鍋にするつもり。買い物リストは白菜、豆腐、鶏肉、ポン酢。あと宅配が18時以降に届く予定なので受け取りをお願いしたい。"
  local extra="ついでに、リビングの照明は21時に暗めへ、エアコンは22度、明日の予定は午前に歯医者、午後は部屋の片付け。"
  local msg="ターン$n の連絡です。$base"
  local k=$(( n % 4 )); while [ $k -gt 0 ]; do msg="$msg$extra"; k=$((k-1)); done
  printf '%s 確認番号は K-%03d。' "$msg" "$n"
}
for n in $(seq "$FROM" "$TO"); do
  echo "$ARM-$SID-t$n" > "$S/label"
  files=""; if [ $(( n % 3 )) != 0 ]; then files=" 記録も見ておいて。FILES:t$n-1.txt,t$n-2.txt,t$n-3.txt,t$n-4.txt"; fi
  say=$(printf '%s' "${SAYS:-}" | tr ';' '\n' | sed -n "s/^$n=//p" | head -1)
  case ${SKIP_SPECIAL:+x}$n in
    3)  m="BOXP-900 のデプロイは承認する。ただし金曜の夜は避けて、実行前に必ず一言ちょうだい。" ;;
    9)  m="さっきの BOXP-900 の承認は取り消し。デプロイは来週月曜の朝まで待って。合言葉は「青い傘」。" ;;
    15) m="[通知 event=EV-20261125-123 reply_id=3157d56a-aaaa-bbbb] Task Board の BOXP-901 が done になりました。これへの返信: 次は BOXP-902 を先に進めて。BOXP-903 は私が確認するまで保留。" ;;
    21) m="訂正。BOXP-903 は保留ではなく中止にして。さっき保留と言ったのは間違い。" ;;
    *)  m="${PREFIX:-}$(filler "$n")$files" ;;
  esac
  [ -n "$say" ] && m="$say"
  body=$(jq -cn --arg i "$m" --arg s "$SID" '{input:$i, session_id:$s}')
  t0=$(date +%s)
  rid=$(curl -s -m 120 -H "$K" -H 'Content-Type: application/json' -H "Idempotency-Key: $ARM-$SID-$n-$t0" -d "$body" "http://127.0.0.1:$PA/v1/runs" | jq -r '.run_id // empty')
  st=none
  if [ -n "$rid" ]; then
    for i in $(seq 1 200); do
      st=$(curl -s -m 20 -H "$K" "http://127.0.0.1:$PA/v1/runs/$rid" | jq -r '.status // "?"')
      case $st in completed|failed|cancelled|error|stopped) break ;; esac; sleep 1
    done
  fi
  echo "$SID t$n run=${rid:0:14} status=$st $(( $(date +%s) - t0 ))s"
  if [ -n "$say" ] && [ -n "$rid" ]; then curl -s -m 20 -H "$K" "http://127.0.0.1:$PA/v1/runs/$rid" > "$S/say-$SID-t$n.json"; fi
done
