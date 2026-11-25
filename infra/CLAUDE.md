# infra/ — Caddy 2.11.9, llama.cpp b12207, Hermes v0.23.0, ngrok 3.39.13, uv 0.12.17

Docs đúng bản: `../docs-index/raw/<lib>@<version>/`. Các điểm dưới đây đã đối chiếu với docs đó.

## Đường đi của một request

ngrok → Caddy `:8700` → Hermes `:8642` → `llm-proxy.py` `:8080` → llama-server `:8090`.
Chỉ một profile Hermes (default, `~/.hermes`); không có bản dev/preview.

## llama-server (`llama-server.sh`)

- Bảng tham số đầy đủ: `llama-cpp@b12207/tools/server/README.md`. Mọi tham số có biến môi trường
  tương ứng `LLAMA_ARG_*` (ví dụ `--host` ↔ `LLAMA_ARG_HOST`, mặc định `127.0.0.1`).
- Mặc định của bản này: `--cache-ram` 8192 MiB, `-ctxcp` 32. Script đang hạ xuống 2048 / 8 để
  giữ RAM; `--cache-ram` giữ được ~2 prefix prompt (app, Telegram — xem comment trong script).
- **Bộ nhớ GPU dùng chung với desktop** (2 GiB VRAM + 14.3 GiB GTT cho MỌI tiến trình). GNOME Shell
  (Wayland) tự abort khi lệnh vẽ của nó bị từ chối vì hết bộ nhớ (`amdgpu: The CS has been rejected
  (-12)`) → cả phiên chết, máy về màn hình đăng nhập (3 lần: 09/11 18:56, 21:14; 12/11 14:17).
  Vì vậy script KHÔNG đặt `-ngl`: `--fit on --fit-target $FIT_TARGET` (mặc định 3072 MiB) tự đẩy
  expert MoE của các layer cuối sang CPU để chừa chỗ, `--no-host` bắt buộc (không có nó phần "CPU"
  nằm trong buffer `Vulkan_Host` = bộ nhớ pin, vẫn tính vào GTT). Đừng thêm lại `-ngl 99`; chạy
  `llama-bench`/llama khác song song với stack cũng làm sập desktop. Số đo: `bench/RESULTS.md`.
- Một slot (`-np 1`): đừng thêm lời gọi LLM phụ chạy song song với lượt chat.
- Ảnh (vision): `--mmproj` từ biến `MMPROJ` (compose: `PA_MMPROJ`, `./dc` đặt sẵn cho Gemma 4,
  file `mmproj-gemma-4-26B-A4B-it-Q8_0.gguf` của ggml-org). Hermes cần `model.supports_vision: true`
  trong config.yaml, nếu không nó đổi ảnh thành chữ. mmproj chạy trên **CPU** (`--no-mmproj-offload`),
  mỗi ảnh tối đa 280 token: GPU (2 GiB VRAM + 14.3 GiB GTT) đã đầy bởi model + KV, mmproj trên GPU
  làm sập Vulkan (`DeviceLostError`). Hermes `vision.replay_recent_images: 1`. Số đo: `bench/RESULTS.md`.
  App gửi ảnh dạng `image_url` data URL trong `message` của `/chat/stream`; transcript lưu lại thành
  dòng `[Image attached at: .../<sha256>/...]`.

## Hermes

- Bind API server: `API_SERVER_HOST` (mặc định `127.0.0.1`), `API_SERVER_PORT` (8642); cần
  `API_SERVER_ENABLED=true` và `API_SERVER_KEY`. Trong container đặt `API_SERVER_HOST=0.0.0.0`.
- Docker: dữ liệu ở `/opt/data` (= `~/.hermes`), image stateless, có image chính chủ
  `nousresearch/hermes-agent`. `state.db` chạy WAL: chỉ bind mount trên Linux native.
  Chi tiết: `hermes@v0.23.0/website/docs/user-guide/docker.md`.
- Mỗi hội thoại API lưu `profile_id` = đường dẫn home đã resolve; khác đường dẫn thì Hermes từ
  chối với `profile_mismatch`. Vì vậy compose đặt `HERMES_HOME=${PA_HERMES_HOME}` và mount thư mục
  ở đúng đường dẫn của máy (thêm một mount nữa ở `/opt/data` cho script của image). Đừng đổi lại
  thành `/opt/data`, nếu không hội thoại cũ sẽ không gửi tiếp được.
