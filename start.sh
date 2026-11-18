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
#   qdrant + embed: bộ nhớ dài hạn mem0 (infra/mem0.sh cài plugin vào ~/.hermes; PA_MEM0=0 bỏ qua).
#   searxng: chỉ bật khi không có khoá Brave (hoặc PA_SEARCH=merge / PA_SEARXNG_FALLBACK=1).
#   mcp: các MCP server cho Hermes trong một tiến trình (tra cứu web, Google Tasks, Gmail + Calendar);
#   đăng nhập Google một lần cho cả ba: python3 infra/google-auth.py.
#   PA_GTASKS_MOCK=1 ./start.sh = Google Tasks giả trong RAM để thử.
# Bản web chính nằm trong image pa-web, do pa-deploy.timer build lại khi origin/main có commit mới.
# Khi thoát (Ctrl+C, đóng terminal): `docker compose down` toàn bộ, giải phóng cổng và
# VRAM/RAM của model. Dữ liệu (~/.hermes) nằm ngoài container nên không mất.
set -uo pipefail   # không -e: dịch vụ chậm phản hồi chỉ cảnh báo, không dừng script

# Chạy nền từ một script khác (`./start.sh &`, nohup…) thì bash nhận SIGINT ở trạng thái "bỏ qua",
# và trap không gỡ được → kill -INT / Ctrl+C không tắt được stack. Khởi động lại script với
# SIGINT mặc định (một lần, chỉ khi đúng trường hợp này).
if [[ -z "${PA_SIGRESET:-}" ]] \
   && (( 0x$(awk '/^SigIgn/{print $2}' /proc/$$/status 2>/dev/null || echo 0) & 0x2 )); then
  PA_SIGRESET=1 exec env --default-signal=INT "$BASH" "$0" "$@"
fi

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
PROFILES=(); EXTRA=(); TUNNEL=0
if [[ -n "$NGROK_DOMAIN" ]] && grep -qs '^ *authtoken:' "$HOME/.config/ngrok/ngrok.yml"; then
  PROFILES+=(--profile tunnel); EXTRA+=(tunnel); TUNNEL=1
else
  warn "ngrok chưa cấu hình (authtoken/NGROK_DOMAIN) — bỏ qua tunnel, xem infra/README.md mục 2."
fi
# SearXNG chỉ là dự phòng khi Brave lỗi (~100 MiB RAM): bật khi không có khoá Brave, khi trộn hai
# nguồn (PA_SEARCH=merge) hoặc khi yêu cầu (PA_SEARXNG_FALLBACK=1). Không bật thì Brave hết hạn mức
# là tra cứu web báo lỗi cho tới khi Brave nhận lại.
BRAVE_KEY="$( [[ -f "$CONF_DIR/research.env" ]] && . "$CONF_DIR/research.env"; echo "${BRAVE_API_KEY:-}")"
if [[ -z "$BRAVE_KEY" || "${PA_SEARCH:-}" == merge || "${PA_SEARXNG_FALLBACK:-}" == 1 ]]; then
  PROFILES+=(--profile searxng); EXTRA+=(searxng)
fi
dc() { "$ROOT/dc" "${PROFILES[@]}" "$@"; }

