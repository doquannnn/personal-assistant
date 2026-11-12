# infra — Đưa Personal Assistant lên iPhone (PWA) qua ngrok

Máy Linux này làm server. Không cần Tailscale, không cần mua tên miền:
ngrok cấp miễn phí một **static domain** `*.ngrok-free.app` hoặc `*.ngrok-free.dev` có HTTPS sẵn,
truy cập được từ mọi nơi.

```
iPhone (Safari / PWA)
   │  https://<tên>.ngrok-free.app
   ▼
ngrok cloud ──tunnel──► pa-tunnel.service (ngrok agent)
                              │
                              ▼
                   pa-web.service — Caddy 127.0.0.1:8700
                     ├─ /api/*  → Hermes API server 127.0.0.1:8642 (SSE, không buffer)
                     └─ /*      → app/build/web (Flutter web, fallback /index.html)
```

App web và API **cùng origin** (`/api/...`), nhưng trình duyệt vẫn gửi header `Origin`, nên domain ngrok phải nằm trong `API_SERVER_CORS_ORIGINS` của Hermes (xem bước 1).
Cổng 8080 đã bị LLM proxy dùng (llama-server ở 8090), nên Caddy dùng **8700**.

| File | Vai trò |
|---|---|
| `Caddyfile` | Serve `app/build/web` + proxy `/api/*` → `:8642` |
| `systemd/pa-web.service` | User service chạy Caddy |
| `systemd/pa-tunnel.service` | User service chạy `ngrok http --url=$NGROK_DOMAIN 127.0.0.1:8700` |
| `install.sh` | Tải caddy + ngrok (binary tĩnh, vào `~/.local/bin`, không cần sudo), cài unit, bật linger, enable service (chạy lại thoải mái) |
| `autodeploy.sh` + `systemd/pa-deploy.{service,timer}` | Mỗi 2 phút kiểm tra `origin/main`; có commit mới → checkout vào thư mục deploy, build, đổi bản phục vụ |
| `deploy.sh` | Deploy ngay, không chờ timer |
| `../preview.sh` | Build bản thử từ thư mục đang code ra `/preview/` (mục 4b) |

Cấu hình riêng của máy (không commit) nằm ở `~/.config/personal-assistant/`:
`web.env` (`PA_REPO=...`, install.sh tự ghi) và `tunnel.env` (`NGROK_DOMAIN=...`, bạn điền).

## 1. Bật API server của Hermes

(Trên máy này đã bật sẵn; key lưu ở `~/.config/personal-assistant/api_key`.)

Trong `~/.hermes/.env` cần có (sinh key bằng `openssl rand -hex 32`):

```
API_SERVER_ENABLED=true
API_SERVER_KEY=<chuỗi bí mật dài>
# Bắt buộc: Hermes trả 403 cho request từ trình duyệt có Origin không nằm trong danh sách này.
API_SERVER_CORS_ORIGINS=https://<tên>.ngrok-free.dev
```

Khởi động lại Hermes rồi kiểm tra:

```bash
curl -s http://127.0.0.1:8642/health
curl -s -H "Authorization: Bearer $(cat ~/.config/personal-assistant/api_key)" http://127.0.0.1:8642/v1/models
```
Vì app ra Internet qua ngrok, **`API_SERVER_KEY` là lớp bảo vệ duy nhất** của agent —
dùng key dài, ngẫu nhiên, đừng chia sẻ.

## 2. Đăng ký ngrok, lấy authtoken + static domain

1. Đăng ký miễn phí tại <https://dashboard.ngrok.com/signup>.
2. Lấy authtoken: <https://dashboard.ngrok.com/get-started/your-authtoken>.
3. Lấy static domain miễn phí (mỗi tài khoản free có 1): <https://dashboard.ngrok.com/domains>
   → dạng `ten-gi-do.ngrok-free.app`.

## 3. Cài đặt

Chạy từ bất kỳ bản checkout nào của repo (bản được phục vụ là thư mục deploy riêng, xem mục 4):

```bash
./infra/install.sh
```

Script **không cần sudo**:
- tải `caddy` (GitHub release chính thức, có kiểm tra SHA-512) và `ngrok` (bản v3 stable
  chính thức) vào `~/.local/bin` — muốn cập nhật thì chạy `UPGRADE=1 ./infra/install.sh`;
