#!/usr/bin/env bash
# Re-measure mem0 with llm-proxy's classify() ignoring the <memory-context> block (branch
# llm-proxy-skip-memory): chat goes side-proxy -> llm-proxy-alt :8081 (patched) -> llama-server.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export ALT_PROXY="${ALT_PROXY:?path to the patched llm-proxy.py}" SIDE_UPSTREAM=127.0.0.1:8081
SIDE_IDLE="${SIDE_IDLE:-20}" "$HERE/dcb" --profile alt-proxy up -d ollama qdrant llm-proxy-alt side-proxy
BENCH_CASES=hard "$HERE/suite.py" -c hard-mem0 -n 2 --out "$HERE/../runs/20261115-memprov-classify-hard.jsonl"
"$HERE/suite.py" -c hard-mem0 -n 1 --out "$HERE/../runs/20261115-memprov-classify-main.jsonl"
"$HERE/dcb" logs --no-log-prefix llm-proxy-alt > "$HERE/../runs/20261115-memprov-classify-proxy.log" 2>&1
echo "CLASSIFY DONE"
