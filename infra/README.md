# infra — Đưa Personal Assistant lên iPhone (PWA) qua ngrok

Máy Linux này làm server. Không cần Tailscale, không cần mua tên miền:
ngrok cấp miễn phí một **static domain** `*.ngrok-free.app` hoặc `*.ngrok-free.dev` có HTTPS sẵn,
truy cập được từ mọi nơi. Mọi dịch vụ chạy trong Docker (`../compose.yaml`, gọi qua `../dc`).
Chỉ có **một bản**: `main` trên GitHub, tự deploy lên app chính.

```
iPhone (Safari / PWA)
   │  https://<tên>.ngrok-free.app
   ▼
ngrok cloud ──tunnel──► tunnel (ngrok agent)
                              │
                              ▼
                   web — Caddy :8700
                     ├─ /api/*            → agent (Hermes :8642, SSE, không buffer)
                     ├─ /_report, /_ctx/* → watch (:8710)
                     └─ /*                → bản web release trong image (fallback /index.html)
```

App web và API **cùng origin** (`/api/...`), nhưng trình duyệt vẫn gửi header `Origin`, nên domain
ngrok **và** `http://127.0.0.1:8700` (mở trên máy / qua đường hầm SSH) phải nằm trong
`API_SERVER_CORS_ORIGINS` của Hermes (xem bước 1). Thiếu origin nào thì từ đó vẫn xem được danh sách
chat (GET) nhưng gửi tin (POST) bị 403 → app báo "Không kết nối được tới trợ lý".

| File | Vai trò |
|---|---|
| `Caddyfile` | Serve bản web + proxy `/api/*` → agent, `/_report`, `/_ctx/*` → watch |
| `install.sh` | Tạo thư mục deploy, file env, cài `pa-deploy` + `pa-backup` + `pa-heal` + `pa-boot-down`, bật linger (chạy lại thoải mái) |
| `autodeploy.sh` + `systemd/pa-deploy.{service,timer}` | Mỗi 2 phút kiểm tra `origin/main`; có commit mới → build image `pa-web`, thay container `web` |
| `deploy.sh` | Deploy ngay, không chờ timer |
| `backup.sh` + `systemd/pa-backup.{service,timer}` | Backup `~/.hermes` + snapshot mem0 (qdrant) hằng ngày |
| `pa-heal.py` + `systemd/pa-heal.{service,timer}` | Mỗi phút: agent bị tạo lại riêng mà `llm-proxy`/`mcp` còn bám namespace của agent cũ → tạo lại chúng. Chạy cả khi không có terminal `start.sh`; agent tắt hoặc `start.sh` đang chạy thì không làm gì. Log: `journalctl --user -u pa-heal` |
| `boot-down.sh` + `systemd/pa-boot-down.service` | Lúc máy khởi động: Docker tự bật lại container `unless-stopped` chưa được `down` (tắt máy khi `start.sh` còn chạy thì `down` lúc dọn dẹp thường hỏng vì Docker dừng trước) → gỡ cả stack, chỉ `./start.sh` mới bật ứng dụng. `start.sh` đang chạy thì không làm gì. Log: `journalctl --user -u pa-boot-down` |
| `systemd/pa-simlife*.{service,timer}` | Người dùng mô phỏng mỗi đêm và báo cáo 7h30, cài bằng `bench/simlife/install.sh` (xem `bench/simlife/README.md`) |
| `mem0.sh`, `mem0/patch-queue.py`, `mem0/patch-instructions.py`, `mem0/instructions.txt` | Cài plugin bộ nhớ dài hạn mem0 vào `~/.hermes` (start.sh gọi mỗi lần bật), vá để không bỏ lượt và để chỉ lưu sự thật về người dùng — mục 4d |
| `memkeep/` | Màn hình Ký ức (API `/_memories`) và job dọn ký ức chỉ đề xuất — mục 4f |
| `searxng/settings.yml` | Cấu hình SearXNG: bật `format=json`, tắt limiter / autocomplete / image proxy |
| `llama-server.sh`, `llm-proxy.py`, `llm-warmup.py`, `pa-watch.py` | Chạy trong container `llm`, `llm-proxy`, `llm-warmup`, `watch` |

