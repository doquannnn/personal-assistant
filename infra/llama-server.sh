#!/usr/bin/env bash
# Start llama.cpp (Vulkan, Radeon 780M) as an OpenAI-compatible server for Hermes Agent.
# Override with env vars: MODEL, MMPROJ, CTX, NP, CTXCP, CACHE_RAM, HOST, PORT, LLAMA_DIR, EXTRA_ARGS,
# CHAT_TEMPLATE (jinja file; "none" = the model's own template).
# Host-RAM caches are capped (defaults are 32 SWA checkpoints/slot + up to 8 GiB of prompt
# cache, which grew llama-server to ~6 GiB RSS and ate the 8 GiB we keep free for work).
# CACHE_RAM (~500-720 MiB per prompt prefix) keeps 2 prefixes, e.g. app (API) and Telegram,
# whose prompts differ near the top: with 1 slot every switch would re-prefill ~5.8K tokens
# (~12 s) unless the other prefix can be restored from this cache. It is a cap, not a reservation.
set -euo pipefail
LLAMA_DIR="${LLAMA_DIR:-$HOME/llm/llama.cpp/llama-b12207}"
# Default: Gemma 4 26B-A4B (won bench/RESULTS.md). Baseline: $HOME/llm/models/gpt-oss-20b-MXFP4.gguf
# Vision (photos from the app): the model's multimodal projector. Defaults to Gemma 4's only
# when MODEL is the default; "" = text only. A missing file is skipped with a warning.
#   curl -L -o ~/llm/models/mmproj-gemma-4-26B-A4B-it-Q8_0.gguf \
#     https://huggingface.co/ggml-org/gemma-4-26B-A4B-it-GGUF/resolve/main/mmproj-gemma-4-26B-A4B-it-Q8_0.gguf
if [[ -z "${MODEL:-}" ]]; then
  MODEL="$HOME/llm/models/gemma-4-26B-A4B-it-qat-q4_0.gguf"
  MMPROJ="${MMPROJ-$HOME/llm/models/mmproj-gemma-4-26B-A4B-it-Q8_0.gguf}"
fi
# The projector runs on the CPU and each image is capped at IMAGE_MAX_TOKENS. Measured on the
# 780M (bench/RESULTS.md, 2026-11-12): model + KV already fill the GPU's memory (2 GiB VRAM +
# 14.3 GiB GTT); the projector on the GPU ran out of it ("Not enough memory for command
# submission" -> vk::DeviceLostError) at 512 tokens, and at 280 under load (4 photos, long
# prompt). CPU encode: 512 tokens ~14 s, 280 tokens ~7 s, same answers; more threads don't help.
# MMPROJ_OFFLOAD=1 puts it back on the GPU (only with free GPU memory).
MMPROJ_ARGS=()
if [[ -n "${MMPROJ:-}" ]]; then
  if [[ -f "$MMPROJ" ]]; then
    MMPROJ_ARGS=(--mmproj "$MMPROJ" --image-max-tokens "${IMAGE_MAX_TOKENS:-280}")
    [[ "${MMPROJ_OFFLOAD:-0}" == 1 ]] || MMPROJ_ARGS+=(--no-mmproj-offload)
  else
    echo "llama-server.sh: MMPROJ $MMPROJ not found; starting without vision" >&2
  fi
fi
CTX="${CTX:-65536}"      # Hermes recommends >= 64K context
# One slot: the agent prompt stays cached. Hermes' LLM title call is disabled (see
# agent/hermes-config.example.yaml); with 2 slots it raced chat turns and the next turn
# could land on the empty slot and re-prefill the whole prompt.
NP="${NP:-1}"
PORT="${PORT:-8090}"    # internal; Hermes talks to infra/llm-proxy.py on :8080

# Gemma 4: our copy of the template understands pa_thinking from infra/llm-proxy.py
# (thinking really off after tool results, no dropped replies); see the file's comment.
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ -z "${CHAT_TEMPLATE:-}" && "$(basename "$MODEL")" == gemma-4-* \
      && -f "$HERE/chat-templates/gemma-4.jinja" ]]; then
  CHAT_TEMPLATE="$HERE/chat-templates/gemma-4.jinja"
fi
TEMPLATE_ARGS=()
[[ -n "${CHAT_TEMPLATE:-}" && "$CHAT_TEMPLATE" != none ]] && TEMPLATE_ARGS=(--chat-template-file "$CHAT_TEMPLATE")

# GPU memory is shared with the desktop: the 780M has 2 GiB VRAM + 14.3 GiB GTT for EVERY
# process, and GNOME Shell (Wayland compositor) aborts when its own command submission fails
# with ENOMEM -> the whole session dies and you land on the login screen (journal 2026-11-12
# 14:17: "amdgpu: The CS has been rejected (-12)", org.gnome.Shell core-dump). With -ngl 99 the
# model + 64K KV + compute took ~15.2 of the 16.0 GiB free, leaving the desktop ~0.8 GiB.
# So no -ngl: --fit (on by default) only adjusts unset args, and with -ngl unset it keeps
# FIT_TARGET MiB free on the GPU by moving the MoE experts of the last layers to the CPU.
# --no-host is required for that to free anything: by default those "CPU" weights go into a
# Vulkan_Host buffer = pinned memory that amdgpu also counts as GTT (measured: GTT unchanged).
# Measured (bench/RESULTS.md, Gemma 4, 64K, 2K-token prompt): 3072 -> GPU 13.2 GiB, desktop
# ~3.1 GiB free, prefill ~350 t/s, gen ~22 t/s; 2048 -> 14.4 GiB, ~440 / ~23 t/s;
# old -ngl 99 -> ~16 GiB, ~550 / ~26 t/s. FIT_TARGET=2048 if you want speed over margin.
FIT_TARGET="${FIT_TARGET:-3072}"

exec "$LLAMA_DIR/llama-server" \
  -m "$MODEL" "${MMPROJ_ARGS[@]}" \
  --host "${HOST:-127.0.0.1}" --port "$PORT" \
  -c "$CTX" \
  --fit on --fit-target "$FIT_TARGET" --no-host \
  -fa on \
  -np "$NP" -kvu \
  -ctk q8_0 -ctv q8_0 \
  --cache-reuse 256 \
  -ctxcp "${CTXCP:-8}" --cache-ram "${CACHE_RAM:-2048}" \
  --jinja "${TEMPLATE_ARGS[@]}" \
  --alias local-model \
  ${EXTRA_ARGS:-}
