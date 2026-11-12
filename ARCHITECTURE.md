# Personal Assistant — Kiến trúc tổng thể

```
┌──────────────────────────────────────────────────┐
│ 1. CLIENT: Flutter app (iOS/Android/Web/Desktop) │
└──────────────────────────────────────────────────┘
                         │ HTTPS + SSE, https://<tên>.ngrok-free.app
                         ▼  Bearer API_SERVER_KEY
┌──────────────────────────────────────────────────┐
│ ngrok tunnel → Caddy 127.0.0.1:8700              │
│   /api/* → :8642   ·   /* → app/build/web (PWA)  │
└──────────────────────────────────────────────────┘
                         │
                         ▼
┌──────────────────────────────────────────────────┐
│ 2. AGENT: Máy Linux — Hermes Agent (Python)      │
│    gateway + API server (FastAPI, :8642)         │
│    SOUL.md, memories/, skills/, cron/            │
└──────────────────────────────────────────────────┘
          │                          │ MCP (stdio/HTTP)
          ▼                          ▼
┌─────────────────────┐   ┌──────────────────────────────┐
│ 3. MODEL            │   │ 4. MCP SERVERS (Python, tự viết)│
│ Ollama/llama.cpp    │   │ lịch, ghi chú, smarthome…    │
│ hoặc cloud API      │   └──────────────────────────────┘
└─────────────────────┘

5. HẠ TẦNG: ngrok + Caddy, Docker, systemd, backup
```

## Thành phần

1. **Client — Flutter (Dart), đa nền tảng**
   - Một codebase cho iOS, Android, Web, macOS/Windows/Linux.
   - Chat UI, nhận streaming qua SSE; gọi REST cho các thao tác khác.
   - Trên iPhone dùng dạng PWA (Safari → Thêm vào MH chính), serve từ máy Linux.
   - Bản web gọi API cùng origin qua `/api/...` (không cần CORS); mọi request gửi
     `Authorization: Bearer <API_SERVER_KEY>`.

2. **Agent — Hermes Agent (Python)**
   - API server: FastAPI + uvicorn, cổng `8642`; endpoint chat trả SSE.
   - Gateway: auth (Bearer `API_SERVER_KEY`), điều phối request → vòng lặp agent (LLM ↔ tool).
   - `SOUL.md`: tính cách / system prompt. Bản gốc ở `agent/SOUL.md` (chép vào `~/.hermes/SOUL.md`
     và `~/.hermes/profiles/dev/SOUL.md`); có danh sách công cụ đang có / chưa kết nối để agent trả lời
     "chưa được kết nối" / "chưa có công cụ" ngay thay vì đi tìm.
   - `memories/`: bộ nhớ dài hạn của người dùng.
   - `skills/`: kỹ năng/quy trình agent dùng lại.
   - `cron/`: tác vụ định kỳ (nhắc việc, tóm tắt ngày…).

3. **Model**
   - Local: Ollama hoặc llama.cpp (API tương thích OpenAI).
   - Hoặc cloud API. Trừu tượng hoá qua một lớp provider để đổi dễ dàng.

4. **MCP servers (Python, tự viết)**
   - Mỗi domain một server: lịch, ghi chú, smarthome…
   - Giao tiếp với agent qua MCP (stdio cho local, HTTP cho remote).

5. **Hạ tầng**
   - ngrok (static domain miễn phí `*.ngrok-free.app`): HTTPS công khai, truy cập từ
     mọi nơi, không cần mở cổng router hay mua tên miền.
   - Caddy (`127.0.0.1:8700`): serve Flutter web + reverse proxy `/api/*` → Hermes `:8642`
     (`flush_interval -1` để SSE không bị buffer).
   - Chi tiết cài đặt: [`infra/README.md`](infra/README.md).
   - Docker Compose (`compose.yaml`, gọi qua `./dc`): mỗi dịch vụ một container — `llm`, `llm-proxy`,
     `agent`, `web`, `tunnel`; `./start.sh` bật, Ctrl+C tắt hết. Phiên bản ghim ở `versions.env`.
   - systemd chỉ còn giữ lịch: `pa-deploy.timer` (build image web khi `main` đổi), `pa-backup.timer`.
   - Backup: `pa-backup.timer` mỗi ngày zip toàn bộ `~/.hermes` (`infra/backup.sh`).
   - Canh lỗi: service `watch` (`infra/pa-watch.py`) nhận lỗi Dart qua `/_report`, chạy canary
     qua ngrok mỗi 15 phút, báo cáo lượt hỏng hằng ngày → Telegram (`infra/README.md` mục 4d).

6. **Dữ liệu: bản chính và bản dev tách riêng**
   - Mọi dữ liệu nằm ở Hermes (SQLite `state.db` + file), app chỉ lưu API key.
   - Bản chính: profile `default` (`~/.hermes`). Preview + dev: profile `dev`
     (`~/.hermes/profiles/dev`), cùng gateway `:8642` ở `/p/dev/`, key riêng.
   - Chi tiết: `infra/README.md` mục 4b, 4c.

## Gợi ý cấu trúc repo

```
app/          # Flutter client
agent/        # Hermes Agent (Python): api/, core/, providers/, SOUL.md, memories/, skills/, cron/
mcp_servers/  # calendar/, notes/, smarthome/ …
infra/        # Caddyfile, docker/ (Dockerfile), systemd units, install/deploy, backup
docs-index/   # chỉ mục documentation đúng phiên bản cho Claude (raw/ không commit)
```

## Nguyên tắc

- Client mỏng: mọi logic AI nằm ở agent.
- Tool mới = thêm MCP server, không sửa core agent.
- Chỉ một cửa ra Internet: ngrok → Caddy. Hermes và các dịch vụ khác chỉ nghe
  `127.0.0.1`; `API_SERVER_KEY` là lớp bảo vệ của agent nên phải dài, ngẫu nhiên.
- Secrets để trong `.env` / `~/.config/...`, không commit.
