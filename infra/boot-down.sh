#!/usr/bin/env bash
# Chạy một lần lúc máy khởi động (pa-boot-down.service): gỡ container của stack mà Docker vừa tự
# bật lại, để chỉ ./start.sh mới bật được ứng dụng.
#
# Vì sao cần: service trong compose có `restart: unless-stopped`. Tắt máy khi start.sh còn chạy thì
# Docker thường dừng trước, `down` lúc dọn dẹp của start.sh không gọi được Docker → container không
# bị "dừng tay" → lần khởi động sau Docker khôi phục cả stack (kèm ~13 GiB GPU của llama).
#
# start.sh đang chạy (giữ start.lock) thì không làm gì. Giữ khoá trong lúc `down` để start.sh bật
# ngay sau khi khởi động chờ xong rồi mới `up`.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$ROOT/infra/lib.sh"
CONF_DIR="$HOME/.config/personal-assistant"

mkdir -p "$CONF_DIR"
exec 9>"$CONF_DIR/start.lock"
if ! flock -n 9; then
  ok "start.sh đang chạy — giữ nguyên stack."
  exit 0
fi

# Docker khôi phục container trước khi API trả lời, nên `docker info` được là việc khôi phục đã xong.
for _ in $(seq 1 90); do docker info >/dev/null 2>&1 && break; sleep 2; done
docker info >/dev/null 2>&1 || die "Docker không phản hồi sau 3 phút — bỏ qua."

running="$(docker ps -q --filter label=com.docker.compose.project=personal-assistant | wc -l)"
if (( running == 0 )); then
  ok "Không có container nào của stack đang chạy."
  exit 0
fi
say "Docker đã tự bật lại $running container — gỡ (chỉ ./start.sh mới bật ứng dụng)…"
"$ROOT/dc" --profile tunnel --profile searxng down --remove-orphans 9>&- \
  || die "down lỗi — xem ./dc ps"
ok "Đã gỡ stack."
