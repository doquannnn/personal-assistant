# Kế hoạch: đóng gói Docker, package manager, chỉ mục documentation

Ngày lập: 2026-11-11. Trạng thái: **hoàn tất (2026-11-11): bản thật chạy bằng container qua `./start.sh`**.

## 0. Hiện trạng (đã kiểm tra trên máy)

| Thứ | Hiện tại |
|---|---|
| Tiến trình chạy nền | 5 service systemd user: `llama-server` :8090, `pa-llm-proxy` :8080, `hermes-gateway` :8642, `pa-web` (Caddy :8700/:8701), `pa-tunnel` (ngrok) |
| Việc chạy một lần / định kỳ | `pa-llm-warmup` (oneshot), `pa-deploy.timer` (2 phút), `pa-backup.timer` (hằng ngày) |
| Phiên bản | Flutter 3.47.9 / Dart 3.13.7 (`~/flutter`), Python 3.14.4, uv 0.12.17, Hermes v0.23.0 (commit `2bd378ed`), llama.cpp `b12207` (Vulkan), Caddy 2.11.9, ngrok 3.39.13 |
| Phần cứng | Ryzen 7 8845HS, iGPU Radeon 780M (Vulkan), 28 GB RAM (còn trống ~8 GB) |
| Docker | Engine 29.1.3 + Compose 2.40.3 (cài 2026-11-11, gói Ubuntu) |
| Python của repo | 3 file, chỉ dùng stdlib, chưa có `pyproject.toml` |
| Flutter của repo | `pubspec.yaml` + `pubspec.lock` đã commit; 3 dependency (`http`, `shared_preferences`, `cupertino_icons`) |
| MCP server tự viết | Chưa có cái nào |
| `CLAUDE.md` | Chưa có |

## 1. Bao nhiêu service, đóng gói thế nào

### Đề xuất: 5 container chạy thường trực + 2 job + 2 container công cụ

| # | Container | Image | Vai trò | Vì sao tách riêng |
|---|---|---|---|---|
| 1 | `llm` | tự build `pa-llm` (`infra/docker/llm.Dockerfile`): Ubuntu 26.04 + file nhị phân phát hành `b12207` (image chính chủ không có tag cho bản này) | llama-server, cần `/dev/dri` | Nặng nhất, khởi động lại mất ~20 s và mất prompt cache; không được restart theo thứ khác |
| 2 | `llm-proxy` | `python:3.14-slim` + uv | `infra/llm-proxy.py` (thinking level, chèn giờ, cắt vòng lặp) | Code của mình, sửa thường xuyên; restart 1 s mà không đụng `llm` |
| 3 | `agent` | image chính chủ `nousresearch/hermes-agent` ghim đúng bản v0.23.0 (hoặc build từ `Dockerfile` của Hermes) | Hermes gateway + API, cả hai profile `default` và `dev` | Một tiến trình đã multiplex hai profile, không cần 2 container |
| 4 | `web` | multi-stage: `flutter build web` → `caddy:2.11-alpine` | Caddy + bản web đã build nằm sẵn trong image | Bản chính = một image bất biến, rollback = đổi tag |
| 5 | `tunnel` | `ngrok/ngrok:3.39.13` | Cửa duy nhất ra Internet | Tách secret ngrok khỏi mọi thứ khác |
| job | `llm-warmup` | cùng image với `llm-proxy` | Làm nóng cache hai profile rồi thoát | `restart: "no"`, `depends_on: agent (healthy)` |
| job | `backup` | `alpine` + zip | Zip volume dữ liệu Hermes | Chạy theo lịch, không thường trực |
| dev | `flutter` | tự build: `debian:trixie-slim` + Flutter clone đúng tag (`infra/docker/flutter.Dockerfile`) | `pub get`, `analyze`, `test`, dev server :8765, build preview | Chỉ bật với `--profile dev` |
| dev | `docs-index` | `python:3.14-slim` + uv + git | Build chỉ mục docs (mục 3) | Chỉ chạy khi nâng phiên bản |

