# Benchmark local LLM — Ryzen 7 8845HS / Radeon 780M (Vulkan), 28GB RAM

llama.cpp b12207 (Vulkan, RADV PHOENIX), `-ngl 99 -fa on`. Server: `infra/llama-server.sh`.

| Model | Quant | File | pp512 t/s | pp4096 t/s | tg128 t/s | GPU mem @64K ctx | Ngày |
|---|---|---|---:|---:|---:|---:|---|
| gpt-oss-20b (baseline) | MXFP4 | 11.3 GiB | 602 | 607 | 25.5 | ~15.8 GB | 2026-11-08 |
| **Gemma 4 26B-A4B (mặc định)** | QAT q4_0 (Google) | 13.4 GiB | 559 | 553 | 26.4 | ~17 GB | 2026-11-08 |
| Qwen3.6-35B-A3B | | | | | | | |

## Smoke test qua Hermes Agent (gpt-oss-20b)

| Tác vụ | Kết quả |
|---|---|
| Tool call tiếng Việt (OpenAI API thô) | ✅ `memory_append` đúng tham số |
| Ghi nhớ lâu dài | ✅ ghi vào `~/.hermes/memories/USER.md` (~44s cả lượt) |
| Nhớ lịch sử trong phiên (`--resume`) | ✅ nhớ đúng, không ghi lẫn vào memory |
| Tra cứu web | ✅ có nguồn (~31s), nhưng trả lời bằng tiếng Anh → cần ép tiếng Việt qua SOUL.md |
| Google Workspace | — bỏ qua (theo quyết định 2026-11-08) |

## Chat nhiều lượt trong 1 phiên (gpt-oss-20b, 2026-11-08)

Mỗi lượt là một lệnh `hermes chat -Q --resume`, nên thời gian đã gồm ~3–4s khởi động Hermes.

| # | Tác vụ | Thời gian | Kết quả |
|---|---|---:|---|
| 1 | Chào + giới thiệu (lượt đầu) | 13.4s | ✅ |
| 2 | Hỏi kiến thức (thủ đô Úc) | 5.3s | ✅ Canberra |
| 3 | Tính 17% của 2.350.000đ | 12.2s | ✅ 399.500đ |
| 4 | Giải thích MoE, 3 câu | 7.4s | ✅ đúng ý chính, câu cuối hơi khẳng định quá |
| 5 | Viết hàm Dart | 4.6s | ✅ |
| 6 | Nhắc lại tên + dự án từ lượt 1 | 6.3s | ✅ nhớ đúng |
| 7 | Tra web giá vàng SJC | 34.8s | ⚠️ số khớp nguồn, nhưng hiểu sai nhãn "1L, 10L, 1KG" thành "lượng (1 kg)" |

Nhận xét: hỏi đáp thường 5–12s, tra web ~30–35s. Cần kiểm tra lại các con số lấy từ web.

## Memory + SOUL (gpt-oss-20b, 2026-11-08)

Mỗi bước là một phiên mới, không dùng `--resume`. Hermes: `USER.md` (hồ sơ người dùng, giới hạn 1375 ký tự), `MEMORY.md` (ghi chú agent, giới hạn 2200), `SOUL.md` (tính cách, sửa bằng tool ghi file).

| # | Tác vụ | Thời gian | Kết quả |
|---|---|---:|---|
| 1 | Ghi 2 sự thật vào memory | 46.9s | ✅ (lần đầu ❌: MEMORY.md nhập từ Codex nặng 20KB, vượt giới hạn → đã chuyển sang `memories/archive/`) |
| 2 | Nhớ xuyên phiên | 33.3s | ✅ |
| 3 | Cập nhật mục cũ (6h → 5h30) | 72.9s | ✅ sửa đúng chỗ, không tạo mục trùng; có lỗi chính tả nhỏ ("Mémor") |
| 4 | Xoá một mục | 58.8s | ✅ |
| 5 | Không lưu thông tin tạm | 44.1s | ✅ không ghi gì |
| 6 | Sửa SOUL.md (thêm quy tắc tiếng Việt) | 58.8s | ✅ thêm đúng dòng, giữ nội dung cũ |
| 7 | SOUL có hiệu lực ở phiên mới (hỏi bằng tiếng Anh) | 41.2s | ✅ trả lời tiếng Việt |