- copy unit vào `~/.config/systemd/user`;
- bật `loginctl enable-linger` (service chạy cả khi chưa đăng nhập, tự lên sau reboot).
  Nếu máy không cho bật linger không cần sudo, script in lệnh `sudo loginctl enable-linger $USER`
  để bạn tự chạy;
- enable + start `pa-web`.

Script **không** tự đụng tới authtoken. Bạn tự làm:

```bash
ngrok config add-authtoken <AUTHTOKEN>
```

Rồi điền domain vào `~/.config/personal-assistant/tunnel.env`:

```
NGROK_DOMAIN=ten-gi-do.ngrok-free.app
```

Chạy lại `./infra/install.sh` — lần này `pa-tunnel` sẽ được enable và chạy.

## 4. Deploy — tự động khi merge vào `main`

Bản được phục vụ nằm ở `~/.local/share/personal-assistant/deploy`: một git worktree
riêng (detached HEAD), **tách khỏi bản checkout bạn đang code**. `pa-deploy.timer` cứ
2 phút chạy `git fetch origin main`; khi `main` có commit mới (ví dụ vừa merge PR trên
GitHub) nó checkout commit đó, `flutter build web --release` ra thư mục tạm rồi đổi
sang bản mới. Nếu `Caddyfile` đổi thì reload `pa-web`. iPhone nhận bản mới ở lần mở kế tiếp.

- Chỉ đi tới: nếu `origin/main` chưa chứa bản đang chạy (PR chưa merge, hoặc main bị
  force-push) thì giữ nguyên bản hiện tại. Ép deploy `origin/main`: `FORCE=1 ./infra/deploy.sh`.
- Deploy ngay không chờ timer: `./infra/deploy.sh`.
- Xem log: `journalctl --user -u pa-deploy -f`.
- Chỉ merge vào `main` **và push lên GitHub** mới được deploy (timer đọc `origin/main`).
- Thay đổi file unit systemd thì cần chạy lại `./infra/install.sh`.

`index.html`, `flutter_service_worker.js`, `flutter_bootstrap.js`, `manifest.json` được
trả về với `Cache-Control: no-cache` nên không bị cache bản cũ.

## 4b. Test trước khi merge (preview)

Không cần commit/push để thử trên PC và iPhone. Bản preview build thẳng từ thư mục
đang code (kể cả thay đổi chưa commit) và chạy song song với bản chính.

**Dữ liệu tách riêng:** preview và `./dev.sh --real` nói chuyện với Hermes **profile `dev`**
(`~/.hermes/profiles/dev`: `state.db`, `memories/`, `SOUL.md`, `config.yaml`, cron riêng), không
đụng lịch sử hay bộ nhớ của bản chính. Gateway Hermes chạy dạng multiplex: vẫn một tiến trình
`:8642`, profile dev nằm ở `/p/dev/...`, xác thực bằng `API_SERVER_KEY` trong
`~/.hermes/profiles/dev/.env`. Key này đang **đặt trùng** key bản chính cho tiện nhập trên iPhone
(`~/.config/personal-assistant/api_key.dev` cũng là giá trị đó); dữ liệu vẫn tách vì chính
đường dẫn (`/preview/api`, `:8701`) quyết định profile. Muốn tách key thì đổi giá trị trong
`.env` của dev và file `api_key.dev`.

| Ở đâu | URL | Lệnh |
|---|---|---|
| PC, hot reload + Hermes dev | `http://127.0.0.1:8701` | `./dev.sh --real` (hoặc `./start.sh --dev`) |
| PC, chỉ UI (client giả lập) | `http://localhost:8765` | `./dev.sh` |
| iPhone / PC, bản release | `https://<domain>/preview/` · `http://127.0.0.1:8700/preview/` | `./preview.sh` (`--watch` để tự build lại) |

Quy trình:

1. Tạo nhánh `feat/...`, sửa code.
2. PC: `./dev.sh --real`, sửa → `r` (hot reload) / `R` (hot restart).
3. iPhone: `./preview.sh` (~30–60 s), mở icon **Assistant Preview**. Sửa tiếp → chạy lại,
   không cần commit. Lần đầu: Safari → `https://<domain>/preview/` → Thêm vào MH chính.
4. Ổn rồi mới commit, mở PR, **squash merge** → timer deploy lên bản chính.