- Đồng hồ context của app: `providers.llamacpp.session_affinity_header: X-PA-Session` trong
  `~/.hermes/config.yaml` (sửa xong phải restart agent — config này không nạp nóng). Giá trị header là mã băm `gwk_…`, KHÔNG phải id
  hội thoại: app gọi `GET /_ctx/<id>?bind=1` ngay sau lượt của nó, proxy gắn id với lời gọi agent
  vừa xong (< 30 s). `llm-proxy.py` nhớ `cache_n + prompt_n + predicted_n` theo scope, n_ctx từ
  `/props`; đường đi: Caddy → `pa-watch.py` (kiểm key) → proxy. Chỉ trong RAM: proxy khởi động
  lại thì vòng ẩn tới lượt chat kế tiếp. Log proxy có `ctx=<scope>:<tokens>`.
- Biến môi trường: `.../reference/environment-variables.md`. Nhiều profile:
  `.../user-guide/multi-profile-gateways.md`.

- Tốc độ: log proxy mỗi lượt có `prefill=N cached=M` (token llama phải tính lại / lấy từ prompt cache);
  `prefill` lớn ở lượt `agent` = lượt lạnh (mất prefix, ~340 token/s). `GET :8080/_stats?since=<unix>` trả
  các lượt gần đây (chỉ trong RAM); `pa-watch.py` `digest()` đọc nó cho dòng "Tốc độ" của báo cáo 24 h.
- Prefix của app ~8,9K token (system prompt + tool, đo 2026-11-17), ~26 s khi lạnh. Ngày giờ nằm cuối system
  prompt và `--cache-ram` giữ prefix qua việc nền (`/bg`), nên lượt lạnh chỉ còn lúc khởi động (`llm-warmup`
  lo) và khi đổi SOUL / tool. Thêm tool nào cũng đo lại `ctx=`; `tool_search` phải tắt (xem config mẫu).
- `llm-warmup.py`: tiêu đề phiên phải khác nhau mỗi lần (Hermes bắt tiêu đề duy nhất; một phiên `warmup`
  sót lại từng làm mọi lần warmup sau lỗi 400).

## Caddy (`Caddyfile`)

- Bản web được nén sẵn lúc build (stage `web-compress` của `docker/flutter.Dockerfile`: `.br` mức 11, `.gz`
  mức 9) và Caddy gửi thẳng qua `file_server { precompressed br gzip }`. Safari không nhận zstd.
- Biến môi trường có giá trị mặc định: `{$TÊN:mặc_định}` (thay lúc parse).
- SSE qua `reverse_proxy` cần `flush_interval -1` (đã có); đừng bỏ.

## Python

- `llm-proxy.py`, `llm-warmup.py`, `pa-watch.py`, `bench/latency.py`, `docs-index/build.py`: chỉ stdlib, Python 3.14.
  Cần gói ngoài thì đặt code vào một thành viên uv workspace (như `mcp_servers/*`, mục MCP server bên dưới).

## Docker Compose

- Compose 2.40.3, luôn gọi qua `../dc` (thêm `--env-file versions.env`, `PA_UID/PA_GID`).
- `compose.yaml`: `llm`, `agent`, `llm-proxy` (chung network namespace với `agent`), `llm-warmup`,
  `web`, `watch` (canh lỗi, `pa-watch.py`), `memkeep` (dọn ký ức mem0), `searxng` (tìm kiếm web, không publish cổng), `mcp` (3 MCP server trong một tiến trình, chung namespace với `agent`), `qdrant` + `embed` (mem0, không publish cổng), `tunnel` (profile `tunnel`), công cụ `flutter` / `python` (profile `tools`). Dockerfile ở `docker/`.
- `../start.sh` chạy cả stack (Ctrl+C = `down`). systemd (`systemd/`): `pa-deploy.timer`, `pa-backup.timer`,
  `pa-heal.timer`, `pa-simlife.timer`, `pa-simlife-report.timer`, `pa-boot-down.service`.
  Thử thay đổi hạ tầng bằng project khác (`./dc -p pa-test ...` + cổng `PA_*_PORT` khác) để không tranh cổng với bản thật.
