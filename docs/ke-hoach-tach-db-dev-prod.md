# Kế hoạch: tách dữ liệu bản dev và bản chính

> Trạng thái: **đã làm** (2026-11-11), nhánh `feat/dev-data-isolation`. Hướng dẫn dùng: `infra/README.md` mục 4b, 4c.
>
> **Khác so với bản đề xuất bên dưới:** gateway Hermes đang chạy ở chế độ *multiplex* — một
> tiến trình `:8642` tự phục vụ mọi profile ở `/p/<profile>/`, xác thực bằng `API_SERVER_KEY` trong
> `.env` của profile đó. Vì vậy **không** cần cổng 8643 hay service `hermes-gateway-dev` (mục 3.2):
> Caddy chỉ việc viết lại `/preview/api/*` và `:8701 /api/*` thành `/p/dev/*`.
>
> Kết quả kiểm tra: key prod bị dev trả 401 và ngược lại; chat + "hãy nhớ…" ở preview chỉ ghi vào
> `profiles/dev` (hash `USER.md`, `MEMORY.md`, `SOUL.md`, `config.yaml` của prod không đổi, prod vẫn
> 148 session / 829 message); hội thoại mới trên dev nhớ đúng; backup khôi phục đủ dữ liệu.
> Độ trễ: tin đầu sau khi đổi profile ~11s (đọc lại 5.500 token prompt), sau đó ~1,4s.

## 1. Hiện trạng: dữ liệu đang nằm ở đâu

Repo **không có database của riêng mình**. Toàn bộ dữ liệu do Hermes Agent quản lý,
nằm trong một thư mục duy nhất `~/.hermes` (profile `default`):

| Dữ liệu | Nơi lưu | Ghi chú |
|---|---|---|
| Hội thoại (sessions, messages) | `~/.hermes/state.db` (SQLite, WAL) | ~10 MB, 148 session / 829 message. App đọc/ghi qua `/api/sessions/*` |
| Bộ nhớ dài hạn | `~/.hermes/memories/MEMORY.md`, `USER.md` | Agent tự ghi bằng tool `memory` |
| Tính cách, cấu hình | `SOUL.md`, `config.yaml`, `.env` (có `API_SERVER_KEY`) | |
| Cron, kanban, khác | `cron/`, `kanban.db`, `response_store.db`, `projects.db`… | |

Phía app (Flutter) chỉ lưu **API key và mức suy nghĩ** trong `shared_preferences`
(localStorage trên web) — xem [`local_store.dart`](../app/lib/data/local_store.dart).
Hội thoại không lưu trên máy, luôn lấy từ server
([`hermes_client.dart`](../app/lib/data/hermes_client.dart)).

Mọi lối vào đều đổ về **một** Hermes `127.0.0.1:8642`:

```
:8700 /           bản chính (origin/main)      ─┐
:8700 /preview/   ./preview.sh                  ├──► Hermes :8642 ──► ~/.hermes (1 bộ dữ liệu)
:8701             ./dev.sh --real               ─┘
```

Code thì đã tách (thư mục deploy riêng ở `~/.local/share/personal-assistant/deploy`),
nhưng **dữ liệu dùng chung**.

### Vấn đề

1. **Chat thử lẫn vào lịch sử thật** — phải nhớ xoá tay (đã ghi trong `infra/README.md`).
2. **Nguy hiểm hơn: bộ nhớ dài hạn bị "nhiễm"**. Câu test kiểu "tôi tên A, thích B" được
   agent ghi vào `USER.md` và ảnh hưởng mọi câu trả lời sau này ở bản chính.
3. Thử `SOUL.md`, `config.yaml`, toolset, skill mới là sửa thẳng trên bản chính.
4. Cron/nhắc việc thử nghiệm chạy thật, có thể gửi Telegram thật.
5. Không có backup định kỳ cho `state.db` / `memories/`.

## 2. Các phương án

