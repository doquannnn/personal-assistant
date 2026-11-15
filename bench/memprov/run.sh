#!/usr/bin/env bash
# Memory-provider bench, start to finish. Needs the live stack up (llm + llm-proxy on :8080).
#   bench/memprov/run.sh            # every config, 2 runs (several hours: run it in the background)
#   bench/memprov/run.sh -n 1 -c baseline,mem0
#
# One-time setup it does when missing: bge-m3 in Ollama, bench Hermes homes with the plugins
# installed and configured (bench/memprov/setup-homes.sh). Data: ~/.local/share/pa-membench.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
"$HERE/dcb" build hermes
"$HERE/dcb" up -d ollama qdrant supermemory side-proxy
docker exec pa-membench-ollama-1 ollama pull bge-m3 >/dev/null
[[ -d "${BENCH_DATA:-$HOME/.local/share/pa-membench}/homes/supermemory/plugins/supermemory" ]] || "$HERE/setup-homes.sh"
exec "$HERE/suite.py" "$@"