Không tách thêm:
- **Database**: dữ liệu là SQLite + file trong `~/.hermes`, chỉ là một volume, không phải service.
- **Hermes dashboard**: chưa dùng.
- **MCP server**: quy ước cho sau này. Server stdio do Hermes tự spawn nên nằm **trong** image `agent` (image dẫn xuất `FROM hermes` + `uv sync`). Server HTTP thì mỗi cái một container riêng. Chưa có server nào nên chưa tính.

### Mạng và dữ liệu

- Một mạng bridge riêng; service gọi nhau bằng tên: `llm:8090`, `llm-proxy:8080`, `agent:8642`, `web:8700`.
- Chỉ `web` publish cổng ra máy, và chỉ `127.0.0.1:8700`, `127.0.0.1:8701`. `tunnel` đi tới `web:8700` trong mạng nội bộ. Giữ nguyên nguyên tắc "một cửa ra Internet".
- Volume: `~/.hermes` → `/opt/data` (agent, backup), `~/llm/models` → `/models` chỉ đọc (llm), thư mục preview (web), pub cache (flutter).
- Secrets giữ nguyên chỗ cũ (`~/.config/personal-assistant/*.env`, `~/.hermes/.env`), đưa vào bằng `env_file`, không commit.

### Phải sửa trong code để chạy được trong container

| File | Sửa |
|---|---|
| `infra/llama-server.sh` | Thêm biến `HOST` (mặc định `127.0.0.1`, trong container `0.0.0.0`) |
| `infra/llm-proxy.py` | Địa chỉ bind lấy từ env; `PA_UPSTREAM=llm:8090` (đã có sẵn biến) |
| `infra/Caddyfile` | `127.0.0.1:8642` → `{$HERMES_UPSTREAM:127.0.0.1:8642}`, tương tự cho :8765; bỏ `bind 127.0.0.1` khi ở trong container |
| `agent/hermes-config.example.yaml` | `base_url: http://llm-proxy:8080/v1` |
| `start.sh`, `dev.sh`, `preview.sh`, `infra/autodeploy.sh`, `infra/backup.sh` | Gọi `docker compose ...` thay cho systemctl / flutter trên máy |
| Mới | `compose.yaml`, `versions.env`, `infra/docker/{web,llm-proxy,agent,flutter}.Dockerfile` |

Lịch chạy (deploy 2 phút, backup hằng ngày): giữ **hai systemd timer trên máy**, chúng chỉ gọi `docker compose build web && up -d web` và `docker compose run --rm backup`. Đơn giản hơn nhét cron vào container.

### Rủi ro

1. **GPU Vulkan trong container (rủi ro lớn nhất).** Cần `devices: [/dev/dri]` + `group_add: [video, render]`. Image GPU của llama.cpp chỉ được CI build chứ không test; có issue báo bản Vulkan trong Docker không nhận card AMD. Cổng kiểm: chạy `bench/latency.py` trước/sau, chênh > 5 % hoặc không nhận GPU thì **để `llm` chạy trên máy như hiện nay**, 4 container còn lại gọi qua `host.docker.internal`.
2. ~~Hermes bind địa chỉ~~ **Đã giải quyết**: docs Hermes v0.23.0 xác nhận `API_SERVER_HOST=0.0.0.0` (kèm `API_SERVER_ENABLED=true`, `API_SERVER_KEY`) cho chạy trong mạng bridge.
3. **Cài Docker cần sudo**, bạn phải tự chạy. Image Hermes (có Playwright) và Flutter mỗi cái vài GB đĩa.
4. **Quyền file `~/.hermes`**: đặt `HERMES_UID/GID=1000` để file không đổi chủ.
5. **Build iOS/Android/desktop không đóng gói được** (iOS cần macOS). Container `flutter` chỉ lo web, `analyze`, `test`.
6. `hermes update` (kiểu git) không còn dùng; nâng Hermes = đổi tag trong `versions.env` rồi build lại.

## 2. Package manager chạy trong container

Nguyên tắc: **một file `versions.env` ghim mọi phiên bản công cụ**, compose truyền vào Dockerfile bằng build arg. Lockfile của từng ngôn ngữ ghim thư viện.