Cấu hình riêng của máy (không commit) nằm ở `~/.config/personal-assistant/`:
`api_key`, `web.env` (`PA_REPO=...`, install.sh tự ghi), `tunnel.env` (`NGROK_DOMAIN=...`, bạn điền) và
`searxng.env` (`SEARXNG_SECRET=...`, `./dc` tự sinh lần đầu, quyền 600).
`google/` (`credentials.json` + `token.json` của Google: Tasks, Gmail, Calendar; quyền 600, mục 4e).
`research.env` (`BRAVE_API_KEY=...`, tuỳ chọn, tự tạo, quyền 600): có thì tool tra cứu tìm bằng Brave Search
API, chỉ gọi SearXNG khi Brave từ chối hoặc hết hạn mức (2.000 truy vấn/tháng ở gói miễn phí); không có thì chỉ
dùng SearXNG. `PA_SEARCH=merge ./dc up -d mcp` để hỏi cả hai mỗi truy vấn. Container `searxng` (profile
`searxng`) chỉ được `start.sh` bật khi không có khoá Brave, khi `PA_SEARCH=merge` hoặc `PA_SEARXNG_FALLBACK=1`;
có khoá mà không bật thì Brave hết hạn mức là tra cứu web báo lỗi.

## 1. Bật API server của Hermes

(Trên máy này đã bật sẵn; key lưu ở `~/.config/personal-assistant/api_key`.)

Trong `~/.hermes/.env` cần có (sinh key bằng `openssl rand -hex 32`):

```
API_SERVER_ENABLED=true
API_SERVER_KEY=<chuỗi bí mật dài>
# Bắt buộc: Hermes trả 403 cho request từ trình duyệt có Origin không nằm trong danh sách này.
API_SERVER_CORS_ORIGINS=https://<tên>.ngrok-free.dev,http://127.0.0.1:8700,http://localhost:8700
```

**Không** để dòng `API_SERVER_HOST` trong `.env` (`start.sh` sẽ nhắc): Hermes ưu tiên `.env` hơn
biến môi trường của container, để `127.0.0.1` ở đó thì `web` không gọi được `agent`.

Vì app ra Internet qua ngrok, **`API_SERVER_KEY` là lớp bảo vệ duy nhất** của agent —
dùng key dài, ngẫu nhiên, đừng chia sẻ.

## 2. ngrok: authtoken + static domain

1. Đăng ký miễn phí tại <https://dashboard.ngrok.com/signup>.
2. Lấy authtoken: <https://dashboard.ngrok.com/get-started/your-authtoken>, ghi vào
   `~/.config/ngrok/ngrok.yml` (container `tunnel` mount file này chỉ đọc).
3. Lấy static domain miễn phí: <https://dashboard.ngrok.com/domains>, điền vào
   `~/.config/personal-assistant/tunnel.env`: `NGROK_DOMAIN=ten-gi-do.ngrok-free.app`.

Thiếu một trong hai thì `./start.sh` chạy không có tunnel (chỉ dùng được trên máy).

## 3. Cài đặt

```bash
./infra/install.sh
```

Không cần sudo: tạo thư mục deploy (mục 4), `web.env`, `tunnel.env`, copy unit `pa-deploy` +
`pa-backup` vào `~/.config/systemd/user`, bật `loginctl enable-linger` (nếu máy không cho thì in
lệnh `sudo loginctl enable-linger $USER`), bật `pa-backup.timer`. Đổi file unit thì chạy lại.

## 4. Deploy — tự động khi merge vào `main`

