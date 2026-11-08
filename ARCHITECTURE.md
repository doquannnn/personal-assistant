# Personal Assistant — Kiến trúc tổng thể

```
┌──────────────────────────────────────────────────┐
│ 1. CLIENT: Flutter app (iOS/Android/Web/Desktop) │
└──────────────────────────────────────────────────┘
                         │ HTTPS + SSE, qua Tailscale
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

5. HẠ TẦNG: Tailscale, Docker, systemd, backup
```

## Thành phần

1. **Client — Flutter (Dart), đa nền tảng**
   - Một codebase cho iOS, Android, Web, macOS/Windows/Linux.
   - Chat UI, nhận streaming qua SSE; gọi REST cho các thao tác khác.
   - Chỉ kết nối tới agent qua Tailscale (không public ra internet).

2. **Agent — Hermes Agent (Python)**
   - API server: FastAPI + uvicorn, cổng `8642`; endpoint chat trả SSE.
   - Gateway: auth (token), điều phối request → vòng lặp agent (LLM ↔ tool).
   - `SOUL.md`: tính cách / system prompt.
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
   - Tailscale: mạng riêng client ↔ agent.
   - Docker: đóng gói agent, MCP servers, model.
   - systemd: chạy nền, tự khởi động lại.
   - Backup: định kỳ `memories/`, `SOUL.md`, `skills/`, cấu hình.

## Gợi ý cấu trúc repo

```
app/          # Flutter client
agent/        # Hermes Agent (Python): api/, core/, providers/, SOUL.md, memories/, skills/, cron/
mcp_servers/  # calendar/, notes/, smarthome/ …
infra/        # docker-compose, systemd units, script backup
```

## Nguyên tắc

- Client mỏng: mọi logic AI nằm ở agent.
- Tool mới = thêm MCP server, không sửa core agent.
- Không lộ cổng ra internet; secrets để trong `.env`, không commit.