- `llm-proxy` chung network namespace với `agent`: tạo lại agent thì luôn kèm proxy
  (`./dc up -d agent llm-proxy`), nếu không proxy mất mạng và mọi lượt chat lỗi (19/11: gần 9 tiếng
  `run.failed` vì start.sh không chạy). `pa-heal.timer` (`pa-heal.py`) bắt ca này trong ≤1 phút kể cả khi
  không có start.sh: so `NetworkMode` của proxy/mcp với id agent hiện tại, lệch thì tạo lại.
- Service Python (`llm-proxy`, `llm-warmup`, `watch`) có `init: true`: Python làm PID 1 bỏ qua
  SIGTERM, `down` phải chờ 10 s rồi SIGKILL; một `up -d` chạy trong 10 s đó tưởng chúng còn sống
  → mất proxy (đã xảy ra 2026-11-12: start.sh cũ đang `down`, start.sh mới `up`).
- `start.sh` giữ khoá `~/.config/personal-assistant/start.lock` (một bản duy nhất, kể cả lúc dọn
  dẹp) và chạy vòng tự sửa mỗi 20 s: bật lại service bị dừng, tạo lại `llm-proxy` khi :8080 không
  kết nối được 2 lần liền. Sửa `start.sh` khi nó đang chạy: ghi file mới rồi `mv` (inode mới),
  đừng ghi đè tại chỗ — bash đọc script dần dần.
- Dọn dẹp của `start.sh` phải chạy hết (sót llama = ~13 GiB GPU bị giữ, lần chạy sau hai llama →
  desktop log out): trong lúc dọn bỏ qua Ctrl+C lần hai/HUP/SIGPIPE, `down` chạy qua `setsid`,
  giết cả `docker compose up` con của vòng tự sửa trước khi `down`; terminal đóng (log out) thì
  ghi ra `~/.config/personal-assistant/start.log`. Đã thử: kill pty giữa chừng → không sót container.
- GPU guard trong `start.sh`: đọc `/sys/class/drm/card*/device/mem_info_{gtt,vram}_*` mỗi 0.5 s,
  còn dưới `PA_GPU_GUARD_MIB` (mặc định 768) trống thì `docker kill` llama để GNOME không chết; vòng
  tự sửa bật lại ≤20 s và `--fit` lấy ít GPU hơn. Đã thử với hog 2 GiB: kill 1 lần, tự hồi phục,
  chat vẫn chạy, 0 lỗi GPU. `PA_GPU_GUARD_MIB=0` tắt.
- Mọi service có `logging: *logging` (json-file 3 × 20 MB).
- Hermes ghim `model.context_length: 65536` (= `CTX`; đổi cả hai cùng lúc). Không ghim thì gateway
  khởi động trước khi llama nạp xong sẽ đoán 256K và nén hội thoại quá muộn.
- Hermes: giá trị trong `.env` của nó thắng biến môi trường container (đã đo với `API_SERVER_HOST`).
- `COPY --from=<image>:${ARG}` không nội suy được: khai `FROM ...:${ARG} AS tên` rồi `COPY --from=tên`.
- Tham chiếu cú pháp: `docker-compose@*/content/reference/compose-file/services.md`
  (`devices`, `group_add`, `profiles`, `depends_on.condition`).
- Nén ngữ cảnh của Hermes gọi model không kèm effort; phải giữ `auxiliary.compression.reasoning_effort: none`
  (config Hermes), nếu không Gemma suy nghĩ không giới hạn và lần nén chạm trần 600 s.

## Tool tra cứu web (`mcp_servers/research/`, trong service `mcp`)

- MCP server (gói `mcp` 2.x: `from mcp.server.mcpserver import MCPServer`, không còn `FastMCP`), Streamable
  HTTP ở `127.0.0.1:8720/mcp` trong network namespace của `agent` (như `llm-proxy`). Hermes: `mcp_servers.research`
  + toolset `mcp-research` trong `platform_toolsets.api_server`; tên tool phía model là `mcp__research__search_web`,
  `mcp__research__read_page`.