Quy trình: nhánh ngắn → commit → push → PR → **squash merge** → timer deploy → thử ngay trên app
chính (iPhone nhận bản mới ở lần mở kế tiếp). Có lỗi thì sửa, commit, merge tiếp. Không có bản
dev/preview riêng.

Bản được phục vụ build từ `~/.local/share/personal-assistant/deploy`: một git worktree riêng
(detached HEAD), **tách khỏi bản checkout đang code**. `pa-deploy.timer` (bật cùng `./start.sh`)
cứ 2 phút `git fetch origin main`; có commit mới thì checkout, `./dc build web` (Flutter build trong
container, Caddyfile đi kèm image) rồi `./dc up -d --no-deps web` (gián đoạn 1–2 giây).

- Chỉ đi tới: nếu `origin/main` chưa chứa bản đang chạy (main bị force-push) thì giữ nguyên.
  Ép deploy: `FORCE=1 ./infra/deploy.sh`.
- Deploy ngay không chờ timer: `./infra/deploy.sh`. Log: `journalctl --user -u pa-deploy -f`.
- `index.html`, `flutter_service_worker.js`, `flutter_bootstrap.js`, `manifest.json`, `main.dart.js`
  trả về với `Cache-Control: no-cache`; `main.dart.js` còn được gắn `?v=<hash>` mỗi bản build.

## 4b. Backup dữ liệu

`infra/backup.sh` gọi `hermes backup` (chụp `*.db` bằng `sqlite3.backup()`, chạy được khi
gateway đang chạy), rồi mở thử zip và `state.db` để chắc backup dùng được. Kết quả ở
`~/.local/share/personal-assistant/backups/` (quyền 700, vì zip chứa `.env`), giữ 14 bản.

- Tự động: `pa-backup.timer` lúc 03:30 mỗi ngày (máy tắt thì chạy bù khi bật lại). Chạy cả khi
  assistant đang tắt.
- Chạy tay: `./infra/backup.sh` (`KEEP=30` để giữ nhiều hơn).
- Khôi phục: `hermes import <file.zip>`. Thử trước vào thư mục tạm, không đụng `~/.hermes`:
  `HERMES_HOME=$(mktemp -d) hermes import <file.zip> --force`.
- mem0 (qdrant) nằm ngoài `~/.hermes`: cùng lần chạy, `backup.sh` chụp snapshot collection `hermes`
  thành `mem0-hermes-<giờ>.snapshot` cạnh file zip (stack phải đang chạy, không thì bỏ qua). Khôi
  phục: chép file vào `~/.local/share/personal-assistant/mem0/qdrant/snapshots/`, rồi trong agent
  `PUT http://qdrant:6333/collections/hermes/snapshots/recover` với
  `{"location": "file:///qdrant/snapshots/<file>"}`.

## 4d. Bộ nhớ dài hạn mem0

Chạy kèm bộ nhớ có sẵn của Hermes (USER.md / MEMORY.md vẫn bật, SOUL.md không đổi). Mỗi lượt chat
plugin mem0 (trong `agent`) tách sự thật bằng Gemma, lưu vector vào `qdrant`. Lượt sau nó tìm
lại những sự thật liên quan và chèn vào tin nhắn trong `<memory-context>`. Đo ở
`bench/RESULTS.md` (bộ khó: mem0 36/36 khi chưa có luật "chỉ lưu sự thật về người dùng", 69/72 khi có; chỉ bộ nhớ có sẵn
20/36; câu hỏi ~3 s).

- `start.sh` gọi `infra/mem0.sh` trước khi bật agent: `hermes plugins install mem0` (bản
  `HERMES_MEM0_PLUGIN`), vá `sync_turn` (`mem0/patch-queue.py`: hàng đợi; bản gốc bỏ luôn lượt nào
  đến khi lượt trước còn chạy quá 5 s), thêm `qdrant-client` vào `pyproject.toml` của
  plugin (Hermes dựng venv của plugin từ đó), ghi `~/.hermes/mem0.json` nếu chưa có, đặt
  `memory.provider: mem0` nếu đang trống, trỏ `oss.embedder` về service `embed`, tạo/tải file model
  `MEM0_EMBED_MODEL`. Chạy lại không đổi gì.
