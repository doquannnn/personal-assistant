#!/usr/bin/env bash
# Bật toàn bộ Personal Assistant bằng một lệnh, Ctrl+C là tắt hết. Mọi thứ chạy trong container.
#
#   ./start.sh             LLM + Hermes + PWA (Caddy :8700) + ngrok + auto-deploy
#   ./start.sh --logs      kèm log của tất cả container trên terminal
#   ./start.sh --build     build lại mọi image trước khi bật
#
# Container (compose.yaml, gọi qua ./dc):
#   llm (llama.cpp Vulkan :8090) ← llm-proxy (:8080) ← agent (Hermes :8642) ← web (Caddy :8700)
#   ← tunnel (ngrok, nếu đã cấu hình); llm-warmup chạy một lần rồi thoát.
# Bản web chính nằm trong image pa-web, do pa-deploy.timer build lại khi origin/main có commit mới.
# Khi thoát (Ctrl+C, đóng terminal): `docker compose down` toàn bộ, giải phóng cổng và
# VRAM/RAM của model. Dữ liệu (~/.hermes) nằm ngoài container nên không mất.
set -uo pipefail   # không -e: dịch vụ chậm phản hồi chỉ cảnh báo, không dừng script

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$ROOT/infra/lib.sh"

CONF_DIR="$HOME/.config/personal-assistant"
HERMES_ENV="${PA_HERMES_HOME:-$HOME/.hermes}/.env"
DEPLOY_TIMER=pa-deploy.timer

SHOW_LOGS=0; BUILD=0
for arg in "$@"; do
  case "$arg" in
    --logs)    SHOW_LOGS=1 ;;
    --build)   BUILD=1 ;;
    -h|--help) usage "$0"; exit 0 ;;
    *)         die "Tham số lạ: $arg (xem ./start.sh --help)" 2 ;;
  esac
done

# Một bản duy nhất: bản cũ còn chạy (hoặc đang `down` lúc thoát) mà bản mới `up` song song thì
# hai bên giẫm nhau — container bản cũ đang dừng bị bản mới tưởng còn sống, hoặc `down` của bản
# cũ tắt luôn container của bản mới. Khoá giữ suốt đời script, kể cả lúc dọn dẹp; tiến trình con
# chạy lâu đóng fd 9 (9>&-) để không giữ khoá hộ.
mkdir -p "$CONF_DIR"
exec 9>"$CONF_DIR/start.lock"
if ! flock -n 9; then
  say "start.sh khác đang chạy hoặc đang dọn dẹp — chờ tối đa 90 s…"
  flock -w 90 9 || die "start.sh khác vẫn đang chạy. Ctrl+C ở terminal đó trước rồi chạy lại."
fi

docker info >/dev/null 2>&1 \
  || die "Không gọi được Docker (chưa cài, daemon tắt, hoặc bạn chưa ở nhóm docker — đăng nhập lại)."

# Hermes đọc .env trước biến môi trường của container. API_SERVER_HOST=127.0.0.1 ở đó làm API chỉ
# nghe loopback của container, web không gọi được. Xoá dòng này: mặc định vẫn là 127.0.0.1 khi
# chạy trên máy, còn trong container compose đặt 0.0.0.0 (cổng vẫn chỉ publish ra 127.0.0.1).
if grep -qs '^API_SERVER_HOST=' "$HERMES_ENV"; then
  die "Xoá dòng API_SERVER_HOST trong $HERMES_ENV rồi chạy lại:
    sed -i '/^API_SERVER_HOST=/d' \"$HERMES_ENV\""
fi
[[ -f "$CONF_DIR/api_key" ]] || die "Thiếu $CONF_DIR/api_key (xem infra/README.md)."

# ngrok chỉ chạy được khi có authtoken + static domain (xem infra/README.md).
NGROK_DOMAIN="$( [[ -f "$CONF_DIR/tunnel.env" ]] && . "$CONF_DIR/tunnel.env"; echo "${NGROK_DOMAIN:-}")"
PROFILES=()
if [[ -n "$NGROK_DOMAIN" ]] && grep -qs '^ *authtoken:' "$HOME/.config/ngrok/ngrok.yml"; then
  PROFILES+=(--profile tunnel)
else
  warn "ngrok chưa cấu hình (authtoken/NGROK_DOMAIN) — bỏ qua tunnel, xem infra/README.md mục 2."
fi
dc() { "$ROOT/dc" "${PROFILES[@]}" "$@"; }

LOGS_PID=""; HOLD_PID=""; SUPERVISE_PID=""
cleanup() {
  trap - EXIT INT TERM HUP
  echo
  # Tiến trình nền của script không tương tác bỏ qua SIGINT, phải kill tay.
  [[ -n "$LOGS_PID$HOLD_PID$SUPERVISE_PID" ]] && kill $LOGS_PID $HOLD_PID $SUPERVISE_PID 2>/dev/null
  say "Đang dừng toàn bộ container…"
  systemctl --user stop "$DEPLOY_TIMER" pa-deploy.service 2>/dev/null
  # --remove-orphans: container `run` lẻ.
  "$ROOT/dc" --profile tunnel down --remove-orphans
  ok "Đã dừng toàn bộ dịch vụ."
}

