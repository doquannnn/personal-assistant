#!/usr/bin/env bash
# Cài systemd user unit cho llama-server, gắn vòng đời với hermes-gateway:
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
UNIT=llama-server.service

say()  { printf '\033[1;34m▲\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m!\033[0m %s\n' "$*"; }

if [[ "$ROOT" == */.claude/worktrees/* ]]; then
  warn "Đang chạy từ một git worktree ($ROOT); nên chạy từ bản checkout chính của repo."
fi
[[ -f "$UNIT_DIR/hermes-gateway.service" ]] \
  || warn "Chưa thấy hermes-gateway.service — chạy 'hermes gateway install' trước."

mkdir -p "$CONF_DIR" "$UNIT_DIR"
chmod 700 "$CONF_DIR"
printf 'PA_LLM_REPO=%s\n' "$ROOT" > "$ENV_FILE"
say "Đã ghi $ENV_FILE"

install -m 0644 "$ROOT/infra/systemd/$UNIT" "$UNIT_DIR/$UNIT"
systemctl --user daemon-reload
# enable = tạo symlink hermes-gateway.service.wants/llama-server.service
systemctl --user enable "$UNIT" >/dev/null 2>&1
say "Đã cài và enable $UNIT (WantedBy/PartOf hermes-gateway.service)"

if systemctl --user is-active --quiet hermes-gateway.service; then
  systemctl --user restart "$UNIT"
  say "hermes-gateway đang chạy -> llama-server: $(systemctl --user is-active "$UNIT")"
else
  say "hermes-gateway đang tắt -> llama-server sẽ chạy khi gateway start."
fi
