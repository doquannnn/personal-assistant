# Bench: bộ nhớ dài hạn — built-in vs Mem0 vs Supermemory

Tất cả chạy trong container, chỉ nghe ở `127.0.0.1`, tách khỏi stack đang phục vụ app. Bench Hermes
gọi Gemma qua `llm-proxy` đang chạy (`:8080`), nên dùng chung GPU với app. Kết quả và nhận xét
nằm ở [`bench/RESULTS.md`](../RESULTS.md), mục "Provider bộ nhớ ngoài".

| File | Vai trò |
|---|---|
| `compose.yaml` + `dcb` | Ollama (bge-m3), Qdrant, server Supermemory 0.0.9, side-proxy, bench Hermes (`:8651`) |
| `hermes-bench.Dockerfile` | Image Hermes đã ghim, thêm `uv` để cài dependency vào venv riêng của plugin |
| `setup-homes.sh` | Tạo các home mẫu: `baseline`, `mem0`, `supermemory`, rồi cài và bật plugin |
| `side-proxy.py` | Tắt suy nghĩ cho các lần provider gọi LLM, ghi lại chi phí từng lần (`side-calls.jsonl`) |
| `cases.py` | Các phiên dạy (15) và câu hỏi (16), chia theo nhóm |
| `suite.py` | Mỗi lần chạy: copy một home mới, dạy, chờ provider xử lý xong, hỏi trong phiên mới, dump kho nhớ |
| `report.py` | Tạo bảng markdown từ log |
| `night.sh` | Lượt chạy qua đêm |

```bash
bench/memprov/run.sh -n 1 -c baseline,mem0      # dựng helper nếu thiếu, rồi chạy
bench/memprov/report.py bench/runs/20261113-memprov.jsonl
bench/memprov/dcb down                         # tắt toàn bộ container của bench
```

Stack chính từ 16/11 embedding bằng llama-server (service `embed`, cùng model bge-m3); bench này vẫn
dùng Ollama riêng (image ghim trong `compose.yaml` ở đây) để so được với các lần chạy cũ.

Dữ liệu (home, Qdrant, Supermemory, Ollama) nằm ở `~/.local/share/pa-membench`. Xoá thư mục đó là
xoá sạch.

Những điểm cần biết khi dựng:
- **Venv riêng của plugin.** Hermes chạy mỗi plugin trong venv đặt trong home
  (`installs/*/environments/*/venv`), tạo lúc `plugins enable`. Venv này chỉ có dependency mà
  plugin khai báo. Mem0 OSS cần thêm `ollama` cho embedder.
- **Hai bản Supermemory.** Bản trong catalog Hermes v0.23.0 ghim plugin 1.0.1 (SDK v3), không có
  tuỳ chọn `dreaming`, nên server dùng mặc định "dynamic". Bản GitHub 2.0.0 (SDK v5) cho đặt
  `"dreaming": "instant"`.
- **Thinking của Gemma.** Gemma suy nghĩ mặc định. Provider không gửi tuỳ chọn reasoning, nên
  side-proxy thêm `reasoning_effort: none`. Đưa vào chạy thật thì cũng phải làm tương tự.