| Phương án | Ưu | Nhược | Kết luận |
|---|---|---|---|
| **A. Hermes profile `dev`** (`hermes profile create dev`) | Tính năng có sẵn của Hermes; mỗi profile một `HERMES_HOME` riêng → `state.db`, memories, SOUL, config, `.env`, cron riêng. Không đổi schema, không thêm dịch vụ | Phải chạy thêm 1 gateway (RAM ~vài trăm MB); dùng chung bản cài Hermes (nâng cấp Hermes ảnh hưởng cả hai) | **Chọn** |
| B. Tự đặt `HERMES_HOME` khác bằng tay | Giống A | Tự làm lại những gì `profile` đã lo (alias, clone, list) | Không cần |
| C. Chuyển sang Postgres / Supabase / Turso… | "Hiện đại", có branch DB | Hermes tự quản schema SQLite, không cắm DB ngoài được; thêm dịch vụ, thêm chi phí, thêm điểm hỏng. Một người dùng → SQLite là lựa chọn đúng | Loại |
| D. Container Docker riêng cho dev | Cô lập tuyệt đối, kể cả bản Hermes | Nặng, GPU/llama-server phải chia sẻ phức tạp, quá tay cho dự án cá nhân | Để sau, chỉ khi cần thử nâng cấp Hermes |

**Giữ SQLite.** Với 1 người dùng, SQLite + WAL nhanh, không cần server, backup bằng
copy file. "Công nghệ mới" đáng thêm ở đây là backup tự động (mục 3.5), không phải đổi DB.

## 3. Thiết kế đề xuất

```
                        ┌──► Hermes prod :8642  (~/.hermes)                 ─┐
:8700 /            ─────┘                                                    │
:8700 /preview/    ─────┐                                                    ├──► pa-llm-proxy :8080 ──► llama-server :8090
:8701 (dev.sh)     ─────┴──► Hermes dev  :8643  (~/.hermes/profiles/dev)    ─┘     (dùng chung, 1 GPU)
```

### 3.1 Tạo profile dev

```bash
hermes profile create dev --clone --description "Môi trường thử nghiệm"
```

- `--clone`: chép `config.yaml`, `.env`, `SOUL.md`, skills. **Không** chép lịch sử,
  memories, kênh nhắn tin (Telegram) — đúng thứ mình muốn.
- Không dùng `--clone-channels`: hai profile giữ một bot token sẽ tranh nhau.
- Trong `~/.hermes/profiles/dev/.env`:
  - `API_SERVER_PORT=8643`
  - `API_SERVER_KEY=` key mới (`openssl rand -hex 32`), lưu ở
    `~/.config/personal-assistant/api_key.dev`
  - `API_SERVER_CORS_ORIGINS=https://<NGROK_DOMAIN>` (preview trên iPhone đi qua ngrok)
- Tắt cron của profile dev (hoặc `hermes -p dev pause`) để không có nhắc việc thử chạy thật.

### 3.2 Gateway dev (systemd)

Thêm `infra/systemd/hermes-gateway-dev.service`, chép từ unit hiện tại nhưng
`Environment=HERMES_HOME=%h/.hermes/profiles/dev` (hoặc `ExecStart=... hermes -p dev gateway run`).
Trước khi viết tay, thử `hermes -p dev gateway install` xem Hermes có tự sinh unit riêng cho
profile không — có thì dùng của Hermes.

- **Không** chạy mặc định: chỉ bật khi dev (tiết kiệm RAM).
- `start.sh --dev` và `preview.sh` bật thêm unit này; `start.sh` thường thì không.
- `install-llm.sh`: unit dev cũng `Wants=` llama-server + proxy như gateway chính.

### 3.3 Định tuyến (Caddyfile)

| Lối vào | Hiện tại | Sau khi tách |
|---|---|---|
| `:8700 /api/*` | :8642 | :8642 (giữ nguyên) |
| `:8700 /preview/api/*` | — | **:8643** |
| `:8701 /api/*` | :8642 | **:8643** |

Tách snippet `hermes_api` thành có tham số cổng: `import hermes_api 8642` / `8643`.

### 3.4 App: biết mình đang ở môi trường nào

Hiện app gọi cứng `Uri.base.resolve('/api/')`, nên bản `/preview/` vẫn gọi API chính.

- Thêm `--dart-define=API_BASE=...` (mặc định `/api/`):
  - `preview.sh` build với `API_BASE=/preview/api/` (đã có `ENV=preview` sẵn).
  - `dev.sh --real` giữ `/api/` (vì :8701 đã trỏ sang dev).
- `LocalStore`: tên khoá theo môi trường (`api_key` cho prod, `dev.api_key` cho preview/dev),
  vì trên PC bản chính và `/preview/` **cùng origin nên chung localStorage** — nếu không đổi
  tên khoá, nhập key dev sẽ ghi đè key chính.
- Dải **PREVIEW** đã có; thêm chữ "DEV DATA" cho rõ đang ở dữ liệu nào.

### 3.5 Backup bản chính (làm cùng đợt, vì giờ dữ liệu prod mới thực sự "quý")

