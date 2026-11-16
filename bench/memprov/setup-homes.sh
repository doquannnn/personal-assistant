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

# --- hard set (BENCH_CASES=hard) -------------------------------------------------------------
# All three: soulv2's SOUL.md, chat sent through side-proxy (/agent) so it can hold provider calls
# until the chat is idle (run side-proxy with SIDE_IDLE=20, see hard.sh).
for t in hard-baseline hard-mem0 hard-mem0-nlp; do rm -rf "${D:?}/${t:?}"; done
cp -a "$D/baseline-soulv2" "$D/hard-baseline"
cp -a "$D/mem0" "$D/hard-mem0"; cp "$D/baseline-soulv2/SOUL.md" "$D/hard-mem0/SOUL.md"
"$HERE/patch-mem0-queue.py" "$D/hard-mem0/plugins/mem0/__init__.py"   # never drop a turn's sync
for t in hard-baseline hard-mem0; do
  sed -i 's|^    base_url: http://127.0.0.1:8080/v1$|    base_url: http://127.0.0.1:8095/agent/v1|' "$D/$t/config.yaml"
done
cp -a "$D/hard-mem0" "$D/hard-mem0-nlp"
# Extra deps go into the plugin's pyproject: Hermes rebuilds the plugin venv from it (uv.lock) on
# start, so anything installed by hand is removed. en_core_web_sm is a URL dependency Hermes does
# not resolve, so it is added afterwards (it survives: the start-up refresh keeps it).
python3 - "$D" <<'PY'
import pathlib, sys
D = pathlib.Path(sys.argv[1])
for t, extra in (("hard-mem0", ['"ollama"', '"qdrant-client>=1.9,<2"']),
                 ("hard-mem0-nlp", ['"ollama"', '"qdrant-client>=1.9,<2"', '"spacy>=3.7.0"', '"fastembed>=0.3.1"'])):
    p = D / t / "plugins/mem0/pyproject.toml"
    s = p.read_text()
    s = s.replace('    "httpx>=0.27,<1",\n]', '    "httpx>=0.27,<1",\n' + "".join(f"    {e},\n" for e in extra) + "]")
    p.write_text(s)
PY
for t in hard-mem0 hard-mem0-nlp; do BENCH_CFG=$t "$HERE/dcb" run --rm --no-deps hermes plugins enable mem0; done
V=$(cd "$D/hard-mem0-nlp" && ls -dt installs/*/environments/*/venv | head -1)
BENCH_CFG=hard-mem0-nlp "$HERE/dcb" run --rm --no-deps --user "$(id -u):$(id -g)" -e UV_CACHE_DIR=/tmp/uv \
  --entrypoint uv hermes pip install --python "/opt/data/$V/bin/python" \
  "https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl"

# hard-mem0-userfacts: hard-mem0 + what infra/mem0.sh does to the app's plugin so that mem0 stores
# facts about the user only (custom_instructions forwarded to mem0, text from infra/).
INFRA="$HERE/../../infra"
rm -rf "${D:?}/hard-mem0-userfacts"; cp -a "$D/hard-mem0" "$D/hard-mem0-userfacts"
python3 "$INFRA/mem0-patch-instructions.py" "$D/hard-mem0-userfacts/plugins/mem0/_backend.py"
python3 - "$D/hard-mem0-userfacts/mem0.json" "$INFRA/mem0-instructions.txt" <<'PY'
import json, pathlib, sys
p = pathlib.Path(sys.argv[1]); cfg = json.loads(p.read_text())
cfg["oss"]["custom_instructions"] = pathlib.Path(sys.argv[2]).read_text().strip()
p.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")
PY