LOGS_PID=""; HOLD_PID=""; SUPERVISE_PID=""; GUARD_PID=""; HUNGUP=0
cleanup() {
  # Dọn dẹp phải chạy hết: `down` dở dang để sót llama giữ ~13 GiB bộ nhớ GPU, lần chạy sau thêm
  # một llama nữa là desktop hết bộ nhớ GPU và GNOME log out (infra/CLAUDE.md). Nên trong lúc dọn:
  #  - bỏ qua Ctrl+C lần hai / HUP / SIGPIPE (trước đây `trap -` để Ctrl+C lần hai giết luôn `down`);
  #  - terminal đã đóng (log out, tắt cửa sổ) → ghi ra file thay vì tty đã chết;
  #  - `down` chạy trong session riêng (setsid): tín hiệu của tty không tới được nó.
  trap '' INT TERM HUP PIPE
  trap - EXIT
  if (( HUNGUP )); then exec >>"$CONF_DIR/start.log" 2>&1; echo "--- $(date '+%F %T') terminal đóng"; fi
  echo
  # Tiến trình nền của script không tương tác bỏ qua SIGINT, phải kill tay. Vòng tự sửa có thể
  # đang chạy dở `docker compose up`: giết cả con của nó và chờ, nếu không `up` đó bật lại
  # container sau khi `down` xong.
  if [[ -n "$SUPERVISE_PID" ]]; then
    pkill -TERM -P "$SUPERVISE_PID" 2>/dev/null; kill "$SUPERVISE_PID" 2>/dev/null
    wait "$SUPERVISE_PID" 2>/dev/null
  fi
  [[ -n "$LOGS_PID$HOLD_PID$GUARD_PID" ]] && kill $LOGS_PID $HOLD_PID $GUARD_PID 2>/dev/null
  say "Đang dừng toàn bộ container…"
  systemctl --user stop "$DEPLOY_TIMER" pa-deploy.service 2>/dev/null
  # --remove-orphans: container `run` lẻ.
  setsid -w "$ROOT/dc" --profile tunnel --profile searxng down --remove-orphans 9>&- \
    || warn "down lỗi — xem ./dc ps; dừng tay: ./dc --profile tunnel --profile searxng down"
  ok "Đã dừng toàn bộ dịch vụ."
}

trap cleanup EXIT
trap 'exit 130' INT TERM
trap 'HUNGUP=1; exit 129' HUP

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
  # Code Python (infra/*.py, mcp_servers) được chép vào image lúc build: image cũ = proxy/watch/mcp chạy
  # code cũ (nút bộ nhớ báo "PUT không hỗ trợ" dù đã merge). Build lại luôn; layer không đổi thì vài giây.
  dc build llm-proxy mcp >/dev/null || warn "Build lại image Python lỗi — dùng image hiện có"
fi

# Bộ nhớ dài hạn: cài/kiểm tra plugin mem0 trước khi agent bật (agent nạp plugin lúc khởi động).
"$ROOT/infra/mem0.sh" 9>&- || warn "mem0 chưa sẵn sàng — agent chạy với bộ nhớ có sẵn (xem infra/README.md)"

# Google (Gmail, Calendar, Tasks): chỉ kiểm tra (vài giây). Chưa đăng nhập / token hết hạn (app Google ở
# chế độ Testing: 7 ngày) / thiếu quyền thì vẫn bật — tool trả lời cách đăng nhập; đăng nhập xong server
# tự nạp token mới, không cần khởi động lại.
[[ "${PA_GTASKS_MOCK:-}" == 1 ]] \
  && warn "Google Tasks: chế độ MOCK — dữ liệu giả trong RAM, không phải tài khoản Google của bạn"
GOOGLE_MSG="$(python3 "$ROOT/infra/google-auth.py" --check 2>&1)"
case $? in
  0) ;;
  2) warn "Google: $GOOGLE_MSG" ;;
  3) warn "Google chưa cài: $GOOGLE_MSG (infra/README.md mục 4e)" ;;
  *) warn "Google: $GOOGLE_MSG — vẫn bật" ;;
esac

say "Bật container: llm, agent, llm-proxy, web, watch, mcp, qdrant, embed$( (( ${#EXTRA[@]} )) && printf ', %s' "${EXTRA[@]}")…"
dc up -d --remove-orphans || die "Không bật được container (xem ./dc logs)"
systemctl --user start "$DEPLOY_TIMER" 2>/dev/null \
  || warn "Không bật được $DEPLOY_TIMER — bản web sẽ không tự cập nhật (chạy infra/install.sh)."