- LLM của mem0 gọi `http://127.0.0.1:8080/bg/v1`: llm-proxy tắt suy nghĩ và giữ request tới khi
  không còn chat nào chạy và chat cuối xong ≥ `PA_BG_IDLE` (20 s; tối đa `PA_BG_MAX_WAIT`, 300 s),
  mỗi lần chỉ một request (mỗi hội thoại có worker mem0 riêng). `mem0.sh` nâng timeout client
  LLM của plugin từ 120 s lên 900 s, không thì request bị giữ lâu hết giờ và mất lượt.
  Một slot llama: tách sự thật giữa cuộc chat sẽ bắt người dùng chờ và đẩy prompt cache ra.
  Log: dòng `bg    effort=none -> off … held=…s` trong `./dc logs llm-proxy`.
- **Chỉ lưu sự thật về người dùng.** Plugin gửi cả câu trả lời của trợ lý cho mem0, và prompt tách
  sự thật của mem0 (mem0ai 2.2.1) bảo lưu cả "information researched": thông số, giá, tin tức tra
  được bị lưu lại, lượt sau agent thấy ký ức đó và trả lời luôn bằng số liệu cũ, không gọi
  `search_web`. Sửa bằng khoá `custom_instructions` của mem0 (được nối vào prompt tách, ưu tiên cao
  nhất): luật nằm ở `infra/mem0/instructions.txt`, `mem0.sh` chép vào `oss.custom_instructions`
  trong `~/.hermes/mem0.json` (khoá duy nhất script ghi đè ở file này; sửa luật thì sửa file trong
  repo, file rỗng = bỏ luật), và `mem0/patch-instructions.py` vá `_backend.py` của plugin để khoá
  đó tới được mem0 (bản gốc chỉ truyền `vector_store` / `llm` / `embedder`). Đang chạy mà đổi luật:
  `infra/mem0.sh` rồi `./dc restart agent`. Không chọn cách bỏ hẳn câu trả lời của trợ lý trong
  `sync_turn`: plugin không biết lượt nào là tra cứu, và mem0 cần câu của trợ lý để hiểu những câu
  như "ừ đúng rồi". Đo: `bench/RESULTS-web-research.md` mục 12. Bộ khó về ký ức với luật này:
  69/72 máy chấm (71/72 chấm tay), 0 ký ức rác (`bench/RESULTS.md`, mục cuối).
- `classify()` của AUTO bỏ qua khối `<memory-context>`, không thì mọi câu thành "complex" (~19 s).
- Embedding: service `embed` = llama-server thứ hai (image `pa-llm`, `--embedding --device none`) chạy
  `bge-m3` Q8_0 (1024 chiều, đa ngôn ngữ) trên CPU, không cấp GPU; mem0 gọi `http://embed:8091/v1/embeddings`.
  Dữ liệu: `~/.local/share/personal-assistant/mem0/{qdrant,models}`. Trước 16/11 là Ollama (bản F16):
  ~0,9-1,3 GiB RAM, image 8,5 GB; nay ~0,15-0,4 GiB, vector lệch cosine >= 0,999 nên ký ức cũ dùng tiếp.
  Thư mục `mem0/ollama` cũ đã xoá (2026-11-17); image `ollama/ollama` chỉ còn cho `bench/memprov`.
- Không dùng `mem0ai[nlp]` (spaCy/BM25): model spaCy tiếng Anh đọc sai tiếng Việt, bench 34/36.
- Chỉ chạy được trong container: `mem0.json` gọi `qdrant` / `embed` theo tên trong mạng compose.
- Tắt: `PA_MEM0=0 ./start.sh` chỉ bỏ bước cài. Tắt hẳn: `memory.provider: ''` trong
  `~/.hermes/config.yaml` rồi `./dc up -d agent llm-proxy mcp`.
