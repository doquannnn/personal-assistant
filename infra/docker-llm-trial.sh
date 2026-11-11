#!/usr/bin/env bash
# Thử llama-server trong container thay cho bản chạy trên máy, đo bằng bench/latency.py,
# rồi TRẢ LẠI bản trên máy khi thoát (kể cả Ctrl+C hay lỗi).
#
#   ./infra/docker-llm-trial.sh            # đo mức off,low × 3 lần
#   LEVELS=off,low,medium RUNS=3 ./infra/docker-llm-trial.sh
#
# Trong lúc chạy (~3-5 phút) app thật vẫn dùng được, chỉ gián đoạn lúc nạp model (~1 phút × 2):
# Hermes và llm-proxy trên máy giữ nguyên, chỉ :8090 đổi từ llama-server.service sang container.
# So kết quả với bench/runs/20261111-docker-baseline-host.jsonl (ngưỡng chấp nhận: chậm hơn ≤ 5 %).
# Cần: ./start.sh đang chạy, image đã build (./dc build llm).
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$ROOT/infra/lib.sh"
[[ "${1:-}" =~ ^(-h|--help)$ ]] && { usage "$0"; exit 0; }
DC=("$ROOT/dc" -p pa-llm-trial)
OUT="$ROOT/bench/runs/$(date +%Y%m%d-%H%M)-docker-llm-container.jsonl"

systemctl --user is-active --quiet llama-server.service \
  || die "llama-server.service không chạy — bật ./start.sh trước."

restore() {
  trap - EXIT INT TERM HUP
  echo
  say "Trả lại llama-server trên máy…"
  "${DC[@]}" down >/dev/null 2>&1
  systemctl --user start llama-server.service
  wait_http "llama-server trên máy (:8090)" http://127.0.0.1:8090/health 180
  systemctl --user restart pa-llm-warmup.service 2>/dev/null || true
}
trap restore EXIT
trap 'exit 130' INT TERM HUP

say "Dừng llama-server trên máy, bật container llm trên :8090…"
systemctl --user stop llama-server.service
"${DC[@]}" up -d --no-deps llm || die "Không bật được container llm"
wait_http "llama-server trong container (:8090)" http://127.0.0.1:8090/health 240 \
  || { "${DC[@]}" logs --tail 40 llm; die "Container llm không sẵn sàng"; }

say "GPU trong container:"
"${DC[@]}" logs llm 2>&1 | grep -i -E 'ggml_vulkan: .*(Radeon|llvmpipe)|offloaded .* layers' | head -4

say "Làm nóng prompt cache rồi đo…"
python3 "$ROOT/bench/latency.py" -l off -n 1 -p "ping" >/dev/null 2>&1
python3 "$ROOT/bench/latency.py" -l "${LEVELS:-off,low}" -n "${RUNS:-3}" --jsonl "$OUT" --tag docker-llama
say "Tốc độ sinh (log llama-server):"
"${DC[@]}" logs llm 2>&1 | grep -E '^ *eval time' | tail -3
ok "Đã ghi $OUT"
