#!/usr/bin/env bash
# Cài hạ tầng để máy Linux này serve Personal Assistant (PWA) ra Internet:
#   Caddy (127.0.0.1:8700) + ngrok static domain (*.ngrok-free.app).
#
#   ./infra/install.sh
#
# Chạy lại bao nhiêu lần cũng được (idempotent). Cần sudo cho apt và
# loginctl. Script KHÔNG tự cấu hình authtoken ngrok — xem hướng dẫn cuối.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONF_DIR="$HOME/.config/personal-assistant"
UNIT_DIR="$HOME/.config/systemd/user"
WEB_ENV="$CONF_DIR/web.env"
TUNNEL_ENV="$CONF_DIR/tunnel.env"
NGROK_YML="$HOME/.config/ngrok/ngrok.yml"

say()  { printf '\033[1;34m▲\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m!\033[0m %s\n' "$*"; }

if [[ "$ROOT" == */.claude/worktrees/* ]]; then
  warn "Đang chạy từ một git worktree ($ROOT)."
  warn "Service sẽ trỏ vào worktree này; nên chạy từ bản checkout chính của repo."
fi

# ── 1. Caddy ────────────────────────────────────────────────────────────
if command -v caddy >/dev/null; then
  say "caddy đã có: $(caddy version | head -1)"
else
  say "Cài caddy (apt)…"
  sudo apt-get update
  sudo apt-get install -y caddy
fi

# Gói apt bật sẵn caddy.service hệ thống (cổng :80, /etc/caddy/Caddyfile).
# Ta không dùng nó — tắt đi cho gọn (chỉ khi nó đang bật).
if systemctl is-enabled --quiet caddy.service 2>/dev/null \
   || systemctl is-active --quiet caddy.service 2>/dev/null; then
  say "Tắt caddy.service hệ thống (không dùng; Caddy của dự án chạy dạng user service)…"
  sudo systemctl disable --now caddy.service
fi

# ── 2. ngrok (apt repo chính thức) ──────────────────────────────────────
if command -v ngrok >/dev/null; then
  say "ngrok đã có: $(ngrok version)"
else
  say "Thêm apt repo ngrok và cài ngrok…"
  sudo install -d -m 0755 /etc/apt/keyrings
  curl -fsSL https://ngrok-agent.s3.amazonaws.com/ngrok.asc \
    | sudo tee /etc/apt/keyrings/ngrok.asc >/dev/null
  echo "deb [signed-by=/etc/apt/keyrings/ngrok.asc] https://ngrok-agent.s3.amazonaws.com bookworm main" \
    | sudo tee /etc/apt/sources.list.d/ngrok.list >/dev/null
  sudo apt-get update
  sudo apt-get install -y ngrok
fi

# ── 3. File env ─────────────────────────────────────────────────────────
mkdir -p "$CONF_DIR"
chmod 700 "$CONF_DIR"

# web.env luôn được ghi lại để trỏ đúng repo hiện tại.
printf 'PA_REPO=%s\n' "$ROOT" > "$WEB_ENV.tmp"
if ! cmp -s "$WEB_ENV.tmp" "$WEB_ENV" 2>/dev/null; then
  mv "$WEB_ENV.tmp" "$WEB_ENV"
  say "Đã ghi $WEB_ENV (PA_REPO=$ROOT)"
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

# ── 4. systemd user units ───────────────────────────────────────────────
mkdir -p "$UNIT_DIR"
changed=0
for unit in pa-web.service pa-tunnel.service; do
  src="$ROOT/infra/systemd/$unit"
  dst="$UNIT_DIR/$unit"
  if ! cmp -s "$src" "$dst" 2>/dev/null; then
    install -m 0644 "$src" "$dst"
    say "Đã cài $dst"
    changed=1
  fi
done
(( changed )) && systemctl --user daemon-reload

# Cho user service chạy cả khi chưa đăng nhập / sau khi reboot.
if [[ "$(loginctl show-user "$USER" -p Linger --value 2>/dev/null)" != "yes" ]]; then
  say "Bật linger cho $USER…"
  sudo loginctl enable-linger "$USER"
fi

# ── 5. Enable + start ───────────────────────────────────────────────────
systemctl --user enable pa-web.service >/dev/null 2>&1
systemctl --user restart pa-web.service
say "pa-web: $(systemctl --user is-active pa-web.service) (http://127.0.0.1:8700)"

if [[ ! -d "$ROOT/app/build/web" ]]; then
  warn "Chưa có app/build/web — chạy ./infra/deploy.sh để build Flutter web."
fi

# shellcheck disable=SC1090
NGROK_DOMAIN="$(. "$TUNNEL_ENV"; echo "${NGROK_DOMAIN:-}")"
has_token=0
if [[ -f "$NGROK_YML" ]] && grep -q '^ *authtoken:' "$NGROK_YML"; then has_token=1; fi

if [[ -n "$NGROK_DOMAIN" ]] && (( has_token )); then
  systemctl --user enable pa-tunnel.service >/dev/null 2>&1
  systemctl --user restart pa-tunnel.service
  say "pa-tunnel: $(systemctl --user is-active pa-tunnel.service) (https://$NGROK_DOMAIN)"
else
  # Chưa cấu hình thì không enable, tránh ngrok restart liên tục khi boot.
  systemctl --user disable --now pa-tunnel.service >/dev/null 2>&1 || true
  echo
  warn "ngrok chưa được cấu hình xong — pa-tunnel chưa chạy. Làm các bước sau:"
  if (( ! has_token )); then
    cat <<EOF
    1. Lấy authtoken ở https://dashboard.ngrok.com/get-started/your-authtoken
       rồi tự chạy:
         ngrok config add-authtoken <AUTHTOKEN>
EOF
  fi
  if [[ -z "$NGROK_DOMAIN" ]]; then
    cat <<EOF
    2. Lấy static domain miễn phí ở https://dashboard.ngrok.com/domains
       rồi điền vào $TUNNEL_ENV:
         NGROK_DOMAIN=<tên>.ngrok-free.app
EOF
  fi
  cat <<EOF
    3. Chạy lại ./infra/install.sh (hoặc: systemctl --user restart pa-tunnel)
EOF
fi
