#!/usr/bin/env bash
# Chạy Flutter app trên web và tự mở trình duyệt.
#
#   ./dev.sh             chế độ dev: hot reload (r), hot restart (R), thoát (q / Ctrl+C)
#   ./dev.sh --real      gọi Hermes thật (profile dev, dữ liệu riêng): mở
#                        http://127.0.0.1:8701 (Caddy proxy dev server + /api),
#                        cần ./start.sh đang chạy.
#                        Key: cat ~/.config/personal-assistant/api_key.dev
#   ./dev.sh --release   build release rồi serve bản tĩnh (giống production)
#   PORT=9000 ./dev.sh   đổi cổng (mặc định 8765; --real cần đúng 8765)
#
# Mặc định dùng client giả lập (MOCK=true), không cần server.
# Test trên iPhone: ./preview.sh.
#
# Khi thoát (q, Ctrl+C, đóng terminal) mọi tiến trình con bị dọn sạch,
# cổng được giải phóng.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$ROOT/infra/lib.sh"
APP="$ROOT/app"
PORT="${PORT:-8765}"
URL="http://localhost:$PORT"
MODE="dev"
MOCK="${MOCK:-true}"
for arg in "$@"; do
  case "$arg" in
    --release) MODE="release" ;;
    --real)    MOCK=false ;;
    -h|--help) usage "$0"; exit 0 ;;
    *)         die "Tham số lạ: $arg (xem ./dev.sh --help)" 2 ;;
  esac
done
DEFINES=(--dart-define="MOCK=$MOCK")
if [[ "$MOCK" == false ]]; then
  DEFINES+=(--dart-define=ENV=dev)
  # App gọi /api cùng origin; chỉ Caddy :8701 có /api bên cạnh dev server.
  [[ "$PORT" == 8765 ]] || die "--real cần PORT=8765 (Caddy :8701 proxy tới cổng này)"
  URL="http://127.0.0.1:8701"
  curl -sf -o /dev/null --max-time 2 "$URL/api/health" \
    || warn "Chưa gọi được $URL/api/health — chạy ./start.sh trước (hoặc pa-web chưa có site :8701)"
fi

FLUTTER="$(command -v flutter || echo "$HOME/flutter/bin/flutter")"
[[ -x "$FLUTTER" ]] || die "Không tìm thấy Flutter (PATH hoặc ~/flutter)"

port_pids() { lsof -ti "tcp:$PORT" -sTCP:LISTEN 2>/dev/null || true; }

if [[ -n "$(port_pids)" ]]; then
  warn "Cổng $PORT đang bị chiếm bởi:"
  ps -o pid=,cmd= -p "$(port_pids | paste -sd,)"
  read -rp "  Tắt tiến trình đó? [y/N] " ans
  [[ "$ans" =~ ^[Yy]$ ]] || die "Thử: PORT=$((PORT + 1)) ./dev.sh"
  kill $(port_pids) 2>/dev/null || true
  sleep 0.5
fi

OPENER_PID=""
cleanup() {
  trap - EXIT INT TERM HUP
  [[ -n "$OPENER_PID" ]] && kill "$OPENER_PID" 2>/dev/null || true
  # Dọn mọi tiến trình con (flutter tool, dart compiler, http server…).
  pkill -TERM -P $$ 2>/dev/null || true
  sleep 0.3
  local left; left="$(port_pids)"
  [[ -n "$left" ]] && kill -9 $left 2>/dev/null || true
  echo
  say "Đã dừng, cổng $PORT đã giải phóng."
}
trap cleanup EXIT
trap 'exit 130' INT TERM HUP

# Đợi server sẵn sàng rồi mở trình duyệt (chạy nền; build release có thể lâu).
{ wait_http "PWA" "$URL" 300 >/dev/null 2>&1 \
    && { xdg-open "$URL" >/dev/null 2>&1 || say "Mở: $URL"; }; } &
OPENER_PID=$!

cd "$APP"
say "$MODE · $URL"

if [[ "$MODE" == "release" ]]; then
  "$FLUTTER" build web --release "${DEFINES[@]}"
  python3 -m http.server "$PORT" --bind 127.0.0.1 --directory build/web
else
  "$FLUTTER" run -d web-server --web-hostname 127.0.0.1 --web-port "$PORT" "${DEFINES[@]}"
fi