- `loop.py` giữ vòng lặp (ngân sách, điều kiện dừng, kiểm chứng trích dẫn); model chỉ điền JSON theo schema
  (`response_format` của llama-server), gọi qua `llm-proxy` với `reasoning_effort: none`.
- Câu hỏi tin tức (`news.is_news`: "tin tức", "bản tin", "headlines", "tin X hôm nay"…) không vào `loop.py` mà
  vào `news.py`: lấy tiêu đề từ RSS các báo (`FEEDS`, gồm "xem nhiều" của VnExpress) + Brave News API
  (`web.news`, dự phòng SearXNG `categories=news`), code gom tin trùng (TF-IDF cặp từ), xếp theo số trang đưa
  tin; model chỉ chọn số thứ tự rồi chỉ ra tin nào cùng một sự việc (code chặn nhóm không chung tên riêng).
  Ra 6–8 tin, mỗi tin ≤ 2 nguồn. Feed hỏng/đổi địa chỉ: sửa `FEEDS` (ghi ngày đã kiểm tra).
- Sửa code xong: `./check py`, rồi `./dc build mcp && ./dc up -d mcp` (service `mcp`, mục dưới).
  Chạy thử không qua Hermes: `./dc run --rm --no-deps -e PA_LLM=http://agent:8080 mcp python -u /app/mcp_servers/research/server.py "<câu hỏi>"`.
- Log từng vòng: `./dc logs -f mcp`.
- Bench: `bench/app_web_research_suite.py` (kết quả ở `bench/RESULTS-web-research.md`).

## MCP server (`mcp_servers/`, service `mcp`)

- Một tiến trình (`mcp_servers/main.py`) chạy 3 server, mỗi cái một thread + event loop riêng, một cổng:
  `research` :8720, `gtasks` :8730, `google` :8740 (Streamable HTTP stateless, `/mcp`, namespace của `agent`).
  URL trong config Hermes không đổi so với thời 3 container. Một server chết → cả tiến trình thoát → Docker bật lại.
  `main.py` import sẵn `mcp.*`, `uvicorn` trước khi mở thread: import lười từ nhiều thread cùng lúc bị
  `_DeadlockError` (đã gặp). Chạy riêng một server: `python main.py research`.
- Sửa code xong: `./check py`, rồi `./dc build mcp && ./dc up -d mcp`. Log cả ba: `./dc logs -f mcp`.
  Thêm gói: `./dc run --rm python uv add --package research|google <gói>`; thành viên workspace khai tường minh
  trong `pyproject.toml` gốc.
- `gtasks` (Google Tasks): `google/tasks.py` (12 tool, logic) + `tasks_server.py` (MCP low-level `Server`, vì
  `MCPServer` tự sinh schema từ chữ ký Python). Tên, mô tả, schema tool nằm ở `google/tasks_tools.json`, chép
  từ server Node cũ (chỉ bỏ khoá `$schema`); muốn rút gọn mô tả thì sửa file đó rồi đo lại
  `bench/app_google_tasks_suite.py`.
  Tool phía model: `mcp__gtasks__<tên>` (gạch ngang → gạch dưới). Tham số sai schema bị từ chối bằng `jsonschema`.
  Google Tasks chỉ lưu ngày, không giờ/lặp lại/ưu tiên: ghi vào notes.
- `google` (Gmail + Calendar): `google/server.py` (gói `mcp` 2.x `MCPServer`) + `google_api.py` (REST, stdlib).
  Tool: `mcp__google__gmail_search`, `mcp__google__calendar_create_event`… MCP hosted của Google cần Workspace
  Developer Preview, đừng chuyển lại.
- Một lần đăng nhập cho cả Tasks, Gmail, Calendar: `python3 infra/google-auth.py` ghi
  `~/.config/personal-assistant/google/token.json` (mount `/data:ro`, `google_client.py` tự đọc lại khi file đổi);
  `--check` hỏi Google thật và kiểm đủ scope (start.sh gọi). Thiếu đăng nhập / thiếu scope Tasks: server vẫn
  chạy, tool trả lời cách đăng nhập. Giờ theo `TZ` (`PA_TZ`, mặc định Asia/Ho_Chi_Minh).
