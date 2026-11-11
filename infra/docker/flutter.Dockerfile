# syntax=docker/dockerfile:1
# Flutter SDK đúng tag FLUTTER_VERSION (versions.env) cho web: pub, analyze, test, build web, dev server.
# Không có Android SDK / Xcode: build Android, iOS, desktop vẫn làm ngoài container.
# SDK cài dưới user thường (uid của người dùng trên máy) nên flutter tự ghi cache được và
# file sinh ra trong app/ (pubspec.lock, .dart_tool, build/) không thành của root.
FROM debian:trixie-slim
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
