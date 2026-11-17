# Personal Assistant — Kiến trúc tổng thể

```
┌──────────────────────────────────────────────────┐
│ 1. CLIENT: Flutter app (iOS/Android/Web/Desktop) │
└──────────────────────────────────────────────────┘
                         │ HTTPS + SSE, https://<tên>.ngrok-free.app
                         ▼  Bearer API_SERVER_KEY
┌──────────────────────────────────────────────────┐
│ ngrok tunnel → Caddy 127.0.0.1:8700              │
│   /api/* → :8642   ·   /* → bản web (PWA)        │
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

5. HẠ TẦNG: ngrok + Caddy, Docker, systemd timer, backup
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
   - `SOUL.md`: tính cách / system prompt. Bản gốc ở `agent/SOUL.md` (chép vào `~/.hermes/SOUL.md`); có danh sách công cụ đang có / chưa kết nối để agent trả lời
     "chưa được kết nối" / "chưa có công cụ" ngay thay vì đi tìm.
   - `memories/`: bộ nhớ dài hạn của người dùng.
   - `skills/`: kỹ năng/quy trình agent dùng lại. App không nạp skill nào (toolset `skills` tắt ở `api_server`, xem `agent/hermes-config.example.yaml`).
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
     `agent`, `web`, `watch`, `searxng`, `mcp`, `qdrant`, `embed`, `tunnel`; `./start.sh` bật, Ctrl+C tắt hết. Phiên bản ghim ở `versions.env`.
   - Service `mcp` chạy ba MCP server dưới đây trong một tiến trình Python (`mcp_servers/main.py`), mỗi server một cổng.
   - Tra cứu web: MCP server `research` (`mcp_servers/research/`) chạy vòng lặp tìm → đọc trang → rút
     dữ kiện có kiểm chứng → tìm tiếp phần còn thiếu, trả bảng kèm nguồn cho agent (tool `search_web`, `read_page`);
     câu hỏi tin tức đi nhánh `news.py`: tiêu đề từ RSS nhiều báo + Brave News, gộp tin trùng, xếp theo số
     trang cùng đưa tin, trả 6–8 tin kèm nguồn.
   - Google Tasks: MCP server `gtasks` (`mcp_servers/google/tasks.py`) để tạo/sửa list và nhắc nhở
     của tài khoản Google (OAuth, một lần đăng nhập chung với Gmail + Calendar, `infra/README.md` mục 4e).
   - Gmail + Google Calendar: MCP server `google` (`mcp_servers/google/`) gọi thẳng Gmail/Calendar API
     (tìm, đọc, gửi mail; xem, tạo, sửa, xoá lịch).
   - Tìm kiếm web: Brave Search API khi có `BRAVE_API_KEY`; dự phòng (không có khoá, Brave từ chối
     hoặc hết hạn mức) là service `searxng` (SearXNG, `infra/searxng/settings.yml`) trả JSON tại
     `http://searxng:8080/search?format=json`, chỉ nghe trong mạng compose, không publish cổng.
   - Bộ nhớ dài hạn: plugin mem0 của Hermes (chế độ OSS, `infra/mem0.sh`) chạy kèm USER.md /
     MEMORY.md: vector ở `qdrant`, embedding bge-m3 ở `embed` (llama-server thứ hai, CPU), tách sự thật bằng Gemma qua
     llm-proxy `/bg` (tắt suy nghĩ, chỉ chạy khi chat rảnh). Chi tiết: `infra/README.md` mục 4d.
   - systemd chỉ còn giữ lịch: `pa-deploy.timer` (build image web khi `main` đổi), `pa-backup.timer`.
   - Backup: `pa-backup.timer` mỗi ngày zip toàn bộ `~/.hermes` + snapshot qdrant của mem0 (`infra/backup.sh`).
   - Canh lỗi: service `watch` (`infra/pa-watch.py`) nhận lỗi Dart qua `/_report`, chạy canary
     qua ngrok mỗi 15 phút, báo cáo lượt hỏng hằng ngày → Telegram (`infra/README.md` mục 4c).

6. **Dữ liệu và phát hành: chỉ một bản**
   - Mọi dữ liệu nằm ở Hermes (SQLite `state.db` + file trong `~/.hermes`), app chỉ lưu API key
     và mức suy nghĩ.
   - Không có bản dev/preview: merge vào `main` là deploy lên app chính, thử trực tiếp ở đó
     (`infra/README.md` mục 4).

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
