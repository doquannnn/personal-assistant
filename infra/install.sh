#!/usr/bin/env bash
# Chuẩn bị máy Linux này chạy Personal Assistant (mọi dịch vụ nằm trong container, xem ../start.sh):
#   - thư mục deploy (git worktree detached) mà pa-deploy.timer cập nhật theo origin/main,
#   - ~/.config/personal-assistant/{web.env,tunnel.env},
#   - systemd user unit pa-deploy (auto-deploy), pa-backup (backup ~/.hermes hằng ngày) và
#     pa-heal (mỗi phút: tạo lại llm-proxy/mcp khi agent bị tạo lại riêng) và pa-boot-down
#     (lúc khởi động: gỡ container Docker tự bật lại, chỉ start.sh mới bật ứng dụng).
#
#   ./infra/install.sh
#
# Không cần sudo, chạy lại bao nhiêu lần cũng được. Không tự cấu hình authtoken ngrok — xem cuối.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$ROOT/infra/lib.sh"
CONF_DIR="$HOME/.config/personal-assistant"
UNIT_DIR="$HOME/.config/systemd/user"
WEB_ENV="$CONF_DIR/web.env"
TUNNEL_ENV="$CONF_DIR/tunnel.env"
NGROK_YML="$HOME/.config/ngrok/ngrok.yml"

# Bản được phục vụ là một git worktree riêng (detached), do pa-deploy.timer tự
# cập nhật theo origin/main — tách khỏi bản checkout bạn đang code.
DEPLOY_DIR="${PA_DEPLOY_DIR:-$HOME/.local/share/personal-assistant/deploy}"

# ── 1. Thư mục deploy ───────────────────────────────────────────────────
if [[ ! -e "$DEPLOY_DIR/.git" ]]; then
  mkdir -p "$(dirname "$DEPLOY_DIR")"
  # Bắt đầu từ commit hiện tại; timer sẽ đi tới origin/main khi main chứa nó.
  git -C "$ROOT" worktree add --quiet --detach "$DEPLOY_DIR" HEAD
  say "Đã tạo thư mục deploy $DEPLOY_DIR ($(git -C "$DEPLOY_DIR" log -1 --format=%h))"
fi

# ── 2. File env ─────────────────────────────────────────────────────────
mkdir -p "$CONF_DIR"
chmod 700 "$CONF_DIR"

# web.env luôn được ghi lại để trỏ đúng thư mục deploy.
printf 'PA_REPO=%s\nPA_DEPLOY_DIR=%s\n' "$DEPLOY_DIR" "$DEPLOY_DIR" > "$WEB_ENV.tmp"
if ! cmp -s "$WEB_ENV.tmp" "$WEB_ENV" 2>/dev/null; then
  mv "$WEB_ENV.tmp" "$WEB_ENV"
  say "Đã ghi $WEB_ENV (PA_REPO=$DEPLOY_DIR)"
else
  rm -f "$WEB_ENV.tmp"
fi

# tunnel.env chỉ tạo lần đầu; không bao giờ ghi đè giá trị người dùng đã điền.
if [[ ! -f "$TUNNEL_ENV" ]]; then
  cat > "$TUNNEL_ENV" <<'EOF'
# Static domain miễn phí lấy ở https://dashboard.ngrok.com/domains
NGROK_DOMAIN=
EOF
  chmod 600 "$TUNNEL_ENV"
  say "Đã tạo $TUNNEL_ENV (cần điền NGROK_DOMAIN)"
fi

# ── 3. systemd user units ───────────────────────────────────────────────
mkdir -p "$UNIT_DIR"
changed=0
for unit in pa-deploy.service pa-deploy.timer pa-backup.service pa-backup.timer pa-heal.service pa-heal.timer pa-boot-down.service; do
  src="$ROOT/infra/systemd/$unit"
  dst="$UNIT_DIR/$unit"
  if ! cmp -s "$src" "$dst" 2>/dev/null; then
    install -m 0644 "$src" "$dst"
    say "Đã cài $dst"
    changed=1
  fi
done
if (( changed )); then systemctl --user daemon-reload; fi

# Timer chạy cả khi chưa đăng nhập / sau khi reboot.
if [[ "$(loginctl show-user "$USER" -p Linger --value 2>/dev/null)" != "yes" ]]; then
  if loginctl enable-linger "$USER" 2>/dev/null; then
    say "Đã bật linger cho $USER"
  else
    warn "Không bật được linger. Tự chạy: sudo loginctl enable-linger $USER"
  fi
fi

# pa-deploy.timer do ./start.sh bật/tắt cùng stack. Backup chạy cả khi assistant đang tắt.
systemctl --user enable --now pa-backup.timer >/dev/null 2>&1
say "pa-backup.timer: $(systemctl --user is-active pa-backup.timer) (backup ~/.hermes mỗi ngày, xem infra/backup.sh)"
# Tự sửa luôn bật, kể cả khi không có terminal start.sh: không làm gì khi agent đang tắt.
systemctl --user enable --now pa-heal.timer >/dev/null 2>&1
say "pa-heal.timer: $(systemctl --user is-active pa-heal.timer) (tạo lại llm-proxy/mcp khi chúng bám agent cũ, xem infra/pa-heal.py)"
# Docker tự khôi phục container `unless-stopped` khi máy bật lại; gỡ chúng để chỉ start.sh bật stack.
systemctl --user enable pa-boot-down.service >/dev/null 2>&1
say "pa-boot-down.service: $(systemctl --user is-enabled pa-boot-down.service) (lúc khởi động gỡ container tự bật lại, xem infra/boot-down.sh)"

# ── 4. ngrok (service tunnel trong compose) ─────────────────────────────
# shellcheck disable=SC1090
NGROK_DOMAIN="$(. "$TUNNEL_ENV"; echo "${NGROK_DOMAIN:-}")"
if [[ -n "$NGROK_DOMAIN" ]] && grep -qs '^ *authtoken:' "$NGROK_YML"; then
  ok "ngrok đã cấu hình: https://$NGROK_DOMAIN (./start.sh bật tunnel)"
else
  warn "ngrok chưa cấu hình — ./start.sh sẽ chạy không có tunnel. Cần:"
  cat <<EOF
    1. Authtoken (https://dashboard.ngrok.com/get-started/your-authtoken) trong $NGROK_YML:
         version: "3"
         agent:
           authtoken: <AUTHTOKEN>
    2. Static domain (https://dashboard.ngrok.com/domains) trong $TUNNEL_ENV:
         NGROK_DOMAIN=<tên>.ngrok-free.app
EOF
fi