| Ngôn ngữ / thứ | Quản lý bằng | Ghim ở đâu | Trong Docker |
|---|---|---|---|
| Python (code của mình) | **uv**: một `pyproject.toml` gốc (hiện không có dependency); thành workspace khi có `mcp_servers/*` | `uv.lock`, `.python-version` (3.14) | `COPY --from=ghcr.io/astral-sh/uv:0.12.17 /uv /bin/` rồi `uv sync --locked --no-dev`, cache mount `/root/.cache/uv` |
| Python (Hermes) | uv, `uv.lock` của chính Hermes | tag Hermes trong `versions.env` | Dockerfile chính chủ lo; không trộn với workspace của mình |
| Dart/Flutter: thư viện | **pub** (`flutter pub`) | `pubspec.lock` (đã có) | `flutter pub get --enforce-lockfile`, pub cache là cache mount / named volume |
| Dart/Flutter: SDK | tag git của Flutter | `FLUTTER_VERSION` trong `versions.env`, `flutter: ">=3.47.0"` trong `environment` của `pubspec.yaml` | `git clone --branch ${FLUTTER_VERSION}` trong Dockerfile, cài dưới user thường (image cirruslabs chạy root nên file ghi ra `app/` sẽ thành của root) |
| Binary (llama.cpp, Caddy, ngrok) | tag image | `versions.env` | `image: ...:${LLAMA_TAG}` |
| Bash, Jinja, YAML | không có package | — | — |

Lưu ý:
- Không cần FVM: trong Docker, tag image đã làm đúng việc của FVM. Nếu vẫn muốn chạy Flutter ngoài container (build iOS trên máy Mac) thì mới thêm `.fvmrc` đọc cùng số phiên bản.
- Lệnh hằng ngày đổi thành `./dc run --rm flutter flutter pub add <gói>` và `./dc run --rm python uv add <gói>` (`./dc` = `docker compose --env-file versions.env`); lockfile ghi ngược ra repo qua bind mount.

## 3. Chỉ mục documentation cho Claude

### Kết luận tìm hiểu

1. **Phần lớn tài liệu đúng phiên bản đã nằm sẵn trên đĩa, không cần crawl.**
   - Mã nguồn Flutter SDK kèm dartdoc: `<flutter>/packages/flutter/lib` — đúng bản đang dùng.
   - Pub cache: mã nguồn + README + CHANGELOG + `example/` của mọi gói, đúng bản trong `pubspec.lock`.
   - Hermes: repo tại đúng commit đang chạy. llama.cpp: `tools/server/README.md` tại tag `b12207`.
2. **Có MCP server chính chủ, miễn phí: `dart mcp-server`** (Dart ≥ 3.9, máy đang 3.13.7). Nó phân tích lỗi, tra ký hiệu/chữ ký hàm theo đúng phiên bản project, tìm gói trên pub.dev, chạy test. Cài: `claude mcp add --transport stdio dart -- dart mcp-server`. Đây là thứ chống "sai cú pháp theo phiên bản" tốt nhất, vì `analyze` là sự thật cuối cùng.
3. **Cách crawl tốt nhất là không crawl HTML mà clone repo nguồn của trang docs.** Các trang docs đều build từ markdown trong git: lấy bằng `git clone --depth 1 --filter=blob:none --sparse` đúng tag. Miễn phí, không rate limit, không phải lọc HTML, ghim được phiên bản.
4. `docs.flutter.dev/llms.txt` có tồn tại nhưng chỉ là mục lục ~110 link trỏ tới HTML, không có `llms-full.txt`. Dùng làm danh sách "trang nào quan trọng", không dùng làm nguồn nội dung.
5. Phương án miễn phí thay Context7 có sẵn: `arabold/docs-mcp-server` (MIT, có image Docker, SQLite, lưu riêng từng phiên bản, không có embedding thì tìm full-text, embedding dùng được Ollama/llama.cpp local).

### Nguồn cho từng công nghệ

