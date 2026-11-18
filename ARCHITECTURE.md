# Personal Assistant — Kiến trúc tổng thể

```
 iPhone (PWA trên Safari) · trình duyệt · Telegram
        │ HTTPS + SSE, https://<tên>.ngrok-free.app, Bearer API_SERVER_KEY
        ▼
 tunnel (ngrok) ──▶ web (Caddy :8700) ── /*        → bản web Flutter (nén sẵn br/gz)
                         │              ── /_report, /_ctx, /_mem → watch (pa-watch.py :8710)
                         │              ── /_memories → memkeep :8750 (xem, thùng rác, duyệt đề xuất)
                         │ /api/*
                         ▼
                   agent (Hermes Agent v0.23.0 :8642) ◀── Telegram (gateway của Hermes)
                     │  SOUL.md, state.db, USER.md / MEMORY.md, plugin mem0
          ┌──────────┼───────────────────────────┬──────────────────────┐
          ▼          ▼                           ▼                      ▼
   llm-proxy :8080   mcp (một tiến trình Python)   qdrant :6333           embed :8091
   (effort, giờ,     research :8720 → Brave/       (vector mem0)          (llama-server
    /bg, _stats)     searxng, gtasks :8730,                                --embedding, bge-m3)
          │          google :8740 → Google API
          ▼
   llm (llama-server b12207 :8090, Vulkan, Gemma 4 26B A4B, 1 slot, ctx 64K)
```

Mọi thứ chạy bằng Docker Compose trên một máy Linux (`compose.yaml`, gọi qua `./dc`; `./start.sh` bật,
Ctrl+C tắt hết). Chỉ `web` publish cổng (127.0.0.1:8700); ngrok là cửa ra Internet duy nhất.
`llm-proxy`, `mcp`, `llm-warmup` dùng chung network namespace với `agent`, nên Hermes gọi chúng qua
`127.0.0.1`. Phiên bản ghim ở `versions.env`, vận hành ở [`infra/README.md`](infra/README.md).

## Thành phần

1. **App — Flutter (`app/`), client mỏng**
   - Bản chính là PWA trên iPhone (Safari → Thêm vào MH chính); cùng codebase build được Android/desktop.
   - Gọi API cùng origin `/api/...` (không cần CORS), header `Authorization: Bearer <API_SERVER_KEY>`;
     chat nhận SSE từ `POST /api/sessions/{id}/chat/stream`.
   - Chỉ lưu API key và mức suy nghĩ (localStorage); hội thoại nằm ở Hermes, mọi thiết bị đồng bộ theo server.
   - Image `pa-web` (Caddy + bản build) do `pa-deploy.timer` build lại khi `origin/main` có commit mới.

2. **Agent — Hermes Agent (service `agent`, image chính chủ `nousresearch/hermes-agent`)**
   - API server `:8642` cho app, gateway Telegram, cron của Hermes. Dữ liệu ở `~/.hermes` (bind mount):
     `state.db` (SQLite, hội thoại), `config.yaml`, `SOUL.md`.
   - `agent/SOUL.md`: tính cách và luật dùng tool (bản gốc, chép vào `~/.hermes/SOUL.md`).
   - `agent/hermes-config.example.yaml`: các khoá đã chỉnh (toolset của app, `tool_search` tắt, MCP server,
     `context_length` = `CTX`…). Toolset của app chỉ gồm `memory`, `session_search` và 3 MCP server
     (prefix system prompt + tool ~8,9K token).
   - Bộ nhớ: USER.md / MEMORY.md của Hermes + plugin mem0 (chế độ OSS): tách sự thật về người dùng
     bằng Gemma qua `llm-proxy /bg` (chạy khi chat rảnh), vector ở `qdrant`, embedding ở `embed`.
     Bản vá plugin và luật tách sự thật: `infra/mem0/`, cài bằng `infra/mem0.sh` (`infra/README.md` mục 4d).

