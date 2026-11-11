#!/usr/bin/env bash
# BẢN CŨ (trước Docker): bật toàn bộ bằng systemd user unit, Ctrl+C là tắt hết.
# Giữ lại để quay về khi bản container (./start.sh) có vấn đề. Không chạy cùng lúc với ./start.sh.
#
#   infra/start-systemd.sh             LLM + Hermes + PWA (Caddy :8700) + ngrok + auto-deploy
#   infra/start-systemd.sh --dev       thêm Flutter dev server gọi Hermes thật, mở :8701
#                          (hot reload r/R, thoát q) — tương đương ./dev.sh --real
#   infra/start-systemd.sh --logs      kèm log của tất cả dịch vụ trên terminal
#
# Thứ tự bật:
#   1. hermes-gateway -> kéo theo llama-server, pa-llm-proxy, pa-llm-warmup (WantedBy/PartOf)
#   2. pa-web (Caddy: app/build/web + /api -> Hermes), pa-tunnel (ngrok, nếu đã
#      cấu hình), pa-deploy.timer (tự build khi origin/main có commit mới)
#   3. đợi các cổng sẵn sàng, in URL, rồi giữ terminal (hoặc chạy ./dev.sh với --dev)
# Khi thoát (Ctrl+C, đóng terminal, q ở --dev): stop toàn bộ unit ở trên,
# giải phóng cổng và VRAM/RAM của model.
# Dịch vụ chỉ chạy qua script này: mỗi lần chạy sẽ tắt tự chạy lúc boot của các
# unit trên (infra/install.sh có enable lại thì lần chạy sau tắt tiếp).
set -uo pipefail   # không -e: dịch vụ chậm phản hồi chỉ cảnh báo, không dừng script

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$ROOT/infra/lib.sh"

CONF_DIR="$HOME/.config/personal-assistant"
GATEWAY=hermes-gateway.service
LLM=llama-server.service
LLM_PROXY=pa-llm-proxy.service
WEB=pa-web.service
TUNNEL=pa-tunnel.service
DEPLOY_TIMER=pa-deploy.timer
# Unit tự chạy lúc boot nếu enable (llama-server chỉ đi theo gateway nên không cần).
BOOT_UNITS=("$GATEWAY" "$WEB" "$TUNNEL" "$DEPLOY_TIMER")
# Thứ tự stop: lối vào trước, model sau cùng. pa-deploy.service có thể đang build.
STOP_UNITS=("$TUNNEL" "$DEPLOY_TIMER" pa-deploy.service "$WEB" "$GATEWAY" "$LLM_PROXY" "$LLM")

DEV=0
SHOW_LOGS=0
for arg in "$@"; do
  case "$arg" in
    --dev)     DEV=1 ;;
    --logs)    SHOW_LOGS=1 ;;
    -h|--help) usage "$0"; exit 0 ;;
    *)         die "Tham số lạ: $arg (xem ./start.sh --help)" 2 ;;
  esac
done

# ngrok chỉ chạy được khi có authtoken + static domain (xem infra/README.md).
NGROK_DOMAIN="$( [[ -f "$CONF_DIR/tunnel.env" ]] && . "$CONF_DIR/tunnel.env"; echo "${NGROK_DOMAIN:-}")"
TUNNEL_READY=0
[[ -n "$NGROK_DOMAIN" ]] && grep -qs '^ *authtoken:' "$HOME/.config/ngrok/ngrok.yml" && TUNNEL_READY=1

LOGS_PID=""
HOLD_PID=""
cleanup() {
  trap - EXIT INT TERM HUP
  echo
  # Tiến trình nền của script không tương tác bỏ qua SIGINT, phải kill tay.
  [[ -n "$LOGS_PID$HOLD_PID" ]] && kill $LOGS_PID $HOLD_PID 2>/dev/null
  say "Đang dừng ${STOP_UNITS[*]}…"
  systemctl --user stop "${STOP_UNITS[@]}"
  ok "Đã dừng toàn bộ dịch vụ."
}
trap cleanup EXIT
trap 'exit 130' INT TERM HUP

for unit in "${BOOT_UNITS[@]}"; do
  if systemctl --user is-enabled --quiet "$unit" 2>/dev/null \
     && systemctl --user disable --quiet "$unit"; then
    ok "Đã tắt tự chạy lúc boot của $unit (bật lại: systemctl --user enable $unit)"
  fi
done

START_UNITS=("$GATEWAY" "$LLM" "$LLM_PROXY" "$WEB" "$DEPLOY_TIMER")
(( TUNNEL_READY )) && START_UNITS+=("$TUNNEL") \
  || warn "ngrok chưa cấu hình (authtoken/NGROK_DOMAIN) — bỏ qua $TUNNEL, xem infra/README.md mục 2."

say "Bật ${START_UNITS[*]}…"
systemctl --user start "${START_UNITS[@]}" || die "Không start được dịch vụ"

if (( SHOW_LOGS )); then
  journalctl --user -f -n 0 -o cat $(printf -- '-u %s ' "${STOP_UNITS[@]}") &
  LOGS_PID=$!
fi

# Model ~15GB nạp vào VRAM có thể mất cả phút ở lần chạy đầu.
wait_http "llama-server qua proxy (:8080)" http://127.0.0.1:8080/health 180 \
  || warn "Xem log: journalctl --user -u $LLM -e"
wait_http "Hermes API (:8642)" http://127.0.0.1:8642/health 60 \
  || warn "Xem log: journalctl --user -u $GATEWAY -e"
wait_http "PWA + /api qua Caddy (:8700)" http://127.0.0.1:8700/api/health 30 \
  || warn "Xem log: journalctl --user -u $WEB -e (chưa build? ./infra/deploy.sh)"
if (( TUNNEL_READY )); then
  # Header này bỏ qua trang cảnh báo của ngrok free.
  WAIT_HTTP_HEADER="ngrok-skip-browser-warning: 1" \
    wait_http "ngrok (https://$NGROK_DOMAIN)" "https://$NGROK_DOMAIN/api/health" 30 \
    || warn "Xem log: journalctl --user -u $TUNNEL -e"
fi

echo
say "iPhone/PWA: ${NGROK_DOMAIN:+https://$NGROK_DOMAIN · }local http://127.0.0.1:8700"
say "Preview (./preview.sh): ${NGROK_DOMAIN:+https://$NGROK_DOMAIN/preview/ · }local http://127.0.0.1:8700/preview/"
if (( DEV )); then
  say "Bật Flutter dev server — Ctrl+C để tắt tất cả."
  "$ROOT/dev.sh" --real
else
  say "Đang chạy — Ctrl+C để tắt tất cả."
  # Giữ terminal tới khi có tín hiệu; wait bị ngắt ngay khi Ctrl+C.
  if [[ -n "$LOGS_PID" ]]; then
    wait "$LOGS_PID"
  else
    sleep infinity & HOLD_PID=$!
    wait "$HOLD_PID"
  fi
fi
