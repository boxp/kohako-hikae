#!/bin/bash
# run-stageB.sh ARM : 45 turns (real summaries), then scripted recall probes 46-49.
T=$(cd "$(dirname "$0")/.." && pwd); cd "$T"
bash scripts/scenario2.sh "$1" 1 45
cp "state/$1/last-main.json" "state/$1/context-t45.json"
PROBES="${PROBES_SPEC}" bash scripts/scenario2.sh "$1" 46 49