3. **Model — llama.cpp (service `llm`, image `pa-llm`)**
   - `llama-server` Vulkan trên iGPU AMD (RAM dùng chung), Gemma 4 26B A4B QAT Q4_0 + mmproj (ảnh),
     một slot, context 64K, prompt cache trong RAM (`--cache-ram`). Tham số: `infra/llama-server.sh`.
   - `llm-proxy` (`infra/llm-proxy.py`) đứng trước: đổi mức suy nghĩ của app thành ngân sách suy nghĩ,
     chèn giờ địa phương, cho việc nền (`/bg`) chờ chat rảnh, ghi `prefill=/cached=` mỗi lượt,
     `GET /_stats`. `llm-warmup` chạy một lượt lúc khởi động để nạp prefix vào cache.

4. **MCP server (service `mcp`, `mcp_servers/`, Python)** — một tiến trình (`mcp_servers/main.py`), ba server:
   - `research` (`mcp_servers/research/`): tra cứu web nhiều vòng (tìm → đọc → rút dữ kiện có kiểm chứng
     → tìm tiếp), tin tức từ RSS + Brave News. Nguồn tìm: Brave Search API; SearXNG (service `searxng`,
     profile `searxng`) chỉ bật làm dự phòng khi không có khoá Brave.
   - `gtasks` (`mcp_servers/google/tasks.py`): list và nhắc nhở Google Tasks.
   - `google` (`mcp_servers/google/server.py`): Gmail + Google Calendar.
   - Một lần đăng nhập Google cho cả ba: `python3 infra/google-auth.py` (`infra/README.md` mục 4e).

5. **Quản lý ký ức (service `memkeep`, `infra/memkeep/`, Python stdlib)**
   - API `/_memories` cho màn hình Ký ức của app: xem, tìm, xoá mềm, khôi phục trong 30 ngày, duyệt đề xuất.
   - Job dọn ký ức: khi chat rảnh và đã quá 24 giờ từ lần quét trước, tìm ký ức trùng, mâu thuẫn hoặc không phải
     về người dùng, rồi chỉ ghi vào hàng chờ duyệt. Dữ liệu chỉ đổi sau khi người dùng bấm Duyệt.
   - Thùng rác, hàng chờ và nhật ký ở `~/.hermes/pa-memory/`. Vận hành: `infra/README.md` mục 4f.

6. **Canh lỗi và định kỳ**
   - `watch` (`infra/pa-watch.py`): nhận lỗi Dart (`/_report`), canary qua ngrok mỗi 15 phút, báo cáo
     24 h (có dòng "Tốc độ") qua Telegram; phục vụ `/_ctx` (đồng hồ context) và `/_mem` (nút bộ nhớ).
   - `start.sh` tự bật lại service bị dừng, canh bộ nhớ GPU để desktop không sập.
   - systemd: `pa-deploy.timer` (auto-deploy bản web), `pa-backup.timer` (zip `~/.hermes` + snapshot qdrant).

## Cấu trúc repo

```
app/          Flutter client (lib/data: API Hermes, lib/features: chat, hội thoại, kết nối)
agent/        SOUL.md + hermes-config.example.yaml (cấu hình mẫu của Hermes)
mcp_servers/  main.py; research/ (tra cứu web), google/ (Tasks, Gmail, Calendar)
infra/        Caddyfile, docker/ (Dockerfile), llm-proxy, pa-watch, llama-server.sh, mem0/ (vá plugin),
              searxng/, systemd/, cài đặt / deploy / backup
bench/        bench và số đo (RESULTS*.md)
docs/         kế hoạch và lịch sử quyết định
docs-index/   chỉ mục documentation đúng phiên bản (raw/ không commit)
```

## Nguyên tắc

- Client mỏng: mọi logic AI nằm ở agent.
- Tool mới = thêm MCP server (trong `mcp`), không sửa Hermes. Mỗi tool thêm vào làm dài prefix của
  mọi lượt chat: đo `ctx=` trong log `llm-proxy` trước và sau.
- Chỉ một cửa ra Internet: ngrok → Caddy. Service khác không publish cổng; `API_SERVER_KEY` là lớp bảo vệ
  của agent nên phải dài, ngẫu nhiên.
- Secrets để trong `~/.config/personal-assistant/` và `~/.hermes/.env`, không commit.
- Chỉ một bản: merge vào `main` là deploy lên app chính (`infra/README.md` mục 4).
