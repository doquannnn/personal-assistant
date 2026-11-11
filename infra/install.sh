#!/usr/bin/env bash
# Cài hạ tầng để máy Linux này serve Personal Assistant (PWA) ra Internet:
#   Caddy (127.0.0.1:8700) + ngrok static domain (*.ngrok-free.app).
#
#   ./infra/install.sh
#
# Không cần sudo: caddy và ngrok được tải dạng binary tĩnh (bản chính thức)
# vào ~/.local/bin. Chạy lại bao nhiêu lần cũng được (idempotent); muốn
# cập nhật binary thì chạy với UPGRADE=1.
# Script KHÔNG tự cấu hình authtoken ngrok — xem hướng dẫn cuối.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BIN_DIR="$HOME/.local/bin"
CONF_DIR="$HOME/.config/personal-assistant"
UNIT_DIR="$HOME/.config/systemd/user"
WEB_ENV="$CONF_DIR/web.env"
TUNNEL_ENV="$CONF_DIR/tunnel.env"
NGROK_YML="$HOME/.config/ngrok/ngrok.yml"
UPGRADE="${UPGRADE:-0}"

say()  { printf '\033[1;34m▲\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m!\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31m✗\033[0m %s\n' "$*" >&2; exit 1; }

# Bản được phục vụ là một git worktree riêng (detached), do pa-deploy.timer tự
# cập nhật theo origin/main — tách khỏi bản checkout bạn đang code.
DEPLOY_DIR="${PA_DEPLOY_DIR:-$HOME/.local/share/personal-assistant/deploy}"

case "$(uname -m)" in
  x86_64)  ARCH=amd64 ;;
  aarch64) ARCH=arm64 ;;
  *) die "Kiến trúc $(uname -m) chưa được hỗ trợ" ;;
esac

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$BIN_DIR"

# ── 1. Caddy (GitHub release chính thức, kiểm tra SHA-512) ──────────────
if [[ -x "$BIN_DIR/caddy" && "$UPGRADE" != 1 ]]; then
  say "caddy đã có: $("$BIN_DIR/caddy" version | head -1)"
else
  tag="$(curl -fsSLI -o /dev/null -w '%{url_effective}' \
           https://github.com/caddyserver/caddy/releases/latest)"
  tag="${tag##*/}"            # v2.x.y
  ver="${tag#v}"
  [[ "$ver" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "Không đọc được phiên bản Caddy mới nhất ($tag)"
  base="https://github.com/caddyserver/caddy/releases/download/$tag"
  tarball="caddy_${ver}_linux_${ARCH}.tar.gz"
  say "Tải caddy $ver ($ARCH)…"
  curl -fsSL -o "$TMP/$tarball" "$base/$tarball"
  curl -fsSL -o "$TMP/checksums.txt" "$base/caddy_${ver}_checksums.txt"
  (cd "$TMP" && grep " $tarball\$" checksums.txt | sha512sum -c --quiet -) \
    || die "Checksum caddy không khớp"
  tar -xzf "$TMP/$tarball" -C "$TMP" caddy
  install -m 0755 "$TMP/caddy" "$BIN_DIR/caddy"
  say "Đã cài $BIN_DIR/caddy ($("$BIN_DIR/caddy" version | head -1))"
fi

# ── 2. ngrok (bản stable chính thức của ngrok) ──────────────────────────
if [[ -x "$BIN_DIR/ngrok" && "$UPGRADE" != 1 ]]; then
  say "ngrok đã có: $("$BIN_DIR/ngrok" version)"
else
  say "Tải ngrok v3 stable ($ARCH)…"
  curl -fsSL -o "$TMP/ngrok.tgz" \
    "https://bin.equinox.io/c/bNyj1mQVY4c/ngrok-v3-stable-linux-${ARCH}.tgz"
  tar -xzf "$TMP/ngrok.tgz" -C "$TMP" ngrok
  install -m 0755 "$TMP/ngrok" "$BIN_DIR/ngrok"
  say "Đã cài $BIN_DIR/ngrok ($("$BIN_DIR/ngrok" version))"
fi

# ── 3. Thư mục deploy (git worktree detached) ─────────────────────────
if [[ ! -e "$DEPLOY_DIR/.git" ]]; then
  mkdir -p "$(dirname "$DEPLOY_DIR")"
  # Bắt đầu từ commit hiện tại; timer sẽ đi tới origin/main khi main chứa nó.
  git -C "$ROOT" worktree add --quiet --detach "$DEPLOY_DIR" HEAD
  say "Đã tạo thư mục deploy $DEPLOY_DIR ($(git -C "$DEPLOY_DIR" log -1 --format=%h))"
fi

# ── 4. File env ─────────────────────────────────────────────────────────
mkdir -p "$CONF_DIR"
chmod 700 "$CONF_DIR"

# web.env luôn được ghi lại để trỏ đúng repo hiện tại.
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

# ── 5. systemd user units ───────────────────────────────────────────────
mkdir -p "$UNIT_DIR"
changed=0
for unit in pa-web.service pa-tunnel.service pa-deploy.service pa-deploy.timer \
            pa-backup.service pa-backup.timer; do
  src="$ROOT/infra/systemd/$unit"
  dst="$UNIT_DIR/$unit"
  if ! cmp -s "$src" "$dst" 2>/dev/null; then
    install -m 0644 "$src" "$dst"
    say "Đã cài $dst"
    changed=1
  fi
done
if (( changed )); then systemctl --user daemon-reload; fi

# Cho user service chạy cả khi chưa đăng nhập / sau khi reboot.
# Bật linger cho chính mình thường không cần sudo (polkit cho phép).
if [[ "$(loginctl show-user "$USER" -p Linger --value 2>/dev/null)" != "yes" ]]; then
  if loginctl enable-linger "$USER" 2>/dev/null; then
    say "Đã bật linger cho $USER"
  else
    warn "Không bật được linger. Tự chạy lệnh sau để service chạy cả khi chưa đăng nhập:"
    echo "      sudo loginctl enable-linger $USER"
  fi
fi

# ── 6. Enable + start ───────────────────────────────────────────────────
systemctl --user enable pa-web.service >/dev/null 2>&1
systemctl --user restart pa-web.service
say "pa-web: $(systemctl --user is-active pa-web.service) (http://127.0.0.1:8700)"

systemctl --user enable --now pa-deploy.timer >/dev/null 2>&1
if [[ ! -d "$DEPLOY_DIR/app/build/web" ]]; then
  say "Build bản đầu tiên (pa-deploy, có thể mất 1–2 phút)…"
  systemctl --user start pa-deploy.service || warn "Build lỗi — xem: journalctl --user -u pa-deploy"
fi
say "pa-deploy.timer: $(systemctl --user is-active pa-deploy.timer) (tự deploy khi origin/main có commit mới)"

# Backup chạy cả khi assistant đang tắt (start.sh không đụng tới timer này).
systemctl --user enable --now pa-backup.timer >/dev/null 2>&1
say "pa-backup.timer: $(systemctl --user is-active pa-backup.timer) (backup ~/.hermes mỗi ngày, xem infra/backup.sh)"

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
