# Personal Assistant

App chat Flutter (client mỏng) → Caddy → Hermes Agent → llama.cpp chạy local. Kiến trúc:
[ARCHITECTURE.md](ARCHITECTURE.md). Vận hành: [infra/README.md](infra/README.md).
Đóng gói Docker (đã xong, lịch sử quyết định): [docs/ke-hoach-dong-goi-docker-va-chi-muc-docs.md](docs/ke-hoach-dong-goi-docker-va-chi-muc-docs.md).

## Quy trình: chỉ một bản `main`

Không có bản dev/preview. Mỗi thay đổi: nhánh ngắn → commit → push → PR → squash merge → auto-deploy
lên app chính → thử trực tiếp trên app. Có bug: sửa, commit, push, merge tiếp. Xoá nhánh sau merge.
Xong một thay đổi Claude chỉ hỏi "Cập nhật không?"; trả lời có = làm luôn commit + push + merge,
không hỏi lại từng bước (dự án cá nhân). Trước commit vẫn chạy analyze/test.

## Phiên bản và nơi tra tài liệu

Phiên bản công cụ ghim ở [versions.env](versions.env); thư viện ghim bằng lockfile.
Docs đúng phiên bản nằm local trong `docs-index/raw/<lib>@<version>/` (gitignore; thiếu thì
chạy `python3 docs-index/build.py`).

| Công nghệ | Bản | Tra ở đâu |
|---|---|---|
| Flutter | 3.47.9 | `docs-index/raw/flutter@*/`; API: `~/flutter/packages/flutter/lib/src/` hoặc MCP `dart` |
| Dart | 3.13.7 | `docs-index/raw/dart@*/` |
| Gói pub | `app/pubspec.lock` | `~/.pub-cache/hosted/pub.dev/<gói>-<bản>/` (README, CHANGELOG, `lib/`) |
| Hermes Agent | v0.23.0 | `docs-index/raw/hermes@*/website/docs/` |
| llama.cpp | b12207 | `docs-index/raw/llama-cpp@*/tools/server/README.md` |
| Caddy | 2.11.9 | `docs-index/raw/caddy@*/` |
| uv | 0.12.17 | `docs-index/raw/uv@*/docs/` |
| Docker Engine / Compose | 29.1.3 / 2.40.3 | `docs-index/raw/docker-compose@*/` |
| ngrok | 3.39.13 | `docs-index/raw/ngrok@*/` |
| SearXNG | 2026.11.14-a7128d5d1 | `docs-index/raw/searxng@*/docs/admin/settings/`, `.../docs/dev/search_api.rst` |
| Qdrant | v1.20.1 | `docs-index/raw/qdrant@*/docs/` (bộ nhớ mem0; embedding bge-m3 chạy bằng llama-server, service `embed`) |
| Plugin mem0 | 1.3.0 | `~/.hermes/plugins/mem0/` (README, `__init__.py`); `infra/README.md` mục 4d |
| Python | 3.14 | script gốc (`infra/`, `bench/`, `docs-index/`) chỉ dùng stdlib; MCP server `mcp_servers/*` là thành viên uv workspace có gói riêng; `pyproject.toml` + `uv.lock` |

## Bug từ người dùng mô phỏng (simlife)

Sổ bug: `~/.local/share/pa-simlife/BUGS.md`. Khi người dùng nói **"fix bug SIM-xxx"**: đọc mục đó trong sổ, tái hiện, sửa theo quy trình
chỉ-main, rồi chạy `bench/simlife/bugs.py status SIM-xxx fixed`. Không tự sửa bug khi chưa được yêu cầu. Vận hành: [bench/simlife/README.md](bench/simlife/README.md).

## Đánh giá dọn ký ức

Khi người dùng nói **"đánh giá dọn ký ức"**: làm theo mục "Quy trình đánh giá" trong
[docs/danh-gia-don-ky-uc.md](docs/danh-gia-don-ky-uc.md).

## Luật

- Không chắc một API, tham số, khoá cấu hình có tồn tại ở bản đang ghim: grep `docs-index/raw/`
  trước khi viết, đừng viết theo trí nhớ.
- Sửa Dart xong: chạy `flutter analyze` và `flutter test` trong `app/` (Flutter ở `~/flutter/bin`
  nếu không có trong PATH).
- Trước commit: `./check` (analyze + test của app, unittest của `infra/` và `mcp_servers/*`);
  `./check py` / `./check app` chạy riêng từng phần.
- Docker Compose luôn gọi qua `./dc` (nạp `versions.env`); `docker compose` trần sẽ báo thiếu biến.
- Thêm gói: `./dc run --rm flutter flutter pub add <gói>` (Dart), `./dc run --rm python uv add <gói>`
  (Python). Không sửa tay `pubspec.lock` / `uv.lock`; build dùng `--enforce-lockfile` / `--locked`.
- Nâng phiên bản một công cụ: sửa `versions.env` → `python3 docs-index/build.py` → đọc breaking
  changes giữa hai bản → cập nhật cheatsheet (`app/CLAUDE.md`, `infra/CLAUDE.md`) và bảng trên.
- `python3 docs-index/build.py --check` thoát mã 1 nếu chỉ mục lệch `versions.env`.
- Chỉ một cửa ra Internet (ngrok → Caddy); service khác chỉ nghe nội bộ. Secrets không commit.
- Việc chạy nền dự kiến quá 15 phút (benchmark, build lớn…): script phải in thanh tiến độ % ra
  terminal (vd `[#####-----] 50% 12/24 · còn ~8 phút`, cập nhật bằng `\r`) để người dùng theo dõi
  được; script chưa có thì thêm vào trước khi chạy.