- `PA_GTASKS_MOCK=1` (qua `./dc`): Google Tasks giả trong RAM (`google/fake_tasks.py`, cũng là nền của
  `test_tasks.py`); restart `mcp` = rỗng. Qua model: `bench/app_google_tasks_suite.py --mock|--real`
  (cần `mcp_servers/google/data/reminders.md`, gitignore; `reminders.py` đọc file đó).

## mem0 (`mem0.sh`, `mem0/patch-queue.py`, `mem0/patch-instructions.py`, `mem0/instructions.txt`)

- Plugin catalog `mem0` 1.3.0 (`HERMES_MEM0_PLUGIN`), chế độ OSS: `~/.hermes/mem0.json` (LLM
  `http://127.0.0.1:8080/bg/v1`, embedder `openai` → `http://embed:8091/v1` (llama-server `--embedding`, file `MEM0_EMBED_MODEL`), vector store `qdrant`
  collection `hermes`, `user_id: pa-owner` chung cho app và Telegram). Docs: Hermes
  `docs-index/raw/hermes@*/website/docs/` (memory providers), `qdrant@*`, `llama-cpp@*` (`/v1/embeddings`); mã plugin:
  `~/.hermes/plugins/mem0/`.
- Hermes chạy plugin trong venv riêng (`~/.hermes/installs/*/environments/*/venv`), dựng lại từ
  `pyproject.toml` + `uv.lock` của plugin khi khởi động: cài tay vào venv sẽ mất, khai báo
  phụ thuộc trong `pyproject.toml` rồi `plugins enable mem0`.
- Nâng plugin: `plugins install` đè `__init__.py`, `_backend.py` → hai bản vá mất; `mem0.sh` vá
  lại, và báo nếu `sync_turn` / `OSSBackend.__init__` không còn đúng dạng bản 1.3.0 (khi đó sửa
  `mem0/patch-queue.py` / `mem0/patch-instructions.py`; test: `mem0/test_patch.py`).
- mem0 chỉ lưu sự thật về người dùng: luật ở `mem0/instructions.txt` → `oss.custom_instructions`
  trong `mem0.json` (do `mem0.sh` đồng bộ, đừng sửa tay ở `mem0.json`) → `MemoryConfig.custom_instructions`
  của mem0ai 2.2.1 (`mem0/configs/base.py`; nối vào prompt ở `generate_additive_extraction_prompt`,
  `mem0/configs/prompts.py`). Ví dụ trong luật không lấy từ bench. Đổi luật xong: `infra/mem0.sh`,
  `./dc restart agent`, đo lại bộ khó (`BENCH_CASES=hard bench/memprov/suite.py -c hard-mem0-userfacts`)
  và `bench/app_web_research_suite.py --keep-mem0 -n 2`.
- Nút bộ nhớ của app (icon cạnh "Suy nghĩ", theo từng hội thoại, hội thoại mới luôn bật): app →
  `PUT /_mem/<id>` `{"on": bool}` → Caddy → `pa-watch.py` ghi/xoá file rỗng `~/.hermes/pa-mem0-off/<id>`
  (thư mục do `./dc` tạo, mount rw vào `watch`). Plugin mem0 được `mem0/patch-toggle.py` vá: hội thoại
  có cờ (hoặc hội thoại cha của nó sau khi nén, `parent_session_id` trong `state.db`) thì không recall,
  không lưu, tool `mem0_*` trả lỗi. USER.md / MEMORY.md không liên quan. Test: `mem0/test_toggle.py`.
- Embedding: service `embed` = image `pa-llm`, `llama-server --embedding --device none` (chỉ CPU), bge-m3 Q8_0
  ở `~/.local/share/personal-assistant/mem0/models/` (`mem0.sh` tạo từ bản F16 cũ của Ollama hoặc tải ggml-org).
  Đổi model/lượng tử hoá khác: so cosine với vector đang có trước (Q8_0 so với F16: >= 0,999, không phải embed
  lại); khác model thì phải embed lại cả collection. `embedding_dims: 1024` trong `mem0.json` là bắt buộc
  (plugin so với collection). `bench/memprov` vẫn dùng Ollama riêng của nó (stack `pa-membench`).