- Xem kho: `./dc exec -T agent /opt/hermes/.venv/bin/python -c "import urllib.request as u;
  print(u.urlopen('http://qdrant:6333/collections/hermes').read())"`.
- Biết trước: mem0 chỉ cộng dồn (giữ cả giá trị cũ lẫn mới, model tự chọn cái mới). Luật trên là
  lời dặn cho Gemma chứ không phải bộ lọc cứng: thỉnh thoảng vẫn có thể lọt một ký ức không phải
  về người dùng. Ký ức đã lưu từ trước khi có luật không tự mất (xoá bằng tool `mem0_delete` hoặc
  API của qdrant).
- Bench chat với stack chính (`bench/app_*_suite.py`) tự xoá ký ức mem0 do nó tạo ra
  (`bench/mem0_cleanup.py`); `bench/memprov` dùng qdrant riêng, không đụng kho thật.

## 4f. Quản lý và dọn ký ức (`memkeep`)

Service `memkeep` (`infra/memkeep/`, chỉ stdlib, không publish cổng) phục vụ màn hình Ký ức của app qua
`/_memories` (Caddy chuyển vào, tự kiểm Bearer `API_SERVER_KEY`). Dữ liệu ở `~/.hermes/pa-memory/`:
`memkeep.db` (thùng rác, hàng chờ duyệt, checkpoint), `journal.jsonl` (chỉ id và số đếm), `spool/`.

- **Xoá mềm:** bản đầy đủ (id, payload, vector) vào thùng rác rồi mới xoá khỏi qdrant. Khôi phục ghi lại đúng
  id và vector. Quá 30 ngày thì xoá hẳn, chỉ giữ hash để nhận ra ký ức bị học lại. Nội dung cũ vẫn có thể còn trong
  lịch sử chat, `~/.hermes/.mem0/history.db` và các bản backup.
- **Op có nhật ký:** kế hoạch ghi vào SQLite trước, rồi ghi qdrant theo thứ tự thêm trước, xoá sau. Tắt máy giữa
  chừng thì lần sau chạy tiếp; ký ức đã đổi trong lúc đó thì huỷ op.
- **Lần đổi dữ liệu đầu tiên:** chụp snapshot `hermes`, khôi phục sang collection `memkeep_restore_check`, so từng
  điểm rồi xoá collection thử. Không đạt thì API trả 503 và không đổi gì.
- **Job quét:** khi chat rảnh ≥ 90 s (`GET llm-proxy /_idle`) và đã quá 24 giờ từ lần quét thành công. Code lọc ứng
  viên, LLM qua `/bg` xét từng nhóm nhỏ, code kiểm tra lại rồi ghi hàng chờ. Checkpoint sau mỗi nhóm. Job không
  có đường ghi vào qdrant.
- **Duyệt:** app gửi `fingerprint` của nội dung đã thấy. Ký ức đổi sau lúc đề xuất thì huỷ đề xuất (409).
- **Học lại:** ký ức tạo sau khi một ký ức giống hệt đã bị xoá sẽ thành đề xuất "Học lại", không tự xoá.
- **Tool của trợ lý:** `mem0/patch-trash.py` vá plugin để `mem0_delete` / `mem0_update` ghi bản sao vào `spool/`
  trước khi đổi; không ghi được thì tool báo lỗi và ký ức giữ nguyên.

```bash
./dc logs -f memkeep                               # log, không chứa nội dung ký ức
python3 infra/memkeep/report.py                    # số liệu theo docs/danh-gia-don-ky-uc.md
bench/memprov/dcb up -d qdrant ollama              # stack thử riêng
python3 bench/memclean/integration.py              # thử xoá mềm, snapshot, hoàn tác gộp trên qdrant thật của bench
python3 bench/memclean/run.py --label <tên>        # chấm job trên bộ thử có đáp án
```

