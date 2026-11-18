#!/usr/bin/env bash
# Cài hoặc gỡ lịch chạy của simlife:   install.sh        cài và bật timer
#                                      install.sh off    tắt timer, giữ dữ liệu
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
UNITS=(pa-simlife.service pa-simlife.timer pa-simlife-report.service pa-simlife-report.timer)
if [[ "${1:-}" == off ]]; then
  systemctl --user disable --now pa-simlife.timer pa-simlife-report.timer
  echo "Đã tắt lịch simlife."; exit 0
fi
D="$HOME/.config/systemd/user"; mkdir -p "$D"
for u in "${UNITS[@]}"; do cp "$REPO/infra/systemd/$u" "$D/$u"; done
printf 'PA_SIMLIFE_REPO=%s\n' "$REPO" > "$HOME/.config/personal-assistant/simlife.env"
systemctl --user daemon-reload
systemctl --user enable --now pa-simlife.timer pa-simlife-report.timer
systemctl --user list-timers 'pa-simlife*' --no-pager