- `infra/backup.sh` + `pa-backup.timer` (hằng đêm): `hermes backup` → zip vào
  `~/.local/share/personal-assistant/backups/`, giữ 14 bản gần nhất.
  Kiểm tra `hermes backup` đã snapshot SQLite an toàn khi gateway đang chạy (WAL); nếu không,
  dùng `sqlite3.Connection.backup()` của Python cho `state.db` trước khi nén.
- Tuỳ chọn sau: [Litestream](https://litestream.io) đẩy `state.db` liên tục lên
  Cloudflare R2 / Backblaze B2 (gói miễn phí đủ dùng) — khôi phục tới từng giây,
  có bản sao ngoài máy nếu ổ cứng hỏng.
- Thử khôi phục một lần (`hermes import` vào profile tạm) — backup chưa thử là chưa có backup.

### 3.6 Dữ liệu mẫu cho dev (tuỳ chọn)

`infra/seed-dev.sh`: chép một bản snapshot `state.db` của prod (đọc qua SQLite backup API, không
khoá prod) sang profile dev, khi cần test với lịch sử thật. **Không** chép `memories/`.
Mặc định dev bắt đầu trống.

### 3.7 Đưa thay đổi cấu hình agent từ dev → prod

Dev là nơi thử `SOUL.md` / `config.yaml` / skill. Khi ổn:

1. Ghi phần thay đổi vào `agent/hermes-config.example.yaml` (đã là nơi lưu cấu hình trong repo).
2. Áp vào `~/.hermes/config.yaml` của prod bằng tay (có backup trước) rồi restart gateway.

Về sau có thể viết `infra/promote-config.sh` để diff + áp tự động.

## 4. Giới hạn cần biết

- **LLM dùng chung**: một GPU không chạy nổi hai model 15 GB. Dev và prod chia nhau 2 slot
  của llama-server; khi dev đang chat, prompt cache của prod có thể bị đẩy ra → tin nhắn
  prod kế tiếp chậm hơn vài giây. Chấp nhận được với 1 người dùng; nếu khó chịu thì chỉ bật
  gateway dev lúc đang test.
- **Bản cài Hermes dùng chung**: profile tách dữ liệu, không tách code Hermes. Nâng cấp Hermes
  vẫn ảnh hưởng cả hai → luôn backup trước khi `hermes update`. Muốn thử bản Hermes mới tách
  biệt hẳn thì dùng phương án D lúc đó.
- `./dev.sh` (MOCK) vẫn là lựa chọn nhanh nhất khi chỉ sửa UI, không đụng dữ liệu nào.

## 5. Các bước thực hiện

| # | Việc | File |
|---|---|---|
| 1 | Backup `~/.hermes` hiện tại (`hermes backup`) | — |
| 2 | Tạo profile `dev`, sửa `.env` dev (cổng, key, CORS), tắt cron dev | `~/.hermes/profiles/dev/` |
| 3 | Unit gateway dev, nối vào `start.sh --dev`, `preview.sh`, `install-llm.sh` | `infra/systemd/`, `start.sh`, `preview.sh` |
| 4 | Caddy: `/preview/api` và `:8701` → 8643 | `infra/Caddyfile` |
| 5 | App: `API_BASE` dart-define, khoá localStorage theo môi trường, nhãn DEV DATA | `app/lib/main.dart`, `hermes_client.dart`, `local_store.dart`, `preview.sh` |
| 6 | Backup tự động + thử khôi phục | `infra/backup.sh`, `infra/systemd/pa-backup.*` |
| 7 | Dọn chat test cũ trong prod (`hermes sessions` list/delete), rà `USER.md`/`MEMORY.md` xoá dòng do test sinh ra | — |
| 8 | Cập nhật `infra/README.md` (mục 4b, bảng lối vào) và `ARCHITECTURE.md` | docs |

Bước 1–2 không cần sửa repo, làm được ngay. Bước 3–5 là một PR. Bước 6 có thể là PR riêng.

## 6. Kiểm tra sau khi xong

- Chat ở `:8701` / `/preview/` → **không** xuất hiện trong danh sách hội thoại của bản chính, và ngược lại.
- Nói "nhớ giúp tôi X" ở dev → `~/.hermes/memories/USER.md` của prod không đổi.
- Trên PC, mở bản chính rồi `/preview/`: mỗi bên giữ key riêng, không ghi đè nhau.
- Tắt gateway dev → bản chính vẫn chạy bình thường.
- `pa-backup` chạy xong có file zip mới; khôi phục thử vào profile tạm thấy đủ hội thoại.