## 4c. Canh lỗi (`watch`)

Service `watch` (`infra/pa-watch.py`, chỉ stdlib) coi mọi câu hỏi không được trả lời là một crash,
và báo về Telegram (chat DM mà Hermes đang dùng; gửi thẳng tới Bot API nên vẫn báo được khi
Hermes chết):

- **Lỗi Dart trong app**: `CrashReporter` (`app/lib/data/crash_reporter.dart`) bắt
  `FlutterError.onError` + `PlatformDispatcher.onError`, POST `/_report` (Caddy → `watch:8710`,
  Bearer key, tối đa 16 KB). Lưu ở `reports.jsonl`; mỗi loại lỗi báo một lần mỗi 6 giờ.
- **Canary**: mỗi `PA_WATCH_CANARY_MIN` phút (mặc định 15) gửi một lượt chat qua
  `https://$NGROK_DOMAIN/api/...` (đúng đường iPhone đi) vào session `pa_canary_<giờ>`, rồi xoá
  session đó. Bỏ qua nếu có lượt thật trong 2 phút gần đây (llama.cpp chỉ có một slot). Hỏng 2
  lần liên tiếp thì báo, kèm tầng nào chết (LLM → agent → web → tunnel); báo lại khi chạy lại.
- **Báo cáo 24 h** lúc `PA_WATCH_DIGEST_AT` (mặc định 07:40), chỉ gửi khi có vấn đề: lượt hỏi
  không được trả lời / `failed_turn`, dòng `ERROR` trong `~/.hermes/logs/errors.log`, lỗi Dart,
  tỉ lệ canary và p50/p95. Lỗi rớt mạng Telegram (DNS/timeout tới `api.telegram.org`) không tính
  là vấn đề nếu sau đó `gateway.log` có `Telegram polling recovered/confirmed healthy`; chỉ ghi
  một dòng "rớt mạng tạm thời".

Dữ liệu ở `~/.local/share/personal-assistant/watch/` (`PA_WATCH_DIR`). `~/.hermes` mount chỉ đọc.

- Xem log: `./dc logs -f watch`.
- Chạy tay: `docker exec personal-assistant-watch-1 python /app/infra/pa-watch.py --once canary`
  (hoặc `--once digest`).
- Tắt gửi Telegram khi thử: `PA_WATCH_DRY=1 ./dc up -d watch`.
- Test: `python3 -m unittest discover -s infra -p 'test_*.py'` và `… -s infra/mem0` (hoặc `./check py`).

## 4e. Google: Tasks, Gmail, Calendar (một lần đăng nhập)

Service `mcp` chạy mọi MCP server của repo trong **một tiến trình** (`mcp_servers/main.py`), mỗi server một
cổng trong network namespace của `agent`, không publish cổng nào:

| Server (Hermes: `mcp_servers.<tên>`, toolset `mcp-<tên>`) | Cổng | Code |
|---|---|---|
| `research`: tra cứu web (`search_web`, `read_page`) | 8720 | `mcp_servers/research/` |
| `gtasks`: Google Tasks, 12 tool (`find-*`, `add-*`, `update-*`, `complete/uncomplete-tasks`, `move-task`, `delete-object`, `get-overview`) | 8730 | `mcp_servers/google/tasks*.py`, `tasks_tools.json` |
| `google`: Gmail + Calendar (`calendar_*`, `gmail_search/read/send/draft`; `to: ["me"]` = chính bạn) | 8740 | `mcp_servers/google/server.py`, `google_api.py` |

Hermes khai báo ở `agent/hermes-config.example.yaml`, luật dùng tool ở `agent/SOUL.md`. Trước 16/11 là ba
container (Google Tasks viết bằng Node, đăng nhập riêng); tên tool, mô tả và schema của `gtasks` giữ nguyên
từng byte (`tasks_tools.json` chép từ server cũ). Google Tasks chỉ lưu **ngày**: giờ và kiểu lặp lại ghi
vào `notes` (`Giờ: 10:00 · Lặp lại: Hằng tuần`).

