#!/usr/bin/env bash
# Hard set (cases_hard.py) with provider calls deferred until the chat is idle, then the main set
# once more with deferred mem0 to compare latency with the first pass (no deferral).
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SIDE_IDLE="${SIDE_IDLE:-20}" "$HERE/dcb" up -d --force-recreate ollama qdrant side-proxy
BENCH_CASES=hard "$HERE/suite.py" -c hard-baseline,hard-mem0,hard-mem0-nlp -n 2 --out "$HERE/../runs/20261114-memprov-hard.jsonl"
"$HERE/suite.py" -c hard-mem0 -n 1 --out "$HERE/../runs/20261114-memprov-deferred.jsonl"
echo "HARD DONE"
