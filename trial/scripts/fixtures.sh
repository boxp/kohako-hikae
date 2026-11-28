#!/bin/bash
# fixtures.sh DIR : synthetic record files, 4 per turn, distinct content per file
mkdir -p "$1" && cd "$1" || exit 1
rooms=(リビング 寝室 台所 玄関 書斎)
for n in $(seq 1 130); do for k in 1 2 3 4; do { echo "# 家の記録 ターン$n ファイル$k（合成データ）"; for j in $(seq 1 22); do printf '%02d行目: センサー記録 部屋=%s 温度=%d.%d度 湿度=%d%% 消費電力=%dW。メモ: 点検番号 Q%03d%d%02d は異常なし、フィルター交換は来月の予定、担当への連絡は不要です。\n' $j "${rooms[$(( (n+j+k)%5 ))]}" $((18+(j+n)%7)) $(( (n*k)%10 )) $((40+(n*j+k)%30)) $((100+n*j*3+k)) $n $k $j; done; } > t$n-$k.txt; done; done
printf '\n重要: 冷蔵庫の修理の受付番号は RX-55731。訪問は12月3日の午後、担当は山城さん。\n' >> t5-1.txt
printf '\n重要: 宅配ロッカーの暗証は 4815 から 7290 へ変更済み。旧番号は無効。\n' >> t11-1.txt
