# syntax=docker/dockerfile:1
# Build context = gốc repo. Phiên bản lấy từ versions.env (qua ./dc).
#   target sdk   Flutter SDK đúng tag FLUTTER_VERSION cho web: pub, analyze, test, dev server.
#                Không có Android SDK / Xcode: build Android, iOS, desktop vẫn làm ngoài container.
#                SDK cài dưới user thường (uid của người dùng trên máy) nên file sinh ra trong
#                app/ (pubspec.lock, .dart_tool, build/) không thành của root.
#   target web   Caddy + bản web release đã build + Caddyfile: image bất biến của bản chính.
ARG CADDY_VERSION
FROM debian:trixie-slim AS sdk
ARG FLUTTER_VERSION
ARG PA_UID=1000
ARG PA_GID=1000
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl git unzip xz-utils \
    && rm -rf /var/lib/apt/lists/*
RUN groupadd -o -g "$PA_GID" dev && useradd -o -m -u "$PA_UID" -g "$PA_GID" dev \
    && mkdir -p /sdk /work/app /home/dev/.pub-cache \
    && chown dev:dev /sdk /work /work/app /home/dev/.pub-cache
USER dev
ENV PATH=/sdk/flutter/bin:$PATH \
    PUB_CACHE=/home/dev/.pub-cache
RUN git clone --quiet --depth 1 --branch "$FLUTTER_VERSION" https://github.com/flutter/flutter.git /sdk/flutter \
    && flutter config --no-analytics --no-cli-animations \
    && flutter precache --web \
    && flutter --version
WORKDIR /work/app

FROM sdk AS web-build
# pubspec trước: lớp pub get chỉ build lại khi dependency đổi.
COPY --chown=dev:dev app/pubspec.yaml app/pubspec.lock ./
RUN flutter pub get --enforce-lockfile
COPY --chown=dev:dev app/ ./
RUN flutter build web --release
# main.dart.js giữ nguyên URL qua các bản build; Safari đã giữ bản cũ (trước khi Caddy
# gửi no-cache cho nó) sẽ không hỏi lại server. Gắn ?v=<hash nội dung> trong
# flutter_bootstrap.js (luôn no-cache) để mỗi bản build là một URL mới. Giống preview.sh.
RUN v="$(md5sum build/web/main.dart.js | cut -c1-12)" \
    && sed -i "s|\"mainJsPath\":\"main.dart.js\"|\"mainJsPath\":\"main.dart.js?v=$v\"|" \
         build/web/flutter_bootstrap.js \
    && grep -q "main.dart.js?v=$v" build/web/flutter_bootstrap.js

FROM caddy:${CADDY_VERSION}-alpine AS web
COPY --from=web-build /work/app/build/web /srv/app/build/web
COPY infra/Caddyfile /etc/caddy/Caddyfile
ENV PA_REPO=/srv HOME=/srv PA_BIND=0.0.0.0
EXPOSE 8700 8701
HEALTHCHECK --interval=10s --timeout=3s --start-period=5s \
  CMD wget -q -O /dev/null http://127.0.0.1:8700/ || exit 1