Lưu ý: memory được lưu dưới dạng chuỗi JSON thay vì câu văn, đọc lại vẫn đúng. Mỗi lượt 30–70s, chậm hơn nhiều so với chat thường, do vòng lặp gọi tool và system prompt lớn.

## Tối ưu tốc độ (2026-11-08)

Thay đổi đã giữ lại:
- Tắt toolset không cần (browser, terminal, code_execution, vision, image_gen, tts, connections, delegation, computer_use) và tắt MCP `node_repl`. System prompt giảm **8.4K → 4.5K token**, tiết kiệm ~7s mỗi phiên mới (prompt processing ~550 t/s).
- `llama-server -np 1 --cache-reuse 256`: 1 slot, đủ 64K context.

Đã thử rồi bỏ: `reasoning_effort: low` nhanh hơn (12–47s/lượt) nhưng **không đáng tin**: báo đã lưu memory mà không ghi gì, sửa nhầm file backup, thêm dòng trùng vào SOUL.md, trả lời tiếng Anh. Đã trả về `medium`.

Chạy lại memory/SOUL test với `medium` + ít toolset: 12–106s/lượt, **5/7 đạt**. Hai lỗi: không đọc ra memory đã lưu ở phiên mới; cập nhật một mục thì xoá mất mục khác. Lần chạy trước đó với cấu hình gần giống đạt 7/7 → gpt-oss-20b **không ổn định** với memory.

Kết luận: cấu hình đã gọn, giờ nút thắt là model (số token suy nghĩ + độ tin cậy khi gọi tool). Bước tiếp: chạy cùng bộ test 3 lần/model với Gemma 4 26B-A4B và Qwen3.6-35B-A3B để so.

Cách đo lại: `llama-bench -m <model> -ngl 99 -fa 1 -p 512,4096 -n 128 -r 2`; RAM GPU: `/sys/class/drm/card1/device/mem_info_{gtt,vram}_used`.

## So sánh model — `bench/hermes_memory_suite.sh`, 3 lần × 7 bước (2026-11-08)

Cùng cấu hình Hermes (toolset rút gọn, reasoning medium, `-np 1`). Log chi tiết: `bench/runs/`.

| Model | Đạt | TB/lượt | Lỗi chính |
|---|---:|---:|---|
| gpt-oss-20b | 13/21 | 69.7s | Không đọc ra memory ở phiên mới (0/3), sửa SOUL.md sai (2/3 hỏng), trả lời tiếng Anh, có lượt 230–460s |
| **Gemma 4 26B-A4B** | **21/21** | **24.0s** | — |

Chat 7 lượt (Gemma 4): 7/7 đạt, 3–31s/lượt. Tra giá vàng: quy đổi đúng ra 141 triệu/lượng (gpt-oss hiểu sai đơn vị). Gemma còn gọi 2 tool song song trong một lượt (gpt-oss chỉ gọi 1).

Kết luận: **chọn Gemma 4 26B-A4B làm model mặc định.** Có thể thử thêm Qwen3.6-35B-A3B, nhưng nó sát giới hạn 24GB.

### Cập nhật 2026-11-09: KV cache q8_0
Một lần khởi động, Gemma 4 với KV f16 ở 64K vượt bộ nhớ GPU còn trống (~16.2GB) và bị `vk::DeviceLostError`. Đã thêm `-ctk q8_0 -ctv q8_0` vào `infra/llama-server.sh`: GPU dùng ~16GB, khởi động ổn định. Chạy lại suite 1 lần: **7/7 đạt**, trung bình 32.8s/lượt.
