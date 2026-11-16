# MCP server Google Tasks

List và nhắc nhở Google Tasks cho Hermes. Lấy từ
[doquannnn/google-tasks-mcp-server](https://github.com/doquannnn/google-tasks-mcp-server) (commit `12c3b3c`,
2026-11-16), chạy thành service `google-tasks` trong `compose.yaml`. TypeScript chạy thẳng bằng Node
(`NODE_VERSION` trong `versions.env`), chỉ có 2 gói: `@modelcontextprotocol/sdk` và `zod`, khoá bằng
`package-lock.json`.

Khác với repo gốc:
- Chạy trong container, chung network namespace với `agent`. Server ở `127.0.0.1:8730/mcp`, không publish
  cổng, nên không cần bearer token. Hermes khai báo `mcp_servers.gtasks`; tool phía model có dạng
  `mcp__gtasks__add_tasks`, ...
- Đăng nhập Google nằm ở `~/.config/personal-assistant/google-tasks/`: `infra/google-tasks.sh auth | check`
  (`infra/README.md` mục 4e). Khi chưa đăng nhập, server vẫn chạy và mọi tool trả về cách đăng nhập.
- `scripts/serve-mock.ts`: server chạy với Google Tasks giả trong RAM (`PA_GTASKS_MOCK=1 ./start.sh`).
- `scripts/dump.ts`: in mọi list/task, đọc qua chính server (`./dc exec -T google-tasks node scripts/dump.ts`).

| File | Việc |
|---|---|
| `src/server.ts` | stdio (mặc định) hoặc `--http` (Streamable HTTP, stateless) |
| `src/tools.ts` | 12 tool kiểu todoist-mcp: `find-*`, `add-*`, `update-*`, `complete/uncomplete-tasks`, `move-task`, `delete-object`, `get-overview`; `tasklist` nhận tên hoặc ID |
| `src/google-tasks.ts` | client REST tối giản: refresh token, phân trang |
| `scripts/auth.ts`, `check-auth.ts` | OAuth loopback + PKCE → `token.json`; kiểm tra (exit 2 = cần đăng nhập lại) |
| `scripts/parse-reminders.ts`, `import-reminders.ts` | export Apple Reminders (Markdown) → list/task, import không qua model |
| `test/mock-google.ts`, `test/e2e.ts` | Google Tasks API giả; test end-to-end |

Google Tasks chỉ lưu **ngày**. Không có giờ, lặp lại hay ưu tiên: giờ và lặp lại ghi vào `notes`
(`Giờ: 10:00 · Lặp lại: Hằng tuần`). SOUL.md có đoạn dạy model dùng các tool này.

```bash
./dc build google-tasks && ./dc up -d google-tasks      # sửa code xong
docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$PWD/mcp_servers/google-tasks/data:/app/data:ro" pa-google-tasks:node26.13.1 node test/e2e.ts
```

`test/e2e.ts` đọc `data/reminders.md`. Thư mục `data/` đã được gitignore vì chứa dữ liệu cá nhân, chép file export vào
đó trước khi chạy. Thử cả đường đi qua model local: `bench/app_google_tasks_suite.py --mock` (stack mock) hoặc
`--real` (tài khoản thật; bench chỉ tạo, không xoá gì).

Thêm gói npm: `docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD/mcp_servers/google-tasks:/w" -w /w
node:$NODE_VERSION-slim npm install <gói>`. Lệnh này ghi `package.json` và `package-lock.json`; image build bằng `npm ci`.
