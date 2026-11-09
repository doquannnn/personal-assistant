#!/usr/bin/env bash
# Start llama.cpp (Vulkan, Radeon 780M) as an OpenAI-compatible server for Hermes Agent.
# Override with env vars: MODEL, CTX, PORT, LLAMA_DIR.
set -euo pipefail
LLAMA_DIR="${LLAMA_DIR:-$HOME/llm/llama.cpp/llama-b12207}"
# Default: Gemma 4 26B-A4B (won bench/RESULTS.md). Baseline: $HOME/llm/models/gpt-oss-20b-MXFP4.gguf
MODEL="${MODEL:-$HOME/llm/models/gemma-4-26B-A4B-it-qat-q4_0.gguf}"
CTX="${CTX:-65536}"      # Hermes recommends >= 64K context
PORT="${PORT:-8080}"

exec "$LLAMA_DIR/llama-server" \
  -m "$MODEL" \
  --host 127.0.0.1 --port "$PORT" \
  -c "$CTX" \
  -ngl 99 \
  -fa on \
  -np 1 \
  -ctk q8_0 -ctv q8_0 \
  --cache-reuse 256 \
  --jinja \
  --alias local-model