Không dùng MCP hosted của Google (`gmailmcp.googleapis.com`, `calendarmcp.googleapis.com`): mọi tool trả về "project
must be enrolled in the Google Workspace Developer Preview Program" (đo 2026-11-16), và bản Gmail không gửi được mail.

Kết nối tài khoản Google, làm một lần, khoảng 5 phút. Bước này cần bạn đăng nhập Google Cloud Console nên
phải tự làm:

1. Vào <https://console.cloud.google.com/> và tạo project, vd `personal-mcp`.
2. **APIs & Services → Library**: bật **Google Tasks API**, **Gmail API**, **Google Calendar API**.
3. **Google Auth Platform → Audience**: chọn User type **External**. Ở **Test users**, thêm Gmail của bạn.
4. **Data Access → Add scope**: `tasks`, `gmail.readonly`, `gmail.compose` (nháp + gửi), `calendar.events`,
   `calendar.calendarlist.readonly`.
5. **Clients → Create client**, loại **Desktop app**, rồi **Download JSON**. Lưu thành
   `~/.config/personal-assistant/google/credentials.json` (quyền 600). Đừng dán nội dung vào chat.
6. Chạy `python3 infra/google-auth.py`, mở link in ra **trong trình duyệt trên máy này** (callback về
   `127.0.0.1`), tick đủ mọi quyền rồi đồng ý. Script ghi `~/.config/personal-assistant/google/token.json`
   (quyền 600); server tự đọc lại token khi file đổi, không cần restart.

App Google ở chế độ **Testing** thì refresh token hết hạn sau 7 ngày. Khi đó `./start.sh` cảnh báo và tool
trả lời lỗi đăng nhập: chạy lại bước 6 (một lần cho cả Tasks, Gmail, Calendar). Muốn token dùng lâu dài, bấm
**Publish app** (In production). App cá nhân chưa xác minh chỉ hiện thêm cảnh báo "unverified" lúc đăng nhập.

```bash
python3 infra/google-auth.py --check              # 0 = đã kết nối, 2 = cần đăng nhập (lại) / thiếu quyền, 3 = thiếu credentials.json
./check py                                        # test không cần Google (Google Tasks giả trong RAM: fake_tasks.py)
./dc build mcp && ./dc up -d mcp                  # sửa code xong
./dc logs -f mcp                                  # mỗi lần gọi tool một dòng (cả ba server)
./dc exec -T mcp python /app/mcp_servers/google/tasks_cli.py   # mọi list/task (đọc qua MCP server); --count
PA_GTASKS_MOCK=1 ./start.sh                       # thử khi chưa có tài khoản: Google Tasks giả trong RAM
bench/app_google_tasks_suite.py --mock            # model local tạo list/nhắc nhở từ một export Apple Reminders
```

## 5. Cài PWA trên iPhone

1. Mở **Safari** (bắt buộc Safari) → vào `https://<tên>.ngrok-free.app`.
2. ngrok bản free hiện một trang cảnh báo trước lần truy cập đầu → bấm **Visit Site**.
3. Bấm nút **Chia sẻ** → **Thêm vào MH chính** (*Add to Home Screen*) → **Thêm**.
4. Mở app từ biểu tượng trên màn hình chính (có thể hiện lại cảnh báo ngrok → **Visit Site**).
5. Nhập **API key** (`cat ~/.config/personal-assistant/api_key`) khi app hỏi.

## LLM cục bộ: tốc độ phản hồi và mức suy nghĩ

```
agent (Hermes) ──► :8080  llm-proxy  (infra/llm-proxy.py)
                     │  effort → thinking bật/tắt + thinking_budget_tokens, gắn giờ hiện tại
                     ▼
                  :8090  llm  (llama-server, infra/llama-server.sh)
```

