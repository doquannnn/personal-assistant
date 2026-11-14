#!/usr/bin/env bash
# Template Hermes homes for the bench: baseline / mem0 / supermemory.
# Each is a copy of the live ~/.hermes config.yaml + SOUL.md (same model, toolsets, prompt as the
# app) with empty memories, its own .env (API server on 127.0.0.1:8651, no Telegram, no cloud
# keys) and, for the providers, the catalog plugin installed + enabled and pointed at the bench
# containers. suite.py copies a template into a fresh home for every run.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
D="${BENCH_DATA:-$HOME/.local/share/pa-membench}/homes"
KEY="$(cat "$HOME/.config/personal-assistant/api_key")"
for c in baseline mem0 supermemory; do
  rm -rf "$D/$c"; mkdir -p "$D/$c/memories"
  cp "$HOME/.hermes/config.yaml" "$HOME/.hermes/SOUL.md" "$D/$c/"
  : > "$D/$c/memories/USER.md"; : > "$D/$c/memories/MEMORY.md"
  printf 'API_SERVER_ENABLED=true\nAPI_SERVER_PORT=8651\nAPI_SERVER_KEY=%s\n' "$KEY" > "$D/$c/.env"
  chmod 600 "$D/$c/.env"
done

cat > "$D/mem0/mem0.json" <<'EOF'
{
  "mode": "oss",
  "user_id": "bench-user",
  "agent_id": "hermes",
  "sync_max_chars": 6000,
  "oss": {
    "llm": {"provider": "openai", "config": {"model": "local-model", "api_key": "local", "openai_base_url": "http://127.0.0.1:8095/mem0/v1", "temperature": 0.1, "max_tokens": 2000}},
    "embedder": {"provider": "ollama", "config": {"model": "bge-m3", "ollama_base_url": "http://127.0.0.1:11434", "embedding_dims": 1024}},
    "vector_store": {"provider": "qdrant", "config": {"host": "127.0.0.1", "port": 6333, "collection_name": "hermes_bench"}}
  }
}
EOF
SMKEY="$(cat "${BENCH_DATA:-$HOME/.local/share/pa-membench}/supermemory/api-key")"
printf 'SUPERMEMORY_API_KEY=%s\n' "$SMKEY" >> "$D/supermemory/.env"
echo '{ "base_url": "http://127.0.0.1:6767", "container_tag": "hermes-bench" }' > "$D/supermemory/supermemory.json"

for c in mem0 supermemory; do
  BENCH_CFG=$c "$HERE/dcb" run --rm --no-deps hermes plugins install "$c"
  BENCH_CFG=$c "$HERE/dcb" run --rm --no-deps hermes plugins enable "$c"
  sed -i "0,/^memory:/s//memory:\n  provider: $c/" "$D/$c/config.yaml"
  BENCH_CFG=$c "$HERE/dcb" run --rm --no-deps hermes memory status
done

# Hermes runs each plugin from its own venv inside the home (installs/*/environments/*/venv),
# created by `plugins enable` with only the plugin's declared deps. Mem0 OSS also needs the
# Ollama client for the embedder (the setup wizard would add it the same way).
V=$(cd "$D/mem0" && ls -d installs/*/environments/*/venv)
BENCH_CFG=mem0 "$HERE/dcb" run --rm --no-deps --user "$(id -u):$(id -g)" -e UV_CACHE_DIR=/tmp/uv \
  --entrypoint uv hermes pip install --python "/opt/data/$V/bin/python" ollama "qdrant-client>=1.9,<2"

# baseline-soul35: the app's SOUL.md + the memory rule of PR #35 (commit 483a77f), nothing else.
rm -rf "$D/baseline-soul35"; cp -a "$D/baseline" "$D/baseline-soul35"
cat "$HERE/soul35-memory-rule.md" >> "$D/baseline-soul35/SOUL.md"

# baseline-soulv2: the app's SOUL.md + the widened memory rule (soulv2-memory-rule.md).
rm -rf "$D/baseline-soulv2"; cp -a "$D/baseline" "$D/baseline-soulv2"
cat "$HERE/soulv2-memory-rule.md" >> "$D/baseline-soulv2/SOUL.md"
