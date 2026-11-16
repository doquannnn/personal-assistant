#!/usr/bin/env bash
# Đăng nhập Google cho MCP server Google Tasks (service google-tasks). Chạy trong container.
#
#   infra/google-tasks.sh check   0 = đã kết nối · 2 = cần đăng nhập lại · 3 = chưa cài OAuth client · 1 = lỗi khác
#   infra/google-tasks.sh auth    mở link in ra trong trình duyệt TRÊN MÁY NÀY, đồng ý quyền → token.json
#
# File nằm ở ~/.config/personal-assistant/google-tasks/ (PA_GTASKS_DIR), chmod 600, không vào git:
#   credentials.json  OAuth client "Desktop app" tải từ Google Cloud Console (infra/README.md mục 4e)
#   token.json        refresh token, do `auth` tạo
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$ROOT/infra/lib.sh"

DIR="${PA_GTASKS_DIR:-${PA_CONF_DIR:-$HOME/.config/personal-assistant}/google-tasks}"
run() { "$ROOT/dc" --profile tools run --rm --no-deps -T google-tasks-auth "$@"; }

need_client() {
  [[ -s "$DIR/credentials.json" ]] && return 0
  warn "Chưa có $DIR/credentials.json (OAuth client Google) — xem infra/README.md mục 4e."
  return 3
}

case "${1:-}" in
  check)
    need_client || exit 3
    run node scripts/check-auth.ts
    ;;
  auth)
    need_client || exit 3
    chmod 600 "$DIR/credentials.json"
    # Có tty: Ctrl+C dừng được lúc đang chờ callback.
    "$ROOT/dc" --profile tools run --rm --no-deps google-tasks-auth node scripts/auth.ts || exit 1
    run node scripts/check-auth.ts || exit $?
    # Server chỉ đọc token lúc khởi động: stack đang chạy thì nạp lại ngay.
    if [[ "$(docker inspect -f '{{.State.Status}}' personal-assistant-google-tasks-1 2>/dev/null)" == running ]]; then
      "$ROOT/dc" restart google-tasks >/dev/null && ok "Đã khởi động lại MCP server Google Tasks với token mới"
    fi
    ;;
  *)
    usage "$0"
    exit 2
    ;;
esac
