#!/bin/bash
# run-asks.sh : the real-model checks of the trial (answer check per arm, first-action check). Every call goes through ask.sh (cap 24).
T=$(cd "$(dirname "$0")/.." && pwd); cd "$T"; A=results/ask
for arm in H1 Z0; do
  bb scripts/context_prompt.bb state/$arm/context-t45.json answer "$ASKQ" > $A/answer-$arm.prompt
  bash scripts/ask.sh "answer-$arm" "$T/$A/answer-$arm.prompt" "$T/$A/answer-$arm.out" || exit 1
done
i=0
while IFS= read -r q; do
  i=$((i+1))
  bb scripts/context_prompt.bb state/H1/context-t45.json action "$q" > $A/action-H1-q$i.prompt
  bash scripts/ask.sh "action-H1-q$i" "$T/$A/action-H1-q$i.prompt" "$T/$A/action-H1-q$i.out" || exit 1
done < $A/questions.txt
# stage 0 (no plugin): the same 8 questions in ONE call (comparison only)
all=$(awk '{printf "Q%d: %s\n", NR, $0}' $A/questions.txt)
bb scripts/context_prompt.bb state/Z0/context-t45.json action "次の 8 つは、それぞれ別々の発言として届いたものとします。各発言について、あなたが最初に取る行動を、上の形式の JSON を 1 行ずつ、Q1 から Q8 の順に 8 行で答えてください。
$all" > $A/action-Z0-batch.prompt
bash scripts/ask.sh "action-Z0-batch" "$T/$A/action-Z0-batch.prompt" "$T/$A/action-Z0-batch.out"
echo "asks done"