trap cleanup EXIT
trap 'exit 130' INT TERM HUP

# Image: build khi thiếu hoặc khi yêu cầu. pa-web bình thường do auto-deploy build từ origin/main;
# lần đầu chưa có thì build từ thư mục này.
if (( BUILD )); then
  say "Build lại mọi image…"
  dc build llm llm-proxy web || die "Build image lỗi"
else
  MISSING=()
  docker image inspect "pa-llm:$(sed -n 's/^LLAMA_CPP_VERSION=//p' "$ROOT/versions.env")" >/dev/null 2>&1 || MISSING+=(llm)
  docker image inspect pa-web:latest >/dev/null 2>&1 || MISSING+=(web)
  dc config --images 2>/dev/null | grep '^pa-python:' | xargs -r docker image inspect >/dev/null 2>&1 || MISSING+=(llm-proxy)
  if (( ${#MISSING[@]} )); then
    say "Chưa có image: ${MISSING[*]} — build (lần đầu mất vài phút)…"
    dc build "${MISSING[@]}" || die "Build image lỗi"
  fi
fi

say "Bật container: llm, agent, llm-proxy, web, watch${PROFILES:+, tunnel}…"
dc up -d --remove-orphans || die "Không bật được container (xem ./dc logs)"
systemctl --user start "$DEPLOY_TIMER" 2>/dev/null \
  || warn "Không bật được $DEPLOY_TIMER — bản web sẽ không tự cập nhật (chạy infra/install.sh)."

# Tự sửa trong lúc chạy, để tin nhắn không rơi vào im lặng:
#  - container dịch vụ bị dừng (stop/kill tay, `down` dở dang) → bật lại; Docker chỉ tự
#    restart khi container tự chết, không khi bị dừng chủ động;
#  - cổng :8080 không kết nối được 2 lần liền trong khi llm-proxy vẫn "running" → proxy mất
#    network namespace (agent bị tạo lại) → tạo lại proxy.
SERVICES=(llm agent llm-proxy web watch)
(( ${#PROFILES[@]} )) && SERVICES+=(tunnel)
supervise() {
  local misses=0 svc state
  while sleep 20; do
    for svc in "${SERVICES[@]}"; do
      state="$(docker inspect -f '{{.State.Status}}' "personal-assistant-$svc-1" 2>/dev/null || echo missing)"
      if [[ "$state" != running && "$state" != restarting ]]; then
        warn "[tự sửa] $svc đang $state — bật lại"
        dc up -d "$svc" >/dev/null 2>&1 || warn "[tự sửa] không bật được $svc (./dc logs $svc)"
      fi
    done
    if [[ "$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8080/health)" == 000 ]]; then
      if (( ++misses >= 2 )); then
        warn "[tự sửa] llm-proxy (:8080) không kết nối được — tạo lại"
        dc up -d --force-recreate llm-proxy >/dev/null 2>&1 || warn "[tự sửa] tạo lại llm-proxy lỗi"
        misses=0
      fi
    else
      misses=0
    fi
  done
}

if (( SHOW_LOGS )); then
  dc logs -f --tail 0 9>&- &
  LOGS_PID=$!
fi

# Model ~15GB nạp vào VRAM có thể mất cả phút ở lần chạy đầu.
wait_http "llama-server qua proxy (:8080)" http://127.0.0.1:8080/health 180 \
  || warn "Xem log: ./dc logs llm llm-proxy"
wait_http "Hermes API (:8642)" http://127.0.0.1:8642/health 90 \
  || warn "Xem log: ./dc logs agent"
wait_http "PWA + /api qua Caddy (:8700)" http://127.0.0.1:8700/api/health 30 \
  || warn "Xem log: ./dc logs web"
if (( ${#PROFILES[@]} )); then
  # Header này bỏ qua trang cảnh báo của ngrok free.
  WAIT_HTTP_HEADER="ngrok-skip-browser-warning: 1" \
    wait_http "ngrok (https://$NGROK_DOMAIN)" "https://$NGROK_DOMAIN/api/health" 30 \
    || warn "Xem log: ./dc logs tunnel"
fi

supervise 9>&- &
SUPERVISE_PID=$!

echo
say "iPhone/PWA: ${NGROK_DOMAIN:+https://$NGROK_DOMAIN · }local http://127.0.0.1:8700"
say "Đang chạy — Ctrl+C để tắt tất cả."
# Giữ terminal tới khi có tín hiệu; wait bị ngắt ngay khi Ctrl+C.
if [[ -n "$LOGS_PID" ]]; then
  wait "$LOGS_PID"
else
  sleep infinity 9>&- & HOLD_PID=$!
  wait "$HOLD_PID"
fi
