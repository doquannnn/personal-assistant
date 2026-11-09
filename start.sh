#!/usr/bin/env bash
# Bật toàn bộ Personal Assistant bằng một lệnh, Ctrl+C là tắt hết.
#
#   ./start.sh             LLM + Hermes + PWA (bản release, giống production)
#   ./start.sh --dev       PWA ở chế độ dev (hot reload r/R, thoát q)
#   ./start.sh --logs      kèm log của llama-server + hermes-gateway trên terminal
#   PORT=9000 ./start.sh   đổi cổng PWA (mặc định 8765)
#
# Thứ tự bật:
#   1. hermes-gateway (systemd user) -> kéo theo llama-server (WantedBy/PartOf)
#   2. đợi llama-server :8080 và Hermes API :8642 sẵn sàng
#   3. PWA qua ./dev.sh (chạy foreground)
# Khi thoát (Ctrl+C, q, đóng terminal, PWA lỗi): PWA dừng, rồi stop hermes-gateway
# -> llama-server dừng theo (PartOf), giải phóng VRAM/RAM.
# Dịch vụ chỉ chạy qua script này: lần chạy đầu sẽ tắt tự chạy lúc boot của gateway.
set -uo pipefail   # không -e: dịch vụ chậm phản hồi chỉ cảnh báo, không dừng script

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$ROOT/infra/lib.sh"

GATEWAY=hermes-gateway.service
LLM=llama-server.service

PWA_ARGS=(--release)
SHOW_LOGS=0
for arg in "$@"; do
  case "$arg" in
    --dev)     PWA_ARGS=() ;;
    --logs)    SHOW_LOGS=1 ;;
    -h|--help) usage "$0"; exit 0 ;;
    *)         die "Tham số lạ: $arg (xem ./start.sh --help)" 2 ;;
  esac
done

LOGS_PID=""
cleanup() {
  trap - EXIT INT TERM HUP
  echo
  [[ -n "$LOGS_PID" ]] && kill "$LOGS_PID" 2>/dev/null
  say "Đang dừng $GATEWAY + $LLM…"
  # Stop cả hai tường minh (PartOf đã đủ, nhưng phòng khi unit cài khác).
  systemctl --user stop "$GATEWAY" "$LLM"
  ok "Đã dừng toàn bộ dịch vụ."
}
trap cleanup EXIT
trap 'exit 130' INT TERM HUP

command -v tailscale >/dev/null && ! tailscale status >/dev/null 2>&1 \
  && warn "Tailscale chưa kết nối — client ngoài máy này sẽ không gọi được agent."

if systemctl --user is-enabled --quiet "$GATEWAY" 2>/dev/null \
   && systemctl --user disable --quiet "$GATEWAY"; then
  ok "Đã tắt tự chạy lúc boot của $GATEWAY (bật lại: systemctl --user enable $GATEWAY)"
fi

say "Bật $GATEWAY (kéo theo $LLM)…"
systemctl --user start "$GATEWAY" "$LLM" || die "Không start được dịch vụ"

if (( SHOW_LOGS )); then
  journalctl --user -f -n 0 -o cat -u "$GATEWAY" -u "$LLM" &
  LOGS_PID=$!
fi

# Model ~15GB nạp vào VRAM có thể mất cả phút ở lần chạy đầu.
wait_http "llama-server (:8080)" http://127.0.0.1:8080/health 180 \
  || warn "Xem log: journalctl --user -u $LLM -e"
wait_http "Hermes API (:8642)" http://127.0.0.1:8642/health 60 \
  || warn "Xem log: journalctl --user -u $GATEWAY -e"

say "Bật PWA — Ctrl+C để tắt tất cả."
"$ROOT/dev.sh" "${PWA_ARGS[@]}"