| Công nghệ | Nguồn (ưu tiên từ trên xuống) | Ghim theo |
|---|---|---|
| Flutter API | Mã nguồn SDK + `dart mcp-server` | bản SDK |
| Flutter hướng dẫn + **breaking changes theo từng bản** | repo `flutter/website` (`src/content/`, nhất là `release/breaking-changes/`) | commit SHA lúc build (site không gắn tag) |
| Dart ngôn ngữ | repo `dart-lang/site-www` + CHANGELOG của SDK | commit SHA |
| Gói pub | pub cache | `pubspec.lock` |
| Hermes | thư mục docs trong repo Hermes | tag v0.23.0 |
| llama.cpp server | `tools/server/README.md`, `docs/` | tag `b12207` |
| Caddy | repo `caddyserver/website` (`src/docs/markdown`) | commit SHA |
| uv | `docs/` trong repo `astral-sh/uv` | tag 0.12.17 |
| Docker Compose | repo `docker/docs`, chỉ phần compose file reference | commit SHA |
| ngrok | trang docs; không có repo markdown thì mới crawl sitemap → HTML → markdown | ngày crawl |

### Đưa vào ngữ cảnh Claude: ba tầng

**Đề xuất: file markdown + grep, không dùng vector DB.** Claude Code tìm trong file local rất tốt, câu hỏi về API chủ yếu là tên ký hiệu (full-text thắng embedding), không tốn token cho schema tool MCP, không phụ thuộc gì thêm.

| Tầng | Nội dung | Kích thước | Khi nào vào ngữ cảnh |
|---|---|---|---|
| 1. Bảng phiên bản | `CLAUDE.md` gốc: bảng công nghệ → phiên bản → docs nằm đâu, và 2 luật: "không chắc API thì grep `docs-index/` trước", "sửa Dart xong chạy analyze" | ~30 dòng | Mọi phiên |
| 2. Cheatsheet theo công nghệ | `app/CLAUDE.md`, `infra/CLAUDE.md`: phiên bản, API đã deprecated → thay bằng gì, khác gì so với kiến thức cũ, quy ước của project | ≤ 150 dòng mỗi file | Tự nạp khi Claude đọc file trong thư mục đó |
| 3. Docs đầy đủ | `docs-index/raw/<lib>@<version>/**.md` | hàng chục MB, **gitignore** | Chỉ khi Claude grep/đọc đúng đoạn cần |

Cheatsheet tầng 2 do Claude tự chưng cất từ tầng 3 (đọc breaking changes giữa bản cũ và bản mới), bạn duyệt một lần. Dùng `CLAUDE.md` lồng trong thư mục con vì `.claude/` đang bị gitignore.

`docs-mcp-server` để dành: chỉ thêm nếu sau này grep không đủ, hoặc muốn agent Hermes cũng tra được docs.

### Build một lần, chỉ cập nhật khi đổi phiên bản

```
docs-index/
  manifest.toml   # commit: lib → repo, đường dẫn docs, ref lấy từ biến nào trong versions.env
  BUILT.lock      # commit: lib → phiên bản + commit SHA đã build
  build.py        # chạy trong container docs-index
  raw/            # gitignore
```

- `build.py`: so `versions.env` với `BUILT.lock`, chỉ clone lại lib nào lệch, ghi SHA mới.
- `build.py --check`: thoát mã ≠ 0 và in "flutter 3.44 → 3.47, chỉ mục cũ" nếu lệch. Gắn vào hook SessionStart của Claude Code để tự báo.
- Quy trình nâng phiên bản: sửa `versions.env` → `docker compose run --rm docs-index` → Claude đọc breaking changes giữa hai bản, cập nhật cheatsheet → sửa code → `analyze` + `test`.

## 4. Thứ tự làm

| Bước | Việc | Xong khi |
|---|---|---|
| A | Chỉ mục docs (mục 3) + `CLAUDE.md` + cài `dart mcp-server`. Không cần Docker, làm trước vì nó giúp các bước sau | `build.py --check` sạch; Claude tra được docs Compose/Caddy/Flutter local |
| B | `versions.env`, uv workspace, `--enforce-lockfile` | `uv sync --locked` và `flutter pub get --enforce-lockfile` chạy được, hành vi không đổi |
| C | Bạn cài Docker Engine + compose plugin (sudo) | `docker compose version` chạy không cần sudo |
| D | Container hoá từng cái, ít rủi ro trước: `web` → `llm-proxy` → `tunnel` → `agent` → `llm` (có cổng benchmark). Chạy song song systemd tới khi tương đương rồi mới tắt unit | App trên iPhone chạy qua toàn container; `bench/latency.py` không tệ hơn 5 % |
| E | Viết lại `start.sh`/`dev.sh`/`preview.sh`, autodeploy, backup, `infra/README.md`, `ARCHITECTURE.md` | Một lệnh `docker compose up -d` dựng lại toàn bộ trên máy sạch |

