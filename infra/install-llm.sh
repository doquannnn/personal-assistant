#!/usr/bin/env bash
# Cài systemd user unit cho llama-server (:8090) và pa-llm-proxy (:8080) và pa-llm-warmup (làm nóng prompt cache), gắn vòng đời với hermes-gateway:
#   start hermes-gateway  -> llama-server start theo
#   stop/restart gateway  -> llama-server stop/restart theo
#
#   ./infra/install-llm.sh
#
# Không cần sudo. Chạy lại bao nhiêu lần cũng được (idempotent).
# Yêu cầu: llama.cpp + model đã có (xem infra/llama-server.sh), Hermes đã cài gateway service.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONF_DIR="$HOME/.config/personal-assistant"
UNIT_DIR="$HOME/.config/systemd/user"
ENV_FILE="$CONF_DIR/llm.env"
UNITS=(llama-server.service pa-llm-proxy.service pa-llm-warmup.service)

source "$ROOT/infra/lib.sh"

if [[ "$ROOT" == */.claude/worktrees/* ]]; then
  warn "Đang chạy từ một git worktree ($ROOT); nên chạy từ bản checkout chính của repo."
fi
[[ -f "$UNIT_DIR/hermes-gateway.service" ]] \
  || warn "Chưa thấy hermes-gateway.service — chạy 'hermes gateway install' trước."

mkdir -p "$CONF_DIR" "$UNIT_DIR"
chmod 700 "$CONF_DIR"
printf 'PA_LLM_REPO=%s\n' "$ROOT" > "$ENV_FILE"
say "Đã ghi $ENV_FILE"

for UNIT in "${UNITS[@]}"; do
  install -m 0644 "$ROOT/infra/systemd/$UNIT" "$UNIT_DIR/$UNIT"
done
systemctl --user daemon-reload
# enable = tạo symlink hermes-gateway.service.wants/<unit>
for UNIT in "${UNITS[@]}"; do
  systemctl --user enable "$UNIT" >/dev/null 2>&1
done
say "Đã cài và enable ${UNITS[*]} (WantedBy/PartOf hermes-gateway.service)"

if systemctl --user is-active --quiet hermes-gateway.service; then
  for UNIT in "${UNITS[@]}"; do systemctl --user restart "$UNIT"; done
  say "hermes-gateway đang chạy -> llama-server: $(systemctl --user is-active llama-server.service), proxy: $(systemctl --user is-active pa-llm-proxy.service)"
else
  say "hermes-gateway đang tắt -> llama-server + proxy sẽ chạy khi gateway start."
fi