Ghi chú:
- Bản build preview nằm ở `~/.local/share/personal-assistant/preview/web` (build với
  `--base-href /preview/`), góc phải trên có dải **PREVIEW**.
- Preview và dev hỏi key một lần riêng (app lưu dưới tên `dev.api_key`); nhập cùng key với bản chính.
- Dev bắt đầu trống (không có lịch sử, bộ nhớ). Sửa `SOUL.md` / `config.yaml` của dev
  (`~/.hermes/profiles/dev/`) để thử cấu hình agent; ổn rồi mới chép sang `~/.hermes/`.
  Profile được tạo bằng `hermes profile create dev --clone` (chép config, SOUL, skills;
  không chép lịch sử, bộ nhớ, Telegram).
- Model LLM dùng chung một GPU (1 slot). Prompt của dev và bản chính khác nhau ngay đầu, nên
  `--cache-ram 2048` (infra/llama-server.sh) giữ trong RAM bản đệm của cả hai: đổi qua lại ~1s
  thay vì ~12s đọc lại ~5.800 token (đo 2026-11-11; với 1024 MiB chỉ vừa một bản). Chỉ tin
  đầu tiên của mỗi profile sau khi khởi động lại llama-server mới mất ~12s.
- `/preview/api` gọi từ `http://127.0.0.1:8700` trên PC bị Hermes trả 403 khi POST (Origin
  không nằm trong `API_SERVER_CORS_ORIGINS`) — giống bản chính. Trên PC dùng `:8701` hoặc
  domain ngrok.
- Site `:8701` chỉ nghe `127.0.0.1` và bỏ header `Origin` khi proxy `/api`, nên không cần
  thêm nó vào `API_SERVER_CORS_ORIGINS`.
- Route `/preview/` và site `:8701` nằm trong `Caddyfile` của thư mục deploy, nên chỉ có hiệu
  lực sau khi thay đổi Caddyfile được merge vào `main` (autodeploy tự reload `pa-web`).
- Route `/preview/api` và `:8701` → profile dev cũng nằm trong `Caddyfile`: trước khi merge,
  preview cũ vẫn gọi bản chính.
- Nâng cấp Hermes (`hermes update`) vẫn ảnh hưởng cả hai profile vì dùng chung một bản cài:
  chạy `./infra/backup.sh` trước.

## 4c. Backup dữ liệu

`infra/backup.sh` gọi `hermes backup` (chụp `*.db` bằng `sqlite3.backup()`, chạy được khi
gateway đang chạy), rồi mở thử zip và `state.db` để chắc backup dùng được. Kết quả ở
`~/.local/share/personal-assistant/backups/` (quyền 700, vì zip chứa `.env`), giữ 14 bản.

- Tự động: `pa-backup.timer` lúc 03:30 mỗi ngày (máy tắt thì chạy bù khi bật lại), được
  `./infra/install.sh` cài và bật. Chạy cả khi assistant đang tắt.
- Chạy tay: `./infra/backup.sh` (`KEEP=30` để giữ nhiều hơn).
- Khôi phục: `hermes import <file.zip>`. Thử trước vào thư mục tạm, không đụng `~/.hermes`:
  `HERMES_HOME=$(mktemp -d) hermes import <file.zip> --force`.

## 4d. Canh lỗi (`watch`)

Service `watch` (`infra/pa-watch.py`, chỉ stdlib) coi mọi câu hỏi không được trả lời là một crash,
và báo về Telegram (chat DM mà Hermes đang dùng; gửi thẳng tới Bot API nên vẫn báo được khi
Hermes chết):

- **Lỗi Dart trong app**: `CrashReporter` (`app/lib/data/crash_reporter.dart`) bắt
  `FlutterError.onError` + `PlatformDispatcher.onError`, POST `/_report` (Caddy → `watch:8710`,
  Bearer key của profile chính hoặc dev, tối đa 16 KB). Lưu ở `reports.jsonl`; mỗi loại lỗi báo
  một lần mỗi 6 giờ.
- **Canary**: mỗi `PA_WATCH_CANARY_MIN` phút (mặc định 15) gửi một lượt chat vào profile dev qua
  `https://$NGROK_DOMAIN/preview/api/...` (đúng đường iPhone đi), rồi xoá session. Bỏ qua nếu
  có lượt thật trong 2 phút gần đây (llama.cpp chỉ có một slot). Hỏng 2 lần liên tiếp thì báo,
  kèm tầng nào chết (LLM → agent → web → tunnel); báo lại khi chạy lại bình thường.
