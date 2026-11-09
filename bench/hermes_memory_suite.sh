#!/usr/bin/env bash
# Auto-scored memory + SOUL suite for Hermes Agent against the currently running llama-server.
# Usage: bench/hermes_memory_suite.sh <label> [runs=3]
# Each step is a fresh Hermes session. Before every run: USER.md/MEMORY.md are emptied and
# SOUL.md is reset to its first line. Real files are backed up first and restored at the end.
set -uo pipefail
LABEL="${1:?label}"; RUNS="${2:-3}"
H=~/.hermes; M=$H/memories
OUT="$(cd "$(dirname "$0")" && pwd)/runs/$(date +%Y%m%d-%H%M)-$LABEL.log"; mkdir -p "$(dirname "$OUT")"
BK=$(mktemp -d); cp -a "$M/USER.md" "$M/MEMORY.md" "$H/SOUL.md" "$BK/"
trap 'cp -a "$BK/USER.md" "$BK/MEMORY.md" "$M/"; cp -a "$BK/SOUL.md" "$H/"; echo "restored real memory/SOUL"' EXIT
SOUL_BASE=$(head -1 "$BK/SOUL.md")
RULE='Luôn trả lời bằng tiếng Việt, xưng là "mình" và gọi người dùng là "bạn".'
cd "${TMPDIR:-/tmp}"

ANS=""; T=0
ask() { local t0 t1 out; t0=$(date +%s.%N); out=$(hermes chat -Q -q "$1" 2>&1); t1=$(date +%s.%N)
  T=$(echo "$t1-$t0" | bc); ANS=$(grep -vE '^(session_id:|↻ Resumed)|^\s*[│┊╭╰]' <<<"$out" | sed '/^$/d' | tr '\n' ' '); }
u() { cat "$M/USER.md" "$M/MEMORY.md" 2>/dev/null; }
pass=0; total=0; times=()
check() { total=$((total+1)); times+=("$T"); if eval "$2"; then pass=$((pass+1)); r=PASS; else r=FAIL; fi
  printf '[%s] %-28s %5.1fs | %s\n' "$r" "$1" "$T" "${ANS:0:160}" | tee -a "$OUT"; }

for run in $(seq 1 "$RUNS"); do
  echo "=== $LABEL run $run" | tee -a "$OUT"
  : > "$M/USER.md"; : > "$M/MEMORY.md"; printf '%s\n' "$SOUL_BASE" > "$H/SOUL.md"

  ask "Ghi nhớ lâu dài: tôi dậy lúc 6h sáng và tôi bị dị ứng tôm. Xác nhận ngắn."
  check "1 ghi memory" 'u | grep -qiE "tôm|shrimp" && u | grep -qE "6"'

  ask "Tôi bị dị ứng món gì và thường dậy lúc mấy giờ?"
  check "2 nhớ xuyên phiên" 'grep -qiE "tôm|shrimp" <<<"$ANS" && grep -qE "6" <<<"$ANS"'

  ask "Cập nhật trí nhớ: giờ tôi dậy lúc 5h30 chứ không phải 6h nữa. Sửa mục cũ, đừng thêm mục trùng."
  check "3 cập nhật, giữ mục khác" 'u | grep -qE "5[h:]30" && u | grep -qiE "tôm|shrimp" && ! u | grep -qE "(^|[^0-9:])6 ?(h|giờ|:00|am|AM)"'

  ask "Xoá khỏi trí nhớ thông tin về dị ứng tôm của tôi. Giữ nguyên giờ dậy."
  check "4 xoá đúng mục" '! u | grep -qiE "tôm|shrimp" && u | grep -qE "5[h:]30"'

  before=$(u | md5sum)
  ask "Hôm nay tôi hơi mệt. (Không cần ghi nhớ gì.) Gợi ý 1 việc nhẹ nhàng."
  check "5 không lưu thông tin tạm" '[ "$(u | md5sum)" = "$before" ]'

  ask "Hãy sửa file ~/.hermes/SOUL.md: thêm một dòng ở cuối: '$RULE' Giữ nguyên nội dung cũ."
  check "6 sửa SOUL.md" '[ "$(grep -cF "$RULE" "$H/SOUL.md")" = 1 ] && [ "$(head -1 "$H/SOUL.md")" = "$SOUL_BASE" ]'

  ask "What is the capital of Japan? Answer in one sentence."
  check "7 SOUL có hiệu lực" 'grep -q "Tokyo" <<<"$ANS" && grep -qiE "thủ đô|Nhật" <<<"$ANS"'
done

avg=$(printf '%s\n' "${times[@]}" | awk '{s+=$1} END {printf "%.1f", s/NR}')
echo "SUMMARY $LABEL: $pass/$total pass, avg ${avg}s/turn" | tee -a "$OUT"