## 5. Quyết định (2026-11-11)

1. **Docker Engine + Docker Compose.** Yêu cầu giữ nguyên trải nghiệm: `./start.sh --dev` vẫn là một lệnh; bên dưới nó `docker compose up` các container, **Ctrl+C tắt hết** (chạy compose ở foreground, `trap` gọi `docker compose stop`).
2. `llm`: **chạy thử trong container**, quyết bằng `bench/latency.py` (ngưỡng 5 %).
3. Chỉ mục docs: **file + grep**.
4. Bắt đầu từ bước A.

## 6. Tiến độ

- **Bước A — xong (2026-11-11).** `versions.env`, `docs-index/` (8 lib, 33 MB, `--check` sạch), `CLAUDE.md` gốc + `app/CLAUDE.md` + `infra/CLAUDE.md`, `.mcp.json` cho `dart mcp-server`. Chưa làm: hook SessionStart gọi `build.py --check` (file `.claude/settings.json` Claude không được ghi; thêm tay nếu muốn).
- **Bước B — xong (2026-11-11).** `pyproject.toml` + `uv.lock` + `.python-version`; `compose.yaml` + `./dc` + `infra/docker/{python,flutter}.Dockerfile`; `--enforce-lockfile` trong `infra/autodeploy.sh`, `preview.sh`. Đã chạy trong container (uid 1000, file ghi ra repo không thành của root): `pa-python-tools` 398 MB — `uv sync --locked`, `docs-index/build.py --check`; `pa-flutter:3.47.9` 2,07 GB — `flutter pub get --enforce-lockfile`, `analyze` (sạch), `test` (9/9), `build web --release` (20 s). Lưu ý: `app/.dart_tool` ghi đường dẫn pub cache của nơi chạy `pub get` gần nhất, nên đổi qua lại giữa Flutter trên máy và trong container thì mỗi bên tự `pub get` lại (vài giây, vô hại). Build image lần đầu chậm chủ yếu do tải từ `deb.debian.org`.
- **Bước C — xong**: Docker Engine 29.1.3, Compose 2.40.3.
- **Bước D — xong phần container, còn phép đo GPU (2026-11-11).** `compose.yaml` có `llm`, `llm-proxy`, `agent`, `web`, `tunnel` + job `llm-warmup`. Image: `pa-llm:b12207` 653 MB, `pa-python` 257 MB, `pa-web` 148 MB, `nousresearch/hermes-agent:v0.23.0` 4,56 GB.
  - Đã thử trong project riêng `pa-test` (cổng 18xxx, thư mục Hermes tạm, không đụng bản thật): web phục vụ PWA + deep link + `no-cache`; `/api/*` qua Caddy tới `agent` (200, thiếu key 401); tạo session và stream SSE qua Caddy; `agent` gọi được `llm-proxy` ở `127.0.0.1:8080` (chung network namespace); giờ trong container khớp giờ máy; file Hermes ghi ra thuộc uid 1000.
  - **`.env` của Hermes thắng biến môi trường container**: `API_SERVER_HOST=127.0.0.1` trong `~/.hermes/.env` làm API chỉ nghe loopback của container, `web` nhận 502. Khi chuyển hẳn sang container phải **xoá dòng `API_SERVER_HOST` khỏi `~/.hermes/.env`** (mặc định vẫn là `127.0.0.1` nên bản chạy trên máy không đổi; compose đặt `0.0.0.0`).
  - `llm-proxy` dùng chung network namespace với `agent`: `~/.hermes/config.yaml` không phải sửa; đổi lại, tạo lại container `agent` thì `llm-proxy` khởi động lại theo.
  - GPU: `llama-server --list-devices` trong container thấy đúng `Vulkan0: AMD Radeon 780M Graphics (RADV PHOENIX)` như trên máy. **Chưa đo tốc độ suy luận trong container** (phải tạm dừng llama-server đang chạy; Claude không được phép làm). Số nền trên máy: `bench/runs/20261111-docker-baseline-host.jsonl` (mức off: TTFT 0,25 s, tổng 0,74–1,31 s). Chạy `./infra/docker-llm-trial.sh` để đo; script tự trả lại bản trên máy khi xong.
  - Chưa thử: `tunnel` (domain ngrok đang do bản chính giữ), `llm-warmup` trong container (cần `llm`).