- **Báo cáo 24 h** lúc `PA_WATCH_DIGEST_AT` (mặc định 07:40), chỉ gửi khi có vấn đề: lượt hỏi
  không được trả lời / `failed_turn` (đọc qua API sessions của cả hai profile), dòng `ERROR` trong
  `~/.hermes/logs/errors.log`, lỗi Dart, tỉ lệ canary và p50/p95.

Dữ liệu ở `~/.local/share/personal-assistant/watch/` (`PA_WATCH_DIR`). `~/.hermes` mount chỉ đọc.

- Xem log: `./dc logs -f watch`.
- Chạy tay: `docker exec personal-assistant-watch-1 python /app/infra/pa-watch.py --once canary`
  (hoặc `--once digest`).
- Tắt gửi Telegram khi thử: `PA_WATCH_DRY=1 ./dc up -d watch`.
- Test: `python3 -m unittest infra/test_pa_watch.py`.

## 5. Cài PWA trên iPhone

1. Mở **Safari** (bắt buộc Safari) → vào `https://<tên>.ngrok-free.app`.
2. ngrok bản free hiện một trang cảnh báo trước lần truy cập đầu → bấm **Visit Site**.
3. Bấm nút **Chia sẻ** (ô vuông có mũi tên lên) → **Thêm vào MH chính**
   (*Add to Home Screen*) → **Thêm**.
4. Mở app từ biểu tượng trên màn hình chính. App chạy độc lập với Safari nên có thể
   hiện lại trang cảnh báo của ngrok một lần nữa → bấm **Visit Site** lần nữa.
5. Nhập **API key** (giá trị `API_SERVER_KEY` ở bước 1, xem bằng `cat ~/.config/personal-assistant/api_key`) khi app hỏi.

Trang cảnh báo của ngrok có thể xuất hiện lại sau một thời gian (cookie hết hạn);
chỉ cần bấm **Visit Site**.

## LLM cục bộ: tốc độ phản hồi và mức suy nghĩ

```
Hermes ──► 127.0.0.1:8080  pa-llm-proxy  (infra/llm-proxy.py)
                 │  effort → thinking bật/tắt + thinking_budget_tokens, gắn giờ hiện tại
                 ▼
           127.0.0.1:8090  llama-server  (infra/llama-server.sh, 2 slot chung 1 KV cache)
```

Ba unit đi theo `hermes-gateway` (start/stop/restart cùng nó), cài bằng `./infra/install-llm.sh`:

| Unit | Việc |
|---|---|
| `llama-server.service` | Model, cổng nội bộ 8090 |
| `pa-llm-proxy.service` | Đổi mức suy nghĩ của app thành thứ model hiểu; log mỗi request (`journalctl --user -u pa-llm-proxy -f`) |
| `pa-llm-warmup.service` | Sau khi Hermes khởi động, gửi một lượt chat giả để nạp sẵn system prompt + tool vào cache. Không có bước này, tin nhắn đầu tiên tốn 13–25s chỉ để đọc prompt |

Mức suy nghĩ (nút trong app → `model_options.reasoning` → proxy):

| App | effort | Proxy |
|---|---|---|
| Tắt | `none` | không suy nghĩ |
| Tự động (mặc định) | `minimal` | câu đơn giản: không suy nghĩ; câu vừa: ≤128 token; câu khó: ≤1024 token |
| Thấp / Vừa | `low` / `medium` | ≤48 / ≤512 token suy nghĩ |
| Cao | `high` | không giới hạn |

Gemma 4 chạy với bản template riêng `infra/chat-templates/gemma-4.jinja` (`llama-server.sh` tự nạp,
`CHAT_TEMPLATE=none` để dùng template gốc). Proxy gửi kèm `chat_template_kwargs.pa_thinking`:

- `off`: prompt kết thúc bằng kênh suy nghĩ rỗng đã đóng, kể cả sau kết quả tool. Template gốc tự
  mở kênh suy nghĩ sau tool nên budget 0 không có tác dụng (đo được 900–2.400 ký tự suy nghĩ,
  10–40s mỗi vòng tool); còn ép đóng budget 0 thì thỉnh thoảng llama.cpp nuốt mất câu trả lời
  (Hermes báo "Empty response" rồi thử lại sau 5–25s). Đo lại 2026-11-11: 0/12 lượt rỗng,
  0 ký tự suy nghĩ sau tool.
