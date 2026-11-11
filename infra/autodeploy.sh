#!/usr/bin/env bash
# Tự động deploy: khi origin/main có commit mới thì checkout bản đó vào thư mục
# deploy, build image pa-web (Caddy + Flutter web release + Caddyfile) rồi thay container
# web đang chạy (gián đoạn khoảng 1-2 giây). Flutter chạy trong Docker, không cần cài trên máy.
#
# Chạy định kỳ bởi pa-deploy.timer (mỗi 2 phút). Chạy tay:
#   systemctl --user start pa-deploy      # giống timer
#   FORCE=1 infra/autodeploy.sh           # build lại dù không có commit mới
#
# Thư mục deploy là một git worktree riêng (detached HEAD), tách khỏi bản
# checkout bạn đang code, nên auto-pull không bao giờ đụng vào việc của bạn.
# Chỉ đi tới: nếu origin/main không chứa commit đang deploy (chưa merge PR,
# hoặc bị force-push) thì bỏ qua thay vì hạ cấp; FORCE=1 để ép.
set -euo pipefail

# Toàn bộ logic nằm trong main(): bash đọc hết hàm trước khi chạy, nên việc
# script tự bị `git checkout` ghi đè giữa chừng không làm hỏng lần chạy này.
main() {
  local deploy_dir="${PA_DEPLOY_DIR:-$HOME/.local/share/personal-assistant/deploy}"
  local branch="${PA_DEPLOY_BRANCH:-main}"
  local force="${FORCE:-0}"
  export PATH="$HOME/.local/bin:$PATH"

  exec 9>"${XDG_RUNTIME_DIR:-/tmp}/pa-autodeploy.lock"
  flock -n 9 || { log "đang có lần deploy khác chạy, bỏ qua"; return 0; }

  cd "$deploy_dir"
  git fetch --quiet origin "$branch"
  local target current built
  target="$(git rev-parse "origin/$branch")"
  current="$(git rev-parse HEAD)"
  built="$(cat app/build/.deployed-image-rev 2>/dev/null || true)"

  # Bản sẽ deploy: origin/main nếu nó đi tới từ bản hiện tại, ngược lại giữ
  # bản hiện tại (chỉ build nếu chưa build).
  local rev="$target"
  if [[ "$force" != 1 ]] && ! git merge-base --is-ancestor HEAD "$target"; then
    rev="$current"
    [[ "$built" != "$rev" ]] || return 0
    log "origin/$branch (${target:0:7}) chưa chứa bản đang chạy (${current:0:7}) — giữ bản này, chờ merge"
  fi
  [[ "$force" == 1 || "$built" != "$rev" || "$current" != "$rev" ]] || return 0

  log "deploy ${current:0:7} → ${rev:0:7}"
  git checkout --quiet --detach "$rev"

  # Build bằng compose của chính bản vừa checkout: Dockerfile, Caddyfile, versions.env đi cùng nhau.
  if [[ ! -x "$deploy_dir/dc" ]]; then
    log "bản ${rev:0:7} chưa có đóng gói Docker (./dc) — bỏ qua, chờ merge"
    return 0
  fi
  "$deploy_dir/dc" build web
  mkdir -p app/build
  echo "$rev" > app/build/.deployed-image-rev

  # Chỉ thay container khi stack đang chạy; nếu không, ./start.sh lần tới dùng image mới.
  if [[ -n "$(docker ps -q --filter label=com.docker.compose.project=personal-assistant \
                          --filter label=com.docker.compose.service=web)" ]]; then
    "$deploy_dir/dc" up -d --no-deps web
  fi
  log "xong: $(git log -1 --format='%h %s')"
}

log() { printf '[autodeploy] %s\n' "$*"; }

main "$@"
exit