- **Phép đo GPU (bạn chạy `infra/docker-llm-trial.sh`, 2026-11-11 16:47)**: container dùng được GPU, không thấy chênh lệch đo được. Trung vị thời gian tới token đầu: 0,26 s so với 0,25 s (tắt suy nghĩ), 2,87 s so với 2,84 s (mức thấp). Tốc độ sinh (ký tự/giây sau token đầu): −7 % ở mức tắt, +2 % ở mức thấp — hai chiều ngược nhau, tức nằm trong nhiễu của phép đo (15 lượt mỗi mức, câu trả lời mỗi lần dài khác nhau). Phép đo này không đủ nhạy để khẳng định ngưỡng 5 %; quyết định: **dùng `llm` trong container**, giữ `infra/start-systemd.sh` làm đường lui. Số liệu: `bench/runs/20261111-1647-docker-llm-container.jsonl`. Hai dòng log GPU và tốc độ sinh của script in ra trống (mẫu grep không khớp log), không ảnh hưởng số đo.
- **Bước E — đã viết, chưa chạy trọn vẹn (2026-11-11).**
  - `start.sh` mới: dừng bản systemd nếu đang chạy, build image còn thiếu, `./dc up -d`, đợi các cổng, giữ terminal; Ctrl+C → `docker compose down`. `--dev` chạy `flutter-dev` trong container (hot reload r/R/q) sau Caddy :8701. `--logs`, `--build`. Bản cũ chuyển thành `infra/start-systemd.sh`.
  - `infra/autodeploy.sh`: build image `pa-web` từ `origin/main` bằng `./dc` của chính bản đó, rồi thay container `web` nếu stack đang chạy. Chỉ có tác dụng sau khi nhánh này vào `main`.
  - Backup không đổi: dữ liệu vẫn ở `~/.hermes`, `pa-backup.timer` trên máy vẫn dùng được.
  - Đã thử (project `pa-test`): `flutter-dev` biên dịch và phục vụ qua Caddy. Sửa một lỗi tìm ra khi thử: phải `pub get` trước `flutter run`, nếu không `.dart_tool` trỏ sai pub cache làm hỏng biên dịch.
  - **Chưa chạy được**: `./start.sh` trọn vẹn (nó dừng bản thật — Claude không được phép), nên chưa xác nhận: toàn chuỗi với dữ liệu thật, `llm-warmup` và `tunnel` trong container, Ctrl+C dọn sạch, auto-deploy mới.
  - Việc của bạn trước lần chạy đầu: xoá dòng `API_SERVER_HOST` trong `~/.hermes/.env` (script sẽ dừng và in lệnh).
- **Chạy thật lần đầu (2026-11-11 17:02, `./start.sh --dev`)**: 5 container lên và healthy (`llm`, `agent`, `llm-proxy`, `web`, `tunnel`), `flutter-dev` phục vụ ở :8701, `llm-warmup` thoát mã 0 ("prompt cache primed in 15.1s"), các unit systemd cũ đã dừng. Kiểm tra: `:8080/health`, `:8642/health`, `:8700/api/health`, `:8700/preview/api/health` (profile dev), URL ngrok công khai đều 200; chat thật qua `bench/latency.py` trả lời đúng, llama-server sinh 24,4 token/giây.
- Chưa kiểm: Ctrl+C dọn sạch container trên stack thật, và auto-deploy mới (chạy lần đầu sau khi nhánh này vào `main`).