- `budget`: sau tool để model tự mở kênh, nhờ đó `thinking_budget_tokens` mới đếm được.

Mỗi dòng log của proxy có thêm `out=content:N reasoning:N tools:N finish=…`. Gỡ lỗi sâu hơn:
chạy thêm một proxy với `PA_PROXY_PORT=8089 PA_PROXY_TRACE=<thư mục>` (lưu nguyên request +
stream) rồi trỏ profile dev vào đó (`hermes -p dev config set model.provider custom`,
`model.base_url http://127.0.0.1:8089/v1`; nhớ trả lại sau).

Ngân sách chỉnh qua biến môi trường của `pa-llm-proxy` (`PA_THINK_LOW`, `PA_THINK_MEDIUM`,
`PA_THINK_AUTO_MODERATE`, `PA_THINK_AUTO_COMPLEX`). Bộ phân loại "câu khó" là heuristic
trong `classify()` (từ khoá, phép tính, độ dài). Đo lại: `bench/latency.py`.

## Vận hành

Các dịch vụ **không tự chạy lúc boot**; bật/tắt cả cụm bằng script ở gốc repo:

```bash
./start.sh          # container: llm + agent + llm-proxy + web (+ tunnel) và pa-deploy.timer
                    # Ctrl+C -> docker compose down tất cả
./start.sh --dev    # thêm Flutter dev server trong container, http://127.0.0.1:8701
./start.sh --build  # build lại image trước khi bật
```

Từ 2026-11 mọi dịch vụ chạy trong Docker (`compose.yaml`, gọi qua `./dc` để nạp `versions.env`).
Cần Docker Engine + Compose và user thuộc nhóm `docker`. Dữ liệu vẫn ở `~/.hermes`, secrets ở
`~/.config/personal-assistant` và `~/.config/ngrok`; image không chứa gì trong số đó.

| Container | Image | Cổng (chỉ `127.0.0.1`) |
|---|---|---|
| `llm` | `pa-llm` (llama.cpp Vulkan, GPU qua `/dev/dri`) | 8090 |
| `agent` | `nousresearch/hermes-agent` | 8642 |
| `llm-proxy` | `pa-python` (chung network namespace với `agent`) | 8080 |
| `web` | `pa-web` (Caddy + bản web release) | 8700, 8701 |
| `tunnel` | `ngrok/ngrok` | — |

- **Một lần khi chuyển sang container**: xoá dòng `API_SERVER_HOST` trong `~/.hermes/.env`
  (`start.sh` sẽ nhắc). Hermes ưu tiên `.env` hơn biến môi trường của container, nên để
  `127.0.0.1` ở đó thì `web` không gọi được `agent`.
- Auto-deploy (mục 4) giờ build image `pa-web` từ `origin/main` rồi thay container `web`.
- Quay về bản systemd cũ: `infra/start-systemd.sh` (không chạy cùng lúc với `./start.sh`). Lưu ý
  bản cũ phục vụ `app/build/web` trong thư mục deploy, thứ mà auto-deploy mới không còn build.
- Mục 3, 4 bên trên mô tả cài đặt theo systemd; các unit `pa-web`, `pa-tunnel`, `llama-server`,
  `pa-llm-proxy`, `pa-llm-warmup` chỉ còn dùng cho bản cũ. `pa-deploy.timer`, `pa-backup.timer` vẫn dùng.

```bash
./dc ps                      # trạng thái
./dc logs -f web agent       # log
./dc restart llm-proxy       # khởi động lại một service
./infra/docker-llm-trial.sh  # (bản systemd) đo llama-server trong container so với trên máy
```

- Kiểm tra local: `curl -I http://127.0.0.1:8700/` và `curl http://127.0.0.1:8700/api/health`.
- Client web gửi kèm header `ngrok-skip-browser-warning: 1` cho mọi request API, để fetch/SSE
  không bao giờ nhận nhầm trang cảnh báo HTML của ngrok.
- URL công khai/tunnel đang chạy: <https://dashboard.ngrok.com/endpoints>.
- Gỡ bản systemd cũ: `systemctl --user disable --now pa-web pa-tunnel`, xoá hai file trong `~/.config/systemd/user/`
  và `~/.local/bin/{caddy,ngrok}`.
