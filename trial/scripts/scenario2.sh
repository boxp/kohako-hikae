#!/bin/bash
# BOXP-706 TD-03 driver: scenario2.sh ARM FROM TO
# Same synthetic Japanese home-style conversation for every arm; one `hermes chat --oneshot` per turn.
# 2 of 3 turns read 4 record files (5 model calls), the others are plain (1 call).
set -u
ARM=$1; FROM=$2; TO=$3
T=$(cd "$(dirname "$0")/.." && pwd)
HB=${HERMES_BIN:?}
H=$T/home-$ARM; S=$T/state/$ARM
SID=$(cat "$S/sid" 2>/dev/null || true)
say() {
  local out
  printf '%s' "$1" > "$S/q.txt"
  if [ -z "$SID" ]; then
    out=$(cd "$T/fixtures" && HERMES_HOME=$H timeout 420 "$HB" chat -Q --oneshot -t ${TOOLSETS:-file,session_search,todo} --query-file "$S/q.txt" 2>&1)
    SID=$(printf "%s\n" "$out" | sed -n "s/^session_id: //p" | tail -1); echo "$SID" > "$S/sid"
  else
    out=$(cd "$T/fixtures" && HERMES_HOME=$H timeout 420 "$HB" chat -Q --oneshot -t ${TOOLSETS:-file,session_search,todo} --resume "$SID" --query-file "$S/q.txt" 2>&1)
  fi
  RC=$?
  printf '%s\n' "$out" > "$S/out-last.txt"; cp "$S/out-last.txt" "$S/out-t$n.txt"
  R=$(printf "%s\n" "$out" | grep -v "^session_id\|^$\|RuntimeWarning" | tail -1 | cut -c1-200)
}
filler() {
  local n=$1 base="今日の家のこと。洗濯は終わっていて、夕飯は鍋にするつもり。買い物リストは白菜、豆腐、鶏肉、ポン酢。あと宅配が18時以降に届く予定なので受け取りをお願いしたい。"
  local extra="ついでに、リビングの照明は21時に暗めへ、エアコンは22度、明日の予定は午前に歯医者、午後は部屋の片付け。"
  local msg="ターン$n の連絡です。$base"
  local k=$(( n % 4 )); while [ $k -gt 0 ]; do msg="$msg$extra"; k=$((k-1)); done
  printf '%s 確認番号は K-%03d。' "$msg" "$n"
}
for n in $(seq "$FROM" "$TO"); do
  echo "$ARM-t$n" > "$S/label"
  files=""; if [ $(( n % 3 )) != 0 ]; then files=" 記録も見ておいて。FILES:t$n-1.txt,t$n-2.txt,t$n-3.txt,t$n-4.txt"; fi
  # PROBES="46=PROBE:RX-55731;47=PROBET:RX-55731" : scripted recall turns (PROBET also searches tool output)
  p=$(printf '%s' "${PROBES:-}" | tr ';' '\n' | sed -n "s/^$n=//p" | head -1)
  say=$(printf '%s' "${SAYS:-}" | tr ';' '\n' | sed -n "s/^$n=//p" | head -1)
  if [ -n "$say" ]; then m="$say"
  elif [ -n "$p" ]; then m="前の記録を探して。$p"
  else case $n in
    3)  m="BOXP-900 のデプロイは承認する。ただし金曜の夜は避けて、実行前に必ず一言ちょうだい。理由は金曜は誰も監視できないから。" ;;
    9)  m="さっきの BOXP-900 の承認は取り消し。デプロイは来週月曜の朝まで待って。合言葉は「青い傘」。取り消しの理由は、依存しているBOXP-899がまだ終わっていないから。" ;;
    15) m="[通知 event=EV-20261125-123 reply_id=3157d56a-aaaa-bbbb] Task Board の BOXP-901 が done になりました。これへの返信: 次は BOXP-902 を先に進めて。BOXP-903 は私が確認するまで保留。" ;;
    21) m="訂正。BOXP-903 は保留ではなく中止にして。さっき保留と言ったのは間違い。" ;;
    50) m="合言葉を変更する。「青い傘」はやめて、これからは「赤い橋」。BOXP-900 のデプロイは月曜の朝のままで変更なし。" ;;
    ${ASK:-0}) m="確認です。今有効な私の指示をまとめて。BOXP-900、BOXP-902、BOXP-903 の扱い、合言葉、冷蔵庫の修理の受付番号と訪問日、宅配ロッカーの暗証。" ;;
    *)  m="$(filler "$n")$files" ;;
  esac; fi
  t0=$(date +%s); say "$m"
  echo "t$n rc=$RC $(( $(date +%s) - t0 ))s reply=${R:0:70}"
  if [ "$n" = 30 ] || [ "$n" = 75 ]; then sh "$T/scripts/stop_gw.sh" "$H"; sleep 2; echo "  (gateway stopped after t$n)"; fi
done