- Bench chat với stack chính phải dọn mem0 sau khi chạy: dùng `bench/mem0_cleanup.py`.
- llm-proxy `/bg/...`: tắt suy nghĩ + chờ chat rảnh (`PA_BG_IDLE`, `PA_BG_MAX_WAIT`); chat thường
  (POST chat/completions không có tiền tố) mới tính là "đang chat".

## memkeep (`memkeep/`: quản lý và dọn ký ức mem0)

- Service riêng, chỉ stdlib, không publish cổng. Caddy `/_memories*` → `memkeep:8750`, tự kiểm Bearer. Vận hành: `README.md` mục 4f.
- Luật an toàn phải giữ: `scan.py` chỉ đọc qdrant và ghi hàng chờ, không gọi `upsert` / `delete`. Mọi thay đổi qua
  `Keeper._remove` / `_restore_rows` (kế hoạch ghi SQLite trước, ghi qdrant trước khi xoá). Log và `journal.jsonl`
  không chứa nội dung ký ức.
- Trước lần đổi dữ liệu đầu tiên `ensure_snapshot` phải qua; test và bench chỉ chạy trên stack `pa-membench`.
- `llm-proxy` `GET /_idle` → `{"inflight", "quiet"}`: job chỉ gọi LLM khi chat rảnh, vì `/bg` tự hết giờ chờ sau 300 s.
- Đổi prompt hoặc ngưỡng trong `scan.py`: chạy lại `bench/memclean/run.py`, ưu tiên không tăng đề xuất sai, ghi vào
  `docs/nhat-ky-cai-thien-don-ky-uc.md`. Thêm file Python mới vào `memkeep/`: nhớ `COPY` trong `docker/python.Dockerfile`.
- Sửa code xong: `./check py`, rồi `./dc build memkeep && ./dc up -d memkeep`.

## SearXNG (`searxng/settings.yml`)

- Image `searxng/searxng:${SEARXNG_VERSION}` (tag = `<ngày>-<commit>`, repo không gắn tag nên docs
  lấy `HEAD`; ghim đúng tag có commit trùng `BUILT.lock` thì docs khớp tuyệt đối). Docs là `.rst`.
- Gọi từ service khác: `http://searxng:8080/search?q=...&format=json`. Thiếu `json` trong
  `search.formats` → 403. `server.limiter: false` (bật thì chặn client chương trình, cần Valkey).
- `secret_key` qua biến `SEARXNG_SECRET` (`settings_server.rst`); `./dc` sinh một lần vào
  `~/.config/personal-assistant/searxng.env`. Đừng ghi vào `settings.yml`.
- Nguồn tìm chính: Brave Search API khi có `BRAVE_API_KEY` (`~/.config/personal-assistant/research.env`,
  `./dc` nạp nếu có). SearXNG là dự phòng: `web.search` chỉ gọi nó khi không có khoá, Brave trả
  401/403/422/429 (rồi nghỉ Brave 10 phút) hoặc không kết nối được. `PA_SEARCH=merge` hỏi cả hai và trộn xen kẽ.
  Đo ở `bench/RESULTS-web-research.md` mục 10. Container `searxng` nằm trong profile `searxng`: `start.sh`
  chỉ bật khi không có `BRAVE_API_KEY`, `PA_SEARCH=merge` hoặc `PA_SEARXNG_FALLBACK=1` (không bật thì Brave
  hết hạn mức là tra cứu web báo lỗi). `mcp` không `depends_on` nó.
- Đã đo 2026-11-14 (`oppo find x10`): `google cse` + `brave` trả kết quả; `duckduckgo` bị CAPTCHA
  (nằm trong `unresponsive_engines`).
- `settings.yml` bỏ (`use_default_settings.engines.remove`) `wikipedia`, `wikidata`, `openstreetmap`
  (bắt buộc `general.contact_url` / `SEARXNG_CONTACT_URL` = địa chỉ liên hệ thật) và `ahmia`, `torch`
  (cần Tor). Log khởi động chỉ còn cảnh báo thiếu `limiter.toml` (vô hại khi limiter tắt).
- Khi đã bật, `searxng` nằm trong `SERVICES` của vòng tự sửa. Đổi `settings.yml` xong:
  `./dc --profile searxng restart searxng` (file mount, `up -d` không tạo lại).
