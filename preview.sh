#!/usr/bin/env bash
# Build bản thử (preview) từ thư mục đang code — kể cả thay đổi chưa commit —
# và phục vụ ở /preview/ cạnh bản chính, để test trên PC và iPhone trước khi merge.
#
#   ./preview.sh           build một lần
#   ./preview.sh --watch   build lại mỗi khi app/lib, app/web, app/assets hoặc
#                          pubspec.yaml thay đổi (Ctrl+C để dừng)
#
# Mở:  http://127.0.0.1:8700/preview/   ·   https://<NGROK_DOMAIN>/preview/
# Trên iPhone mở link /preview/ trong Safari → Thêm vào MH chính: được icon
# "Assistant Preview" riêng, không đụng tới app chính. Cần pa-web đang chạy
# (./start.sh) với Caddyfile có route /preview/.
#
# Bản preview gọi Hermes profile "dev" (~/.hermes/profiles/dev): lịch sử, bộ nhớ,
# SOUL riêng, không đụng dữ liệu thật. Key: cat ~/.config/personal-assistant/api_key.dev
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$ROOT/infra/lib.sh"
APP="$ROOT/app"
OUT="$HOME/.local/share/personal-assistant/preview"
CONF_DIR="$HOME/.config/personal-assistant"

WATCH=0
for arg in "$@"; do
  case "$arg" in
    --watch)   WATCH=1 ;;
    -h|--help) usage "$0"; exit 0 ;;
    *)         die "Tham số lạ: $arg (xem ./preview.sh --help)" 2 ;;
  esac
done

FLUTTER="$(command -v flutter || echo "$HOME/flutter/bin/flutter")"
[[ -x "$FLUTTER" ]] || die "Không tìm thấy Flutter (PATH hoặc ~/flutter)"

mkdir -p "$OUT"
exec 9>"$OUT/.lock"
flock -n 9 || die "Đang có ./preview.sh khác chạy"

NGROK_DOMAIN="$( [[ -f "$CONF_DIR/tunnel.env" ]] && . "$CONF_DIR/tunnel.env"; echo "${NGROK_DOMAIN:-}")"

# Đổi tên app trong bản build để icon trên màn hình chính phân biệt được.
rename_app() {
  local web="$1"
  python3 - "$web/manifest.json" <<'PY'
import json, sys
p = sys.argv[1]
m = json.load(open(p, encoding="utf-8"))
m["name"] = "Assistant Preview"
m["short_name"] = "Preview"
json.dump(m, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=4)
PY
  sed -i \
    -e 's|<meta name="apple-mobile-web-app-title" content="[^"]*">|<meta name="apple-mobile-web-app-title" content="Preview">|' \
    -e 's|<title>[^<]*</title>|<title>Assistant Preview</title>|' \
    "$web/index.html"
  gray_icons "$web"
}

# Nền trắng của icon → xám nhạt, để icon preview trên màn hình chính khác bản chính.
# Coi mỗi pixel là màu phủ lên nền trắng rồi phủ lại lên nền xám, nên viền
# khử răng cưa của logo vẫn mịn. Cần Pillow; thiếu thì giữ icon gốc.
PREVIEW_ICON_BG="${PREVIEW_ICON_BG:-228}"   # 0–255, 255 = trắng như bản chính
gray_icons() {
  local web="$1"
  python3 - "$PREVIEW_ICON_BG" "$web/favicon.png" "$web"/icons/*.png <<'PY' \
    || warn "Không đổi được màu icon (thiếu Pillow? pip install pillow) — giữ icon gốc"
import sys
from PIL import Image, ImageChops
k = 255 - int(sys.argv[1])
for path in sys.argv[2:]:
    im = Image.open(path)
    mode = im.mode
    im = im.convert("RGBA")
    r, g, b, a = im.split()
    # out = c - k * min(r,g,b)/255: trắng → xám, màu đậm gần như giữ nguyên.
    delta = ImageChops.darker(ImageChops.darker(r, g), b).point(lambda v: round(v * k / 255))
    r, g, b = (ImageChops.subtract(c, delta) for c in (r, g, b))
    out = Image.merge("RGBA", (r, g, b, a))
    out.convert(mode if mode in ("RGB", "RGBA") else "RGBA").save(path)
PY
}

# main.dart.js có URL cố định; pa-web chạy Caddyfile cũ không gắn no-cache cho nó, nên
# Safari trên iPhone giữ code cũ dù index.html đã mới. Gắn ?v=<hash nội dung> vào
# đường dẫn trong flutter_bootstrap.js (file này luôn no-cache) để mỗi bản build là
# một URL mới.
bust_cache() {
  local web="$1" v
  v="$(md5sum "$web/main.dart.js" | cut -c1-12)"
  sed -i "s|\"mainJsPath\":\"main.dart.js\"|\"mainJsPath\":\"main.dart.js?v=$v\"|" \
    "$web/flutter_bootstrap.js"
  grep -q "main.dart.js?v=$v" "$web/flutter_bootstrap.js" \
    || warn "Không gắn được ?v= vào main.dart.js — iPhone có thể còn giữ bản cũ"
}

build() {
  local rev; rev="$(git -C "$ROOT" describe --always --dirty)"
  say "Build preview $rev ($(git -C "$ROOT" branch --show-current || echo detached))…"
  local start=$SECONDS
  (cd "$APP" && "$FLUTTER" pub get --enforce-lockfile >/dev/null && rm -rf "$OUT/web.next" && \
     "$FLUTTER" build web --release --base-href /preview/ --no-wasm-dry-run \
       --dart-define=ENV=preview --dart-define=API_BASE=/preview/api/ \
       --output "$OUT/web.next" >/dev/null) \
    || { warn "Build lỗi — bản preview cũ vẫn giữ nguyên"; return 1; }
  rename_app "$OUT/web.next"
  bust_cache "$OUT/web.next"
  # Đổi bản phục vụ bằng hai lần rename (gần như không downtime).
  rm -rf "$OUT/web.prev"
  [[ -d "$OUT/web" ]] && mv "$OUT/web" "$OUT/web.prev"
  mv "$OUT/web.next" "$OUT/web"
  rm -rf "$OUT/web.prev"
  echo "$rev" > "$OUT/.rev"
  ok "Preview $rev sẵn sàng sau $((SECONDS - start))s"
  say "PC: http://127.0.0.1:8700/preview/${NGROK_DOMAIN:+ · iPhone: https://$NGROK_DOMAIN/preview/}"
  curl -sf -o /dev/null --max-time 2 http://127.0.0.1:8700/preview/ \
    || warn "pa-web chưa phục vụ /preview/ — chạy ./start.sh (và cập nhật Caddyfile của pa-web, xem infra/README.md)"
}

if (( ! WATCH )); then
  build
  exit
fi

# --watch: so mốc thời gian, đợi 1s yên lặng rồi mới build (gom các lần lưu liên tiếp).
STAMP="$OUT/.watch-stamp"
WATCHED=("$APP/lib" "$APP/web" "$APP/assets" "$APP/pubspec.yaml")
touch "$STAMP"
build || true
say "Đang theo dõi thay đổi — Ctrl+C để dừng."
while sleep 1; do
  [[ -n "$(find "${WATCHED[@]}" -newer "$STAMP" -print -quit 2>/dev/null)" ]] || continue
  sleep 1
  touch "$STAMP"
  build || true
done
