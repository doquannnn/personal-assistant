#!/usr/bin/env bash
# Tự động deploy: khi origin/main có commit mới thì checkout bản đó vào thư mục
# deploy, build Flutter web rồi đổi sang bản đang phục vụ (gần như không downtime).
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
  export PATH="$HOME/.local/bin:$HOME/flutter/bin:$PATH"

  exec 9>"${XDG_RUNTIME_DIR:-/tmp}/pa-autodeploy.lock"
  flock -n 9 || { log "đang có lần deploy khác chạy, bỏ qua"; return 0; }

  cd "$deploy_dir"
  git fetch --quiet origin "$branch"
  local target current built
  target="$(git rev-parse "origin/$branch")"
  current="$(git rev-parse HEAD)"
  built="$(cat app/build/.deployed-rev 2>/dev/null || true)"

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
  local old_caddyfile
  old_caddyfile="$(cat infra/Caddyfile 2>/dev/null || true)"
  git checkout --quiet --detach "$rev"

  local app="$deploy_dir/app"
  (cd "$app" && flutter pub get --enforce-lockfile >/dev/null && \
     rm -rf build/web.next && \
     flutter build web --release --output "$app/build/web.next")
  # Đổi bản phục vụ bằng hai lần rename.
  rm -rf "$app/build/web.prev"
  [[ -d "$app/build/web" ]] && mv "$app/build/web" "$app/build/web.prev"
  mv "$app/build/web.next" "$app/build/web"
  rm -rf "$app/build/web.prev"
  echo "$rev" > "$app/build/.deployed-rev"

  if [[ "$(cat infra/Caddyfile)" != "$old_caddyfile" ]]; then
    log "Caddyfile thay đổi → reload pa-web"
    systemctl --user reload-or-restart pa-web.service
  fi
  log "xong: $(git log -1 --format='%h %s')"
}

log() { printf '[autodeploy] %s\n' "$*"; }

main "$@"
exit
