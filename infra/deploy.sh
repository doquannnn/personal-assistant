#!/usr/bin/env bash
# Deploy ngay (không chờ timer 2 phút): kéo origin/main về thư mục deploy,
# build Flutter web và đổi sang bản mới. Bình thường không cần chạy —
# pa-deploy.timer tự làm việc này sau mỗi lần merge vào main.
#
#   ./infra/deploy.sh            # deploy origin/main mới nhất
#   FORCE=1 ./infra/deploy.sh    # build lại kể cả khi không có commit mới
set -euo pipefail
if [[ "${FORCE:-0}" == 1 ]]; then
  # shellcheck disable=SC1091
  . "$HOME/.config/personal-assistant/web.env"
  FORCE=1 PA_DEPLOY_DIR="$PA_DEPLOY_DIR" bash "$PA_DEPLOY_DIR/infra/autodeploy.sh"
else
  systemctl --user start pa-deploy.service
fi
journalctl --user -u pa-deploy.service -n 5 --no-pager -o cat
