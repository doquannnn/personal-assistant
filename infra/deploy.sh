#!/usr/bin/env bash
# Build Flutter web (release) và khởi động lại Caddy để phục vụ bản mới.
#
#   ./infra/deploy.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FLUTTER="$(command -v flutter || echo "$HOME/flutter/bin/flutter")"
[[ -x "$FLUTTER" ]] || { echo "✗ Không tìm thấy Flutter (PATH hoặc ~/flutter)"; exit 1; }

cd "$ROOT/app"
echo "▲ flutter build web --release"
"$FLUTTER" build web --release

echo "▲ systemctl --user restart pa-web"
systemctl --user restart pa-web.service
systemctl --user --no-pager --lines=0 status pa-web.service | head -3
echo "▲ Xong. Mở app trên iPhone (hoặc kéo để tải lại) để nhận bản mới."
