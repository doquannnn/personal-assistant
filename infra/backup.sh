#!/usr/bin/env bash
# Backup toàn bộ dữ liệu Hermes (~/.hermes: hội thoại state.db, memories, SOUL,
# config, cron) thành một file zip, rồi kiểm tra file đó dùng được.
#
#   ./infra/backup.sh                chạy tay
#   pa-backup.timer                  tự chạy hằng ngày (cài bằng ./infra/install.sh)
#   KEEP=30 ./infra/backup.sh        giữ 30 bản gần nhất (mặc định 14)
#
# Nằm ở ~/.local/share/personal-assistant/backups/hermes-backup-<giờ>.zip.
# Khôi phục: hermes import <file.zip>   (xem infra/README.md, mục Backup)
# Hermes chụp các file .db bằng sqlite3.backup() nên chạy được khi gateway đang chạy.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$ROOT/infra/lib.sh"
[[ "${1:-}" == -h || "${1:-}" == --help ]] && { usage "$0"; exit 0; }

OUT="${PA_BACKUP_DIR:-$HOME/.local/share/personal-assistant/backups}"
KEEP="${KEEP:-14}"
HERMES="$(command -v hermes || echo "$HOME/.hermes/hermes-agent/.hermes/bin/hermes")"
[[ -x "$HERMES" ]] || die "Không tìm thấy hermes (PATH hoặc ~/.hermes/hermes-agent/.hermes/bin/hermes)"

mkdir -p "$OUT"
chmod 700 "$OUT"   # zip chứa .env (API key, token)
"$HERMES" backup -o "$OUT" -k "$KEEP" >/dev/null
ZIP="$(ls -t "$OUT"/hermes-backup-*.zip | head -1)"
chmod 600 "$ZIP"

# Backup chưa mở thử được thì coi như chưa có: zip đọc được, state.db nguyên vẹn.
python3 - "$ZIP" <<'PY'
import sqlite3, sys, tempfile, zipfile, os
z = zipfile.ZipFile(sys.argv[1])
bad = z.testzip()
if bad: sys.exit(f"zip hỏng ở {bad}")
names = z.namelist()
if "state.db" not in names: sys.exit("thiếu state.db trong backup")
with tempfile.TemporaryDirectory() as d:
    z.extract("state.db", d)
    c = sqlite3.connect(os.path.join(d, "state.db"))
    if c.execute("pragma integrity_check").fetchone()[0] != "ok": sys.exit("state.db hỏng")
    n = c.execute("select count(*) from sessions").fetchone()[0]
    m = c.execute("select count(*) from messages").fetchone()[0]
print(f"{n} session, {m} message, {len(names)} file")
PY
ok "Backup $(basename "$ZIP") ($(du -h "$ZIP" | cut -f1)), giữ $KEEP bản gần nhất trong $OUT"

# Bộ nhớ mem0 (qdrant) nằm ngoài ~/.hermes: chụp snapshot collection qua API của qdrant (chỉ nội
# bộ, nên gọi từ trong agent), chép sang $OUT, xoá bản trong qdrant. Khôi phục: infra/README.md.
# Stack tắt hoặc chưa dùng mem0 thì bỏ qua (sự thật vẫn tạo lại được từ hội thoại cũ).
MEM0_DIR="${PA_MEM0_DIR:-$HOME/.local/share/personal-assistant/mem0}"
SNAP="$("$ROOT/dc" exec -T agent /opt/hermes/.venv/bin/python - 2>/dev/null <<'PY' || true
import json, urllib.request
r = urllib.request.urlopen(urllib.request.Request(
    "http://qdrant:6333/collections/hermes/snapshots?wait=true", method="POST"), timeout=300)
print(json.load(r)["result"]["name"])
PY
)"
if [[ -n "$SNAP" && -f "$MEM0_DIR/qdrant/snapshots/hermes/$SNAP" ]]; then
  DST="$OUT/mem0-hermes-$(date +%Y%m%d-%H%M%S).snapshot"
  cp "$MEM0_DIR/qdrant/snapshots/hermes/$SNAP" "$DST" && chmod 600 "$DST"
  "$ROOT/dc" exec -T agent /opt/hermes/.venv/bin/python -c "import urllib.request as u; u.urlopen(u.Request('http://qdrant:6333/collections/hermes/snapshots/$SNAP', method='DELETE'), timeout=60)" >/dev/null 2>&1 || true
  ls -t "$OUT"/mem0-hermes-*.snapshot | tail -n +"$((KEEP + 1))" | xargs -r rm -f
  ok "mem0: $(basename "$DST") ($(du -h "$DST" | cut -f1))"
else
  warn "mem0: không chụp được snapshot qdrant (stack tắt hoặc chưa có collection hermes) — bỏ qua"
fi
