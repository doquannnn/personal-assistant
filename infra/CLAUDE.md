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

## Hermes

- Bind API server: `API_SERVER_HOST` (mặc định `127.0.0.1`), `API_SERVER_PORT` (8642); cần
  `API_SERVER_ENABLED=true` và `API_SERVER_KEY`. Trong container đặt `API_SERVER_HOST=0.0.0.0`.
- Docker: dữ liệu ở `/opt/data` (= `~/.hermes`), image stateless, có image chính chủ
  `nousresearch/hermes-agent`. `state.db` chạy WAL: chỉ bind mount trên Linux native.
  Chi tiết: `hermes@v0.23.0/website/docs/user-guide/docker.md`.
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
- `flutter-dev` phải `pub get` trước `flutter run`: `.dart_tool` trỏ pub cache của nơi chạy lần cuối.
- Hermes: giá trị trong `.env` của nó thắng biến môi trường container (đã đo với `API_SERVER_HOST`).
- `COPY --from=<image>:${ARG}` không nội suy được: khai `FROM ...:${ARG} AS tên` rồi `COPY --from=tên`.
- Tham chiếu cú pháp: `docker-compose@*/content/reference/compose-file/services.md`
  (`devices`, `group_add`, `profiles`, `depends_on.condition`).
