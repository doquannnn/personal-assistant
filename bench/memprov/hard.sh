#!/usr/bin/env bash
# Hard set (cases_hard.py) with provider calls deferred until the chat is idle, then the main set
# once more with deferred mem0 to compare latency with the first pass (no deferral).
# Resumed 2026-11-14 after the live stack went down mid-run: hard-baseline r1 was already done.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT="$HERE/../runs/20261114-memprov-hard.jsonl"
SIDE_IDLE="${SIDE_IDLE:-20}" "$HERE/dcb" up -d ollama qdrant side-proxy
BENCH_CASES=hard "$HERE/suite.py" -c hard-mem0,hard-mem0-nlp -n 1 --out "$OUT"
BENCH_CASES=hard "$HERE/suite.py" -c hard-baseline,hard-mem0,hard-mem0-nlp -n 1 --first-run 2 --out "$OUT"
"$HERE/suite.py" -c hard-mem0 -n 1 --out "$HERE/../runs/20261114-memprov-deferred.jsonl"
echo "HARD DONE"
