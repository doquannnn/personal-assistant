# infra/ — Caddy 2.11.9, llama.cpp b12207, Hermes v0.23.0, ngrok 3.39.13, uv 0.12.17

Docs đúng bản: `../docs-index/raw/<lib>@<version>/`. Các điểm dưới đây đã đối chiếu với docs đó.

## Đường đi của một request

ngrok → Caddy `:8700` → Hermes `:8642` → `llm-proxy.py` `:8080` → llama-server `:8090`.
Profile `dev` của Hermes phục vụ ở `/p/dev/...` trên cùng gateway (multiplex bật mặc định).

## llama-server (`llama-server.sh`)

- Bảng tham số đầy đủ: `llama-cpp@b12207/tools/server/README.md`. Mọi tham số có biến môi trường
  tương ứng `LLAMA_ARG_*` (ví dụ `--host` ↔ `LLAMA_ARG_HOST`, mặc định `127.0.0.1`).
- Mặc định của bản này: `--cache-ram` 8192 MiB, `-ctxcp` 32. Script đang hạ xuống 2048 / 8 để
  giữ RAM; `--cache-ram` phải đủ chứa prefix của cả hai profile (xem comment trong script).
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
  `~/.hermes/config.yaml` (gateway multiplex đọc config profile chính cho cả dev; sửa xong phải
  restart agent — config này không nạp nóng). Giá trị header là mã băm `gwk_…`, KHÔNG phải id
  hội thoại: app gọi `GET /_ctx/<id>?bind=1` ngay sau lượt của nó, proxy gắn id với lời gọi agent
  vừa xong (< 30 s). `llm-proxy.py` nhớ `cache_n + prompt_n + predicted_n` theo scope, n_ctx từ
  `/props`; đường đi: Caddy → `pa-watch.py` (kiểm key) → proxy. Chỉ trong RAM: proxy khởi động
  lại thì vòng ẩn tới lượt chat kế tiếp. Log proxy có `ctx=<scope>:<tokens>`.
- Biến môi trường: `.../reference/environment-variables.md`. Nhiều profile:
  `.../user-guide/multi-profile-gateways.md`.

## Caddy (`Caddyfile`)

- Biến môi trường có giá trị mặc định: `{$TÊN:mặc_định}` (thay lúc parse).
- SSE qua `reverse_proxy` cần `flush_interval -1` (đã có); đừng bỏ.

## Python

- `llm-proxy.py`, `llm-warmup.py`, `pa-watch.py`, `bench/latency.py`, `docs-index/build.py`: chỉ stdlib, Python 3.14.
  Thêm dependency ngoài thì chuyển sang uv workspace trước (xem kế hoạch, mục 2).

## Docker Compose

- Compose 2.40.3, luôn gọi qua `../dc` (thêm `--env-file versions.env`, `PA_UID/PA_GID`).
- `compose.yaml`: `llm`, `agent`, `llm-proxy` (chung network namespace với `agent`), `llm-warmup`,
  `web`, `watch` (canh lỗi, `pa-watch.py`), `tunnel` (profile `tunnel`), công cụ `flutter` / `python` (profile `tools`). Dockerfile ở `docker/`.
- `../start.sh` chạy bản container (Ctrl+C = `down`); bản systemd cũ là `start-systemd.sh`. Thử thay đổi
  bằng project khác (`./dc -p pa-test ...` + cổng `PA_*_PORT` khác) để không tranh cổng với bản thật.
- `llm-proxy` chung network namespace với `agent`: tạo lại agent thì luôn kèm proxy
  (`./dc up -d agent llm-proxy`), nếu không proxy mất mạng và mọi lượt chat lỗi.
- Service Python (`llm-proxy`, `llm-warmup`, `watch`) có `init: true`: Python làm PID 1 bỏ qua
  SIGTERM, `down` phải chờ 10 s rồi SIGKILL; một `up -d` chạy trong 10 s đó tưởng chúng còn sống
  → mất proxy (đã xảy ra 2026-11-12: start.sh cũ đang `down`, start.sh mới `up`).
- `start.sh` giữ khoá `~/.config/personal-assistant/start.lock` (một bản duy nhất, kể cả lúc dọn
  dẹp) và chạy vòng tự sửa mỗi 20 s: bật lại service bị dừng, tạo lại `llm-proxy` khi :8080 không
  kết nối được 2 lần liền. Sửa `start.sh` khi nó đang chạy: ghi file mới rồi `mv` (inode mới),
  đừng ghi đè tại chỗ — bash đọc script dần dần.
- `flutter-dev` phải `pub get` trước `flutter run`: `.dart_tool` trỏ pub cache của nơi chạy lần cuối.
- Hermes: giá trị trong `.env` của nó thắng biến môi trường container (đã đo với `API_SERVER_HOST`).
- `COPY --from=<image>:${ARG}` không nội suy được: khai `FROM ...:${ARG} AS tên` rồi `COPY --from=tên`.
- Tham chiếu cú pháp: `docker-compose@*/content/reference/compose-file/services.md`
  (`devices`, `group_add`, `profiles`, `depends_on.condition`).