# Tự sửa trong lúc chạy, để tin nhắn không rơi vào im lặng:
#  - container dịch vụ bị dừng (stop/kill tay, `down` dở dang) → bật lại; Docker chỉ tự
#    restart khi container tự chết, không khi bị dừng chủ động;
#  - cổng :8080 không kết nối được 2 lần liền trong khi llm-proxy vẫn "running" → proxy mất
#    network namespace (agent bị tạo lại) → tạo lại proxy.
SERVICES=(llm agent llm-proxy web watch memkeep mcp qdrant embed "${EXTRA[@]}")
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

# Bảo vệ desktop: GPU (iGPU) dùng chung bộ nhớ với GNOME Shell, và GNOME tự abort → log out khi
# lệnh vẽ của nó không còn bộ nhớ (infra/CLAUDE.md). llama đã chừa sẵn FIT_TARGET lúc khởi động,
# nhưng thứ khác vẫn có thể ăn nốt phần đó (llama-bench -ngl 99, llama thứ hai, Chrome/game).
# Còn dưới PA_GPU_GUARD_MIB trống thì kill llama (trả ~13 GiB ngay); vòng tự sửa bật lại sau
# ≤20 s và --fit đo lại bộ nhớ trống, nên nó tự nhận ít GPU hơn. PA_GPU_GUARD_MIB=0 = tắt.
gpu_guard() {
  local dev="" f total used free min="${PA_GPU_GUARD_MIB:-768}"
  (( min > 0 )) || return 0
  for f in /sys/class/drm/card[0-9]*/device/mem_info_gtt_total; do
    [[ -r "$f" ]] && { dev="${f%/mem_info_gtt_total}"; break; }
  done
  [[ -n "$dev" ]] || return 0   # không phải amdgpu: không đo được, bỏ qua
  total=$(( ($(<"$dev/mem_info_gtt_total") + $(<"$dev/mem_info_vram_total")) / 1048576 ))
  while sleep 0.5; do
    used=$(( ($(<"$dev/mem_info_gtt_used") + $(<"$dev/mem_info_vram_used")) / 1048576 ))
    free=$(( total - used ))
    if (( free < min )) && docker kill personal-assistant-llm-1 >/dev/null 2>&1; then
      warn "[GPU guard] bộ nhớ GPU chỉ còn ${free} MiB trống — đã dừng llama để giữ desktop (bật lại sau ≤20 s với ít GPU hơn)"
      sleep 30
    fi
  done
}
gpu_guard 9>&- &
GUARD_PID=$!

if (( SHOW_LOGS )); then
  dc logs -f --tail 0 9>&- &
  LOGS_PID=$!
fi

# Model ~15GB nạp vào VRAM có thể mất cả phút ở lần chạy đầu.
wait_http "llama-server qua proxy (:8080)" http://127.0.0.1:8080/health 180 \
  || warn "Xem log: ./dc logs llm llm-proxy"
wait_http "Hermes API (:8642)" http://127.0.0.1:8642/health 90 \
  || warn "Xem log: ./dc logs agent"
# /health trả lời từ lúc gateway còn "starting" (đang nối Telegram…); trong lúc đó mọi tin nhắn bị
# từ chối với 500 trơn (runtime_draining, app không thể biết là gửi lại được). Chờ tới khi phục vụ.
wait_gateway() {
  local i key; key="$(cat "$CONF_DIR/api_key")"
  for ((i = 0; i < 120; i++)); do
    curl -sf --max-time 2 -H "Authorization: Bearer $key" http://127.0.0.1:8642/health/detailed \
      | grep -qE '"gateway_state": *"(running|degraded)"' && { ok "Hermes nhận tin nhắn"; return 0; }
    sleep 0.5
  done
  warn "Hermes chưa nhận tin nhắn sau 60s — xem ./dc logs agent"
}
wait_gateway
wait_http "PWA + /api qua Caddy (:8700)" http://127.0.0.1:8700/api/health 30 \
  || warn "Xem log: ./dc logs web"
if (( TUNNEL )); then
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