`llm-warmup` chạy một lần sau khi Hermes sẵn sàng: gửi một lượt chat giả để nạp sẵn system prompt +
tool vào cache. Không có bước này, tin nhắn đầu tiên tốn 13–25s chỉ để đọc prompt.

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

Mỗi dòng log của proxy có thêm `out=content:N reasoning:N tools:N finish=…` (`./dc logs -f llm-proxy`).
Gỡ lỗi sâu hơn: `PA_PROXY_TRACE=<thư mục>` lưu nguyên request + stream.

Ngân sách chỉnh qua biến môi trường của `llm-proxy` (`PA_THINK_LOW`, `PA_THINK_MEDIUM`,
`PA_THINK_AUTO_MODERATE`, `PA_THINK_AUTO_COMPLEX`). Bộ phân loại "câu khó" là heuristic
trong `classify()` (từ khoá, phép tính, độ dài), chỉ tính phần người dùng gõ: khối
`<memory-context>` mà Hermes chèn khi có provider bộ nhớ ngoài và dòng giờ bị bỏ qua. Đo lại:
`bench/latency.py`.

## Vận hành

Các dịch vụ **không tự chạy lúc boot**; bật/tắt cả cụm bằng script ở gốc repo:

```bash
./start.sh          # llm + agent + llm-proxy + web + watch (+ tunnel) và pa-deploy.timer
                    # Ctrl+C -> docker compose down tất cả, giải phóng RAM/VRAM
./start.sh --build  # build lại image trước khi bật
./start.sh --logs   # kèm log mọi container
```

Cần Docker Engine + Compose và user thuộc nhóm `docker`. Dữ liệu ở `~/.hermes`, secrets ở
`~/.config/personal-assistant` và `~/.config/ngrok`; image không chứa gì trong số đó.

| Container | Image | Cổng (chỉ `127.0.0.1`) |
|---|---|---|
| `llm` | `pa-llm` (llama.cpp Vulkan, GPU qua `/dev/dri`) | 8090 |
| `agent` | `nousresearch/hermes-agent` | 8642 |
| `llm-proxy` | `pa-python` (chung network namespace với `agent`) | 8080 |
| `web` | `pa-web` (Caddy + bản web release) | 8700 |
| `watch` | `pa-python` | — |
| `memkeep` | `pa-python` (quản lý ký ức mem0, `infra/memkeep/`) | — (chỉ `http://memkeep:8750` trong mạng compose) |
| `searxng` | `searxng/searxng` (dự phòng của Brave cho tool tra cứu web, JSON; profile `searxng`) | — (chỉ `http://searxng:8080` trong mạng compose) |
| `qdrant` | `qdrant/qdrant` (vector store của mem0) | — (chỉ `http://qdrant:6333` trong mạng compose) |
| `embed` | `pa-llm` (llama-server `--embedding`, bge-m3 cho mem0, CPU) | — (chỉ `http://embed:8091`) |
| `mcp` | `pa-mcp` (một tiến trình, 3 MCP server: tra cứu web, Google Tasks, Gmail + Calendar; `mcp_servers/`; chung network namespace với `agent`) | 8720, 8730, 8740 (chỉ trong namespace của `agent`, không publish) |
| `tunnel` | `ngrok/ngrok` | — |

```bash
./dc ps                      # trạng thái
./dc logs -f web agent       # log
./dc restart llm-proxy       # khởi động lại một service
```

- Kiểm tra local: `curl -I http://127.0.0.1:8700/` và `curl http://127.0.0.1:8700/api/health`.
- Client web gửi kèm header `ngrok-skip-browser-warning: 1` cho mọi request API, để fetch/SSE
  không bao giờ nhận nhầm trang cảnh báo HTML của ngrok.
- URL công khai/tunnel đang chạy: <https://dashboard.ngrok.com/endpoints>.
