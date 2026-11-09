# Helper dùng chung cho các script shell của repo.
#   source "$ROOT/infra/lib.sh"
say()  { printf '\033[1;34m▲\033[0m %s\n' "$*"; }
ok()   { printf '\033[1;32m✓\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m!\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31m✗\033[0m %s\n' "$1" >&2; exit "${2:-1}"; }

# In khối chú thích đầu file (từ dòng 2 tới dòng code đầu tiên) làm --help.
usage() { sed -n '2,/^[^#]/s/^# \{0,1\}//p' "$1"; }

# wait_http <tên> <url> <giây>: đợi url trả 2xx; hết giờ thì cảnh báo, trả 1.
# WAIT_HTTP_HEADER="K: V" để gửi kèm một header.
wait_http() {
  local name="$1" url="$2" secs="$3" i
  local hdr=(); [[ -n "${WAIT_HTTP_HEADER:-}" ]] && hdr=(-H "$WAIT_HTTP_HEADER")
  for ((i = 0; i < secs * 2; i++)); do
    curl -sf -o /dev/null --max-time 2 "${hdr[@]}" "$url" && { ok "$name sẵn sàng"; return 0; }
    sleep 0.5
  done
  warn "$name chưa phản hồi sau ${secs}s ($url)"
  return 1
}
