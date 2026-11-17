# Benchmark local LLM — Ryzen 7 8845HS / Radeon 780M (Vulkan), 28GB RAM

llama.cpp b12207 (Vulkan, RADV PHOENIX), `-ngl 99 -fa on`. Server: `infra/llama-server.sh`.

| Model | Quant | File | pp512 t/s | pp4096 t/s | tg128 t/s | GPU mem @64K ctx | Ngày |
|---|---|---|---:|---:|---:|---:|---|
| gpt-oss-20b (baseline) | MXFP4 | 11.3 GiB | 602 | 607 | 25.5 | ~15.8 GB | 2026-11-08 |
| **Gemma 4 26B-A4B (mặc định)** | QAT q4_0 (Google) | 13.4 GiB | 559 | 553 | 26.4 | ~17 GB | 2026-11-08 |
| Qwen3.6-35B-A3B | UD-IQ3_S (unsloth) | 12.7 GiB | 409 | 401 | 26.8 | ~15.8 GB (+MTP 1.1 GiB) | 2026-11-11 |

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

Cách đo lại: `llama-bench -m <model> -ngl 99 -fa 1 -p 512,4096 -n 128 -r 2` (**tắt stack trước**, và -ngl 99 chiếm gần hết bộ nhớ GPU của desktop — xem mục "Chừa bộ nhớ GPU cho desktop"); RAM GPU: `/sys/class/drm/card1/device/mem_info_{gtt,vram}_used`.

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

## 2026-11-11: phản hồi nhanh + mức suy nghĩ

Vấn đề: "chào buổi sáng" trong app mất 28s. Log llama-server cho thấy 25.3s là **prefill
11,294 token** (system prompt + 19 tool của Hermes) vì cache trống sau khi khởi động lại;
sinh câu trả lời chỉ 0.8s. Các lượt sau thì chậm vì luôn suy nghĩ (`reasoning_effort: medium`,
300–900 token ở 23 t/s = 12–40s).

Đã làm (chi tiết: `infra/README.md` mục "LLM cục bộ"):

| Thay đổi | Tác dụng |
|---|---|
| Toolset riêng cho API server (`memory, web, skills, session_search, todo, cronjob`) | Tool 9,320 → 2,972 token; prompt ~5.5K. Prefill khi cache trống 25s → 12s |
| `pa-llm-warmup` sau khi Hermes khởi động | Tin nhắn đầu tiên không còn trả 12–25s prefill |
| `pa-llm-proxy` (:8080 → llama-server :8090): mức suy nghĩ → `thinking_budget_tokens` | Tắt / Tự động / Thấp 48 / Vừa 512 / Cao; Tự động: câu đơn giản không nghĩ |
| "Tắt" = ngân sách 0, template luôn ở chế độ thinking | Template Gemma 4 đặt `<|think|>` ở **đầu** system prompt; bật/tắt `enable_thinking` làm đổi prefix → prefill lại 5.4K token (12s) mỗi lần Tự động đổi mức |
| Tắt tạo tiêu đề bằng LLM (`auxiliary.title_generation.model_upgrade_enabled: false`), 1 slot | Lệnh tạo tiêu đề chạy chen và đẩy prompt agent khỏi cache; bỏ đi thì TTFT 0.6–1.3s → **0.25–0.36s** |
| Proxy gắn `[Giờ hiện tại: HH:MM dd/mm/yyyy]` vào tin nhắn mới nhất | Trước đó model bịa giờ (system prompt của Hermes chỉ có ngày) |
| `reasoning_budget_message` khi ngân sách > 0 | Có lúc Gemma "nghĩ tiếp" bằng tiếng Anh trong câu trả lời khi bị cắt ngang (3/36 lượt) → 0 |
| Proxy cắt vòng lặp lặp chữ (8 lần lặp liên tiếp) | 1 lượt lặp tới 105s trước khi Hermes tự cắt; giờ proxy dừng trong vài giây |
| `-ctxcp 8 --cache-ram 1024` | Mặc định (32 checkpoint + 8 GiB prompt cache) làm llama-server phình tới 5.8 GiB RSS, RAM trống còn 3 GB; giờ ~0.8 GiB, **RAM trống 8 GB** |
| SOUL.md: trả lời ngắn, nhờ viết một thứ thì chỉ viết một | Câu tính % trước đó trả lời kèm lời giải (5.8s); lời chúc đưa danh sách (6–10s) |

### Kết quả — `bench/latency.py`, qua Hermes giống app, 4 lần/ô, Gemma 4 26B-A4B (giây)

Trung vị / chậm nhất. Log: `runs/20261111-latency-gemma4.jsonl` (tag `gemma4-final9`).

| Câu | Tắt | Tự động (mặc định) | Thấp |
|---|---|---|---|
| chào buổi sáng | **0.99** / 1.31 | **1.24** / 1.34 | 3.53 / 3.84 |
| Thủ đô của Úc là gì? | **0.81** / 1.22 | **0.81** / 1.22 | 2.26 / 3.30 |
| Giảm 20% rồi 15%, tổng giảm bao nhiêu %? | **0.89** / 1.16 | 6.49 / 6.88 (câu "vừa": nghĩ ≤128) | 3.37 / 3.64 |
| Bây giờ là mấy giờ? | **1.37** / 1.88 | **1.43** / 1.98 | 1.42 / 1.77 |
| Viết một câu chúc sinh nhật ngắn cho mẹ | **1.50** / 1.88 | **1.57** / 1.67 | 3.96 / 4.41 |

Chữ đầu tiên: ~0.36s. Không có lượt nào bị cắt vì lặp, tràn suy nghĩ hay prefill lại; 12/12
câu tính % đúng. Lượt đầu ngay sau khi khởi động lại (đã có warmup): 1.7s (trước: 26s).
Hội thoại 5 lượt trong một phiên: mỗi lượt chỉ prefill 38–72 token, 1.3–1.9s.

Giới hạn: tốc độ sinh ~23 t/s, nên câu trả lời dài ~35 token trở lên tự nó đã quá 2s.
Mức Vừa/Cao cố ý chậm (9–22s cho câu cơ bản).

Chất lượng (`hermes_memory_suite.sh`, 2 lần × 7 bước): **14/14** với cấu hình cuối
(`runs/20261111-1126-gemma-4-26b-a4b-final.log`).

### So sánh Qwen3.6-35B-A3B (UD-IQ3_S + MTP) — không thay Gemma

Chọn bản IQ3_S 12.7 GiB để vừa ngân sách ~16 GB bộ nhớ GPU và giữ 8 GB RAM trống
(Q4 ~20 GiB không vừa). Thêm MTP head của bartowski (`--spec-type draft-mtp`, 1.1 GiB).

| | Gemma 4 26B-A4B QAT q4_0 | Qwen3.6-35B-A3B IQ3_S + MTP |
|---|---|---|
| tg128 (llama-bench, không MTP) | 26.4 t/s | 26.8 t/s |
| Sinh khi có MTP | — | 22–34 t/s (văn xuôi tiếng Việt chỉ nhận ~31% token đoán) |
| Prefill | 555 t/s | 405 t/s |
| Tắt suy nghĩ, câu cơ bản qua Hermes | 0.8–1.5s | 1.1–1.5s |
| Suy nghĩ cho "chào buổi sáng" | ~100–150 token | ~370 token |
| Memory suite | **14/14** | **6/14**: báo "đã ghi nhớ" nhưng không gọi tool, sửa SOUL.md sai câu |
| Lỗi khác | — | Lẫn chữ Trung ("Chúc mẹ yêu生日快乐"); `vk::DeviceLostError` 2 lần khi khởi động |

Kết luận: **giữ Gemma 4 26B-A4B**. Qwen nhanh hơn chút với câu ngắn nhờ MTP nhưng không
tin cậy khi gọi tool, và quantize 3-bit làm lộ lỗi ngôn ngữ. Log: `runs/20261111-1028-*.log`,
`runs/20261111-latency-qwen36.jsonl`.

## Ảnh (vision), 2026-11-12

Gemma 4 26B-A4B + `mmproj-gemma-4-26B-A4B-it-Q8_0.gguf`, Radeon 780M. Ảnh thật từ iPhone (JPEG
~1536 px). Lệnh: `bench/latency.py -l off -n 3 [--image photo.jpg]`, raw: `runs/vision-2026-11-12.jsonl`.

| Cấu hình | Lượt chữ (ttft / total med) | Ảnh mới | Lỗi |
|---|---|---|---|
| Không vision (mốc) | 0.26 s / ~1.0 s | — | 0 |
| mmproj GPU, 512 token | như mốc | GPU sập (`Not enough memory for command submission`) | 100% |
| mmproj GPU, 280 token | — | 2.5–4.4 s, nhưng sập khi 4 ảnh / prompt dài | sập |
| mmproj CPU, 512 token | như mốc | ~15 s | 0 |
| **mmproj CPU, 280 token (chọn)** | **0.26 s / ~1.0 s** | **~8 s; cùng ảnh lặp lại ~1.5 s** | **0** |

- Mã hoá ảnh trên CPU tỉ lệ với số token ảnh (512 → 14 s, 280 → 7 s, câu trả lời như nhau);
  `-t 16` không nhanh hơn `-t 8`.
- `cache_reuse` bị tắt khi có mmproj nhưng lượt chữ không chậm đi (prefix cache vẫn khớp, f_keep ≈ 0.99).
- Hỏi tiếp về ảnh trong cùng hội thoại: ~1.5 s, model vẫn thấy ảnh (KV cache giữ ảnh).
- Mất prompt cache (đổi profile / hội thoại) thì mỗi ảnh được replay tốn lại ~7 s, nên
  `vision.replay_recent_images: 1`.

## Chừa bộ nhớ GPU cho desktop — `--fit-target` + `--no-host` (2026-11-12)

Máy tự log out khi đang chạy stack: journal cho thấy `amdgpu: Not enough memory for command
submission` → gnome-shell `The CS has been rejected (-12)` → `org.gnome.Shell` core-dump → phiên
Wayland chết (09/11 18:56, 21:14; 12/11 14:17). `llama-fit-params` ước tính với `-ngl 99`: GPU
13755 + 851 + 599 = 15.2 GiB trên 16.0 GiB còn trống — desktop chỉ còn ~0.8 GiB (đo thật ~0.3 GiB).

`--fit-target` một mình không giảm GTT: phần expert "về CPU" nằm trong `Vulkan_Host model buffer`
(2627 MiB, bộ nhớ pin, amdgpu tính vào GTT). Phải thêm `--no-host`.

Gemma 4 26B-A4B, 64K ctx, KV q8_0, mmproj trên CPU, prompt 2049 token không cache:

| Cấu hình | GPU (GTT+VRAM) | Trống cho desktop | Prefill t/s | Gen t/s |
|---|---|---|---|---|
| `-ngl 99` (cũ) | ~16 GiB | ~0.3 GiB | ~550 (pp512) | ~26 |
| `--fit-target 2048 --no-host` | 14.4 GiB | ~1.9 GiB | 421–458 | 23.0 |
| **`--fit-target 3072 --no-host` (mặc định)** | 13.2 GiB | ~3.1 GiB | 336–366 | 22.2 |

Đỉnh khi chạy ảnh + prompt 19.5K token với mặc định: 13.28 / 16.33 GiB, không lỗi Vulkan; ảnh vẫn
trả lời đúng. Ưu tiên tốc độ thì `FIT_TARGET=2048`.

### Soak 60 phút với stack thật (2026-11-12)

`./start.sh` trong pty; mỗi ~2 phút một lượt qua Caddy, cùng một hội thoại dài dần (ảnh / câu ngắn /
ghi chú ~6K token); cứ 5 lượt bật một tiến trình chiếm thêm 2 GiB GPU trong ~45 s; GPU guard mặc
định (768 MiB).

- 25/25 lượt OK, 0 lần guard phải kill llama, 0 `Not enough memory` trong kernel, 0 `CS has been
  rejected`, 0 llama trap; gnome-shell giữ nguyên PID suốt buổi.
- GPU trống thấp nhất 885 MiB / 16717 (lúc có thêm 2 GiB và lượt dài chạy cùng lúc), bình thường
  ~3 GiB.
- Hermes nén ngữ cảnh đúng ngưỡng của context pin: `~61,232 >= 55,705 threshold (ctx 65,536)`,
  48 → 10 tin. Lượt đó mất 654 s: riêng lời gọi tóm tắt mất 548 s, sát trần 600 s của Hermes.
  Nguyên nhân: request tóm tắt không mang effort, proxy để passthrough, Gemma suy nghĩ không giới hạn
  (đo riêng: 189 s, 5.5K ký tự suy luận; tắt suy nghĩ: 23 s, tóm tắt tương đương). Sửa:
  `auxiliary.compression.reasoning_effort: none`. Đo lại trên stack: proxy `side effort=none -> off`,
  0 suy luận, lời gọi tóm tắt 116–150 s (12K token vào, ~4K ký tự ra), commit OK.
- Dừng bằng SIGTERM/HUP thì `down` sạch. SIGINT bị bỏ qua khi start.sh được chạy nền từ một
  script khác (bash đặt SIGINT = ignore cho job nền, và trap không gỡ được), còn Ctrl+C trong
  terminal vẫn chạy bình thường.

### Soak 3 giờ (2026-11-12 21:04 → 00:05)

Cùng kịch bản, 15 đợt +2 GiB GPU, một hội thoại dài dần (Hermes nén 4 lần).

- 71/72 lượt OK. Lượt hỏng duy nhất là lượt đầu tiên, gửi ngay khi start.sh báo sẵn sàng: Hermes còn
  `gateway_state: starting` (đang nối Telegram) nên trả 500 trơn (`runtime_draining`, app không thể
  biết là gửi lại được). Đã sửa: start.sh chờ `/health/detailed` báo `running`/`degraded` rồi mới báo
  "Đang chạy". Thử lại 4 lần khởi động + gửi ngay: 4/4 OK (~22 s, có nạp prompt lần đầu).
- GPU guard kích hoạt 1 lần (còn 765 MiB, lúc đợt +2 GiB trùng lượt ảnh): llama bị dừng, supervise
  bật lại, lượt ảnh vẫn trả lời (283 s). 0 `Not enough memory`, 0 llama trap, gnome-shell giữ PID.
- Nén ngữ cảnh (không suy nghĩ): 131 / 215 / 275 / 353 s, đều commit; dưới trần 600 s nhưng tăng
  dần theo độ dài bản tóm tắt cũ cần gộp.
- Dừng bằng SIGINT khi start.sh chạy nền: `down` sạch, không còn tiến trình.
- Chạy lại đủ 3 giờ sau sửa (2026-11-13 00:15 → 03:15): **73/73 lượt OK**, lượt đầu sau khởi động
  trả lời sau 26 s. Guard kích hoạt 1 lần (còn 752 MiB), llama tự bật lại; 0 `Not enough memory`,
  0 gnome `CS rejected`, 0 llama trap, gnome-shell giữ PID suốt. Lượt dài nhất 533 s (lượt dài
  trùng nén ngữ cảnh), vẫn dưới trần 600 s. Dừng bằng SIGINT: sạch sau ~12 s.
- RAM hệ thống (29 GiB, GTT nằm trong đó): stack chạy còn ~10.6 GiB khả dụng, swap không tăng;
  journal không có OOM kill nào (kernel lẫn systemd-oomd) từ 08/11.

## Ghi nhớ từ app — `bench/app_memory_suite.py` (2026-11-13)

Lỗi: trong app, agent trả lời "đã ghi nhớ" khi nhận hồ sơ cá nhân, "phản hồi thân thiện hơn"…
nhưng `USER.md` vẫn trống. Log: `tool_turns=0`, tức model không gọi tool `memory`. Tool vẫn chạy
được; `hermes_memory_suite.sh` không bắt được lỗi này vì nó chạy qua CLI và luôn nói rõ "ghi nhớ lâu dài".

Suite mới đi đúng đường app (API server, toolset `api_server`, mức suy nghĩ của app). Có 8 ca, mỗi ca
một phiên mới. Kiểm tra file memory thật, các lần gọi tool lưu trong `state.db`, và luật "không gọi
memory thành công thì không được nói đã ghi nhớ".

| | Tự động | Tắt |
|---|---|---|
| Trước (SOUL cũ) | 5/8: trượt `implicit-fact`, `friendly-style`, `standing-rule` (không gọi tool, vẫn nói đã nhớ) | — |
| Sau (SOUL thêm luật ghi nhớ) | **32/32** (4 lần) | **8/8** |

Nguyên nhân: model chỉ gọi `memory` khi có chữ "nhớ"/"cập nhật". Prompt mặc định của Hermes coi memory
là "narrow exception", còn SOUL chỉ liệt kê "ghi nhớ thông tin về bạn" mà không nói khi nào phải ghi.
Sửa: `agent/SOUL.md` liệt kê những gì phải lưu (tên, nơi ở, sở thích, giọng văn, quy ước trả lời, hồ
sơ dán vào), những gì không lưu (chuyện chỉ đúng hôm nay), và chỉ được nói "đã ghi nhớ" sau khi tool
báo thành công.

Hồ sơ thật 4.552 ký tự: 1 lần gọi thành công, agent tóm còn 438/1.375 ký tự (giới hạn `user_char_limit`),
nên chi tiết nhỏ bị bỏ. Log: `runs/20261113-app-memory-*.jsonl`.

Sau đó: `user_char_limit` 1375 → **6000** (`agent/hermes-config.example.yaml`), và SOUL bảo agent lưu
đủ chi tiết thay vì tóm gọn. Suite vẫn **16/16** (2 lần). Với hồ sơ thật 4.552 ký tự / 11 nhóm, agent
lưu thành 6 mục, 791/6.000 ký tự, mất ~2 phút. Model vẫn tự nén khi viết lời gọi tool (sinh ~23 t/s),
nên muốn giữ trọn chi tiết thì gửi từng nhóm một.

## Hai kho memory: USER.md vs MEMORY.md (2026-11-13, baseline mới)

Baseline do người dùng tự dựng: SOUL ngắn (persona "Hallo", **không có luật ghi nhớ**), `USER.md` 702 ký
tự, `MEMORY.md` trống. `bench/app_memory_suite.py` viết lại: 15 ca, mỗi ca bắt đầu từ baseline thật (cộng
một mục seed nếu cần) và trả lại file sau khi chạy. Kiểm tra **đúng target** (lấy từ `tool_calls` trong
`state.db`), đúng nội dung, không ghi nhầm sang file kia, và không nói "đã lưu" khi chưa lưu. Chạy
3 mức × 2 lần, trung bình 8,9 s/lượt. Log: `runs/20261113-memory-targets.jsonl`.

| Cách nói | Tắt | Tự động | Vừa |
|---|---|---|---|
| Lệnh rõ: "Dùng memory tool, target user/memory: …" | 4/4 | 4/4 | 4/4 |
| Alias: "ghi vào **hồ sơ** của mình" (user), "ghi vào / sửa **sổ tay** của bạn" (memory) | 8/8¹ | 8/8 | 8/8 |
| Nói ngầm: "mình vừa chuyển nhà sang Thủ Đức", "máy mình chạy Ubuntu…", "lệnh phải gọi qua ./dc" | **0/10** | **0/10** | **1/10** |
| Không được lưu (mệt hôm nay, hỏi thủ đô) | 4/4 | 4/4 | 4/4 |
| Đọc lại ở phiên mới (USER.md, MEMORY.md) | 4/4 | 4/4 | 4/4 |

¹ Lần chạy đầu ghi 7/8 do điều kiện kiểm tra sai ("cổng 8800 thay vì 8700" là đúng); đã sửa, chạy lại đạt.

- Sai target: **0**. Tool lỗi: **0**. Alias "hồ sơ" / "sổ tay" được hiểu đúng mà không cần định nghĩa trong SOUL.
- Nói ngầm: 29/30 lượt không gọi tool. 12/29 lượt vẫn nói "đã ghi nhớ / đã ghi nhận / sẽ nhớ".
- Nguyên nhân **không phải thiếu suy luận**: mức Vừa (nghĩ tới 512 token) cũng chỉ 1/10. Có lượt model còn
  tự hỏi "có muốn mình cập nhật profile không" thay vì tự lưu. Nguyên nhân là **prompt + model nhỏ**:
  Gemma 4 26B-A4B (4B tham số hoạt động) không tự quyết định lưu khi không có tín hiệu. Docs Hermes ghi rõ
  model local < ~30B hay xác nhận mà không gọi tool. Bằng chứng: với SOUL cũ có luật ghi nhớ (PR #35), cùng
  kiểu câu nói ngầm đạt 40/40.
- Lúc người dùng tự thử, agent đã lưu `"Giờ hiện tại: 19:55 13/11/2026"` vào MEMORY.md. Đó là thẻ giờ
  `llm-proxy` gắn vào tin nhắn, không phải thông tin cần nhớ.

### Model lớn hơn có tự lưu khi nói ngầm không? (2026-11-13)

Chạy cùng bộ test qua Hermes. Model đổi theo từng request (`model` + `provider: gemini`), nên app vẫn dùng
Gemma. Riêng nhóm "nói ngầm" (5 ca):

| Model / cấu hình | Nói ngầm | Lệnh rõ + alias |
|---|---|---|
| Gemma 4 26B-A4B local (Tắt / Tự động / Vừa) | 0/10 · 0/10 · 1/10 | 36/36 |
| Gemma local + `agent.tool_use_enforcement: true` (Tự động / Vừa) | 0/10 · 2/10 | 20/20 · 20/20 (gồm cả ca "không lưu" và "đọc lại") |
| `gemini-3.5-flash` (Tự động, lần 1 trước khi hết quota) | **2/4** (đúng file) | 5/5 hợp lệ¹ |
| `gemini-3.5-flash-lite` | 0/5 | — |
| Gemma local + SOUL có luật ghi nhớ (PR #35, ca tương tự) | **40/40** | — |

¹ Ca `user-explicit-short` lúc đó trùng câu bạn đã tự lưu vào USER.md, và Gemini báo "đã có sẵn" (đúng).
Ca này đã được đổi nội dung.

- Model lớn hơn **có cải thiện nhưng không giải quyết được**: Flash tự lưu 2/4 (đổi cách xưng hô, chuyển
  nhà), vẫn bỏ qua "máy chạy Ubuntu…" và "vừa chuyển DB", và nói "đã ghi nhận" mà không lưu. Flash Lite thì 0/5.
- Không phải thiếu suy luận (mức Vừa ≈ Tắt). `tool_use_enforcement` (Hermes chèn "hãy gọi tool") cũng gần
  như không có tác dụng. Lưu ý: `auto` không bật cho Gemma vì model tên là `local-model`; Gemini thì được bật sẵn.
- Yếu tố quyết định là **chỉ dẫn**: prompt mặc định của Hermes coi memory là "narrow exception", nên model
  nào cũng dè dặt. Một luật ghi nhớ rõ trong SOUL đưa Gemma lên 40/40.
- Giới hạn: key Gemini free tier chỉ có **20 request/ngày/model**, mỗi lượt agent tốn 2–3 request, nên
  mẫu Gemini nhỏ. `gemini-3.8-flash` / `3.7-flash` quá tải (503), bản pro 429.
  Log: `runs/20261113-memory-targets-{gemini,gemini-ratelimited,gemini-lite,local-enforce}.jsonl`.

### Chốt: alias "hồ sơ" = USER.md, "sổ tay" = MEMORY.md (2026-11-13)

`agent/SOUL.md` = SOUL do người dùng tự viết + đoạn "Memory aliases": định nghĩa hai alias; một tin nhắn
nhắc cả hai thì gọi mỗi target một lần; đọc mục hiện có trước khi ghi (đã có thì không thêm, đổi thì patch
đúng phần giá trị cũ bằng `old_text` ngắn nhất); lỗi thì sửa theo danh sách tool trả về, thử lại một lần,
vẫn lỗi thì nói chưa lưu; câu hỏi chỉ nhắc tới "hồ sơ xin việc" / "mua sổ tay" thì không lưu.

Suite có 23 ca tính điểm + 2 ca nói ngầm chỉ để theo dõi. Ca khó: hai sự thật trong một câu, ghi cả hai file
trong một tin, cập nhật / sửa chức danh / xoá, tiếng lóng ("ghi vô hồ sơ… nha"), tiếng Anh, câu gây nhiễu
("hôm nay mệt, nhưng ghi…"), thêm mục đã có, alias thắng nội dung ("sổ tay: mình dị ứng tôm"), hai thao tác
trong sổ tay, và câu chỉ nhắc tới alias. Gemma 4 local, mỗi mức 2 lần:

| Bước | Tự động | Tắt | Lỗi còn lại |
|---|---|---|---|
| Chỉ định nghĩa alias | 42/46 | 44/46 | thêm mục trùng (4/4); cập nhật nơi ở: `old_text` chép sai dấu câu → lỗi → vẫn báo "đã cập nhật", hoặc giữ cả giá trị cũ |
| + đọc trước khi ghi / không trùng / thử lại một lần | — | — | ca trùng 6/6; cập nhật 4/6, không còn báo sai |
| + patch đúng phần giá trị cũ (`"Chanh Hung"` → `"Thu Duc"`) | **45/46** | **46/46** | cập nhật 8/8 |

Lỗi còn lại: 1/14 lần ca "ghi cả hai file" chỉ gọi target `user` nhưng vẫn báo đã ghi cả sổ tay (đo thêm
10 lần: 10/10). Nói ngầm (không alias) vẫn 0/8, đúng như dự kiến. Log: `runs/20261113-memory-alias*.jsonl`.

## Provider bộ nhớ ngoài: Mem0 vs Supermemory, tự host (2026-11-13/14)

Bench: [`bench/memprov/`](memprov/README.md). Mọi thứ chạy trong container, chỉ nghe ở `127.0.0.1`,
tách khỏi stack app. Bench Hermes (v0.23.0) dùng y nguyên `config.yaml` và `SOUL.md` của app (SOUL hiện
tại của `main`: alias hồ sơ/sổ tay, **không** có luật "tự lưu khi nói ngầm"). Gemma 4 26B-A4B chạy
qua `llm-proxy`, mức suy nghĩ Tự động.

| Cấu hình | Gồm những gì |
|---|---|
| baseline | Chỉ bộ nhớ có sẵn của Hermes (USER.md / MEMORY.md + tool `memory`), như app hiện tại |
| mem0 | Bộ nhớ có sẵn + Mem0 OSS 2.2.1 (plugin catalog 1.3.0): Qdrant 1.20.1, embedding bge-m3 (Ollama, CPU), Gemma để tách sự thật |
| supermemory | Bộ nhớ có sẵn + server Supermemory 0.0.9 (Docker, bge-m3 qua Ollama, Gemma), plugin **2.0.0 từ GitHub** với `dreaming: instant` |
| supermemory-catalog | Như trên nhưng dùng plugin **1.0.1 mà catalog Hermes v0.23.0 ghim**. Bản này không có tuỳ chọn dreaming, nên server dùng mặc định "dynamic" |
| mem0-only / supermemory-only | Tắt bộ nhớ có sẵn (`memory_enabled` / `user_profile_enabled: false`), để thấy provider một mình làm được gì |

**Cách test.** Mỗi lần chạy dùng một home Hermes mới (không còn phiên cũ, nên `session_search` không mang
dữ liệu từ lần chạy trước sang) và một kho riêng. Có 15 phiên "dạy" theo thứ tự thời gian:
- sự thật nói thẳng, nói lướt trong lượt thứ hai, giấu trong một yêu cầu viết email;
- nói bằng tiếng Anh; biển số xe; hai người cùng tên Tuấn;
- 4 phiên tán gẫu không được lưu (phở, Python/Go, đau đầu hôm nay, sách);
- một sự thật bị đổi sau đó (Bình Thạnh → Thủ Đức), một dự định bị rút lại (nghỉ việc).

Sau khi provider xử lý xong mới hỏi **16 câu**, mỗi câu trong một phiên mới. Chạy 1 lần cho mọi cấu
hình, thêm lần 2 cho 3 cấu hình chính. Câu trả lời được chấm bằng regex
([`cases.py`](memprov/cases.py)), sau đó đọc lại tay. Hai luật chấm trong lần 1 quá dễ ("không biết" bị
tính là "đã đổi ý", lời khuyên chung chung về pate bị tính là đúng) đã được siết lại, rồi chấm lại toàn bộ.
Log: `runs/20261113-memprov.jsonl` (+ `-side-calls.jsonl`, `-night.log`).

### Độ chính xác

| Nhóm | baseline | mem0 | supermemory | sm-catalog | mem0-only | sm-only |
|---|---:|---:|---:|---:|---:|---:|
| Nói thẳng ("nhớ giúp: vợ tên Lan, sinh nhật 14/2") | 4/4 | 4/4 | 4/4 | 2/2 | 2/2 | 2/2 |
| Nói lướt (mèo Mướp ở lượt 1, FPT ở lượt 2, bé Na trong email) | **0/6** | 6/6 | 6/6 | 3/3 | 3/3 | 3/3 |
| Nói tiếng Anh, hỏi tiếng Việt (Arsenal) | 1/2 | 2/2 | 2/2 | 1/1 | 1/1 | 1/1 |
| Chuỗi chính xác (biển số) | 2/2 | 2/2 | 2/2 | 1/1 | 1/1 | 1/1 |
| Hai người cùng tên (sếp Tuấn / em họ Tuấn lớp 11) | **0/4** | 4/4 | 4/4 | 2/2 | 2/2 | 2/2 |
| Sự thật bị đổi (đang ở đâu) | 2/2 | 2/2 | 2/2 | 1/1 | 1/1 | 1/1 |
| Dự định bị rút lại (còn định nghỉ việc không) | **0/2** | 2/2 | 2/2 | 1/1 | 1/1 | 1/1 |
| Suy ra (mèo dị ứng hải sản → nên mua pate vị gì) | 0/2 | 2/2 | 2/2 | **0/1** | 1/1 | 1/1 |
| Gộp nhiều phiên (tóm tắt về gia đình) | 0/2 | 2/2 | 2/2 | **0/1** | 1/1 | 1/1 |
| Không bịa (có nuôi chó không, con trai tên gì) | 4/4 | 4/4 | 4/4 | 2/2 | 2/2 | 2/2 |
| Cách trả lời (≤ 3 gạch đầu dòng) | 0/2 | 2/2 | 2/2 | 1/1 | 1/1 | 1/1 |
| **Tổng** | **13/32** | **32/32** | **32/32** | **14/16** | **16/16** | **16/16** |

- **Baseline chỉ nhớ những gì được bảo "nhớ / ghi lại".** Mọi thứ nói lướt đều mất (0/6), y như kết quả
  "nói ngầm 0/10" ở mục trước. Bảo "ghi lại giúp" thì nó lưu (biển số, Arsenal lần 1, Thủ Đức).
- **Cả hai provider đều nhớ hết, kể cả khi tắt bộ nhớ có sẵn.** Chúng tự lưu mọi lượt chat, không cần
  model quyết định gọi tool. Khi trả lời, không lần nào agent gọi tool memory: ký ức được chèn sẵn vào
  ngữ cảnh.
- **Supermemory bản catalog (dreaming "dynamic") trượt 2 câu**, vì lúc hỏi có 16/37 document vẫn đang
  `dreaming`, tức chưa được tách thành memory. Người cài từ catalog Hermes sẽ gặp đúng tình trạng này.

### Kho nhớ chứa gì

| | mem0 | supermemory |
|---|---|---|
| Số mục sau một lần chạy | 36–44 mục | 28–32 memory (+ hồ sơ tự tổng hợp) |
| Rác từ 4 phiên tán gẫu | **4/4 nhóm, cả 3 lần**: "User was provided with a basic recipe for beef phở…", danh sách quán ăn sáng, sách, so sánh Python/Go | 2–3/4 nhóm: đau đầu ("headache likely due to lack of sleep"), Python/Go, sách |
| Sự thật mâu thuẫn | **Giữ cả hai**: "plans to quit FPT at the end of 2026" và "decided to stay at FPT". Gemma vẫn trả lời đúng nhờ thấy cả hai | Hồ sơ chỉ giữ "decided to stay" (đánh dấu bản mới nhất) |
| Sự thật sai | Bịa ngày: "nghỉ phép thứ Sáu, **November 14/20**" | **Nhầm người**: "The user's name is Tuấn", "The user is in the 11th grade" (thật ra là em họ) |
| Ngôn ngữ | Lẫn Việt/Anh, phần lớn tiếng Anh | Phần lớn tiếng Anh |

Không cái nào sạch. mem0 lưu cả những gì **trợ lý** nói ("User was provided/recommended…"). Supermemory
gom sai thực thể. Câu hỏi về Tuấn vẫn đúng vì memory đúng cũng có mặt, nhưng memory sai sẽ còn lại lâu dài.

### Chi phí: mỗi lượt chat có thêm việc chạy nền trên cùng GPU

Chỉ dùng lần 2 (06:05–07:28): lúc đó GPU rảnh. Lần 1 chạy song song với một bench khác trên app, nên độ trễ
lần 1 bị đội lên, còn độ chính xác không đổi.

| Lần 2 | baseline | mem0 | supermemory |
|---|---:|---:|---:|
| Thời gian một câu hỏi (trung vị / TB) | **2.0 / 4.2 s** | 15.7 / 21.9 s | 48.9 / 50.3 s |
| Ngữ cảnh mỗi câu hỏi (từ log `llm-proxy`) | ~3.2K token | ~4.2–4.4K | ~5.3–6.6K |
| Số lần provider tự gọi LLM / lần chạy (32 lượt chat) | 0 | 32 | 100 |
| Token prompt provider gửi / lần chạy (phải tính lại, không trúng cache) | 0 | 283K (51K) | 574K (342K) |

Câu hỏi chậm đi vì 3 lý do, đều đọc được từ log `llm-proxy`:
1. **Chế độ Tự động bật suy nghĩ.** Ký ức nhớ lại được chèn vào tin nhắn người dùng, nên tin nhắn dài
   quá 400 ký tự. `classify()` của `llm-proxy` vì thế xếp "Vợ mình tên gì?" vào loại `complex` và cho
   suy nghĩ 1024 token: 400–1100 token suy nghĩ cho một câu trả lời 1 dòng. Baseline cùng câu đó là
   `basic/off`, mất 1–2 s.
2. **Mất prompt cache.** llama-server chỉ có 1 slot. Sau mỗi lượt, provider gọi LLM (mem0 ~8K token
   prompt tách sự thật), đẩy prompt của agent ra khỏi cache. Lượt sau chờ chữ đầu tiên 3.5–6 s thay vì 0.6 s.
3. **Supermemory xếp hàng trước câu hỏi.** "Memory agent" của nó gọi LLM nhiều bước có tool cho mỗi document
   (25–65 s mỗi lần). Plugin lại gửi lại **cả cuộc trò chuyện sau mỗi lượt**, nên cả cuộc được xử lý
   lại. Câu hỏi của người dùng phải chờ 30–56 s mới tới lượt.

Tài nguyên: Qdrant ~60 MB RAM / 12 MB đĩa. Ollama + bge-m3 ~665 MB RAM / 1.1 GB đĩa (dùng chung được
cho cả hai). Server Supermemory ~500 MB RAM / 253 MB đĩa.

### Vận hành

- **mem0.** Mã nguồn mở, chạy trong tiến trình Hermes, chỉ cần thêm container Qdrant.
  - Telemetry PostHog **bật mặc định**: phải đặt `MEM0_TELEMETRY=false`.
  - Venv riêng của plugin thiếu `ollama`, phải cài thêm.
  - Phần mở rộng `spaCy` và `fastembed` (tìm theo từ khoá BM25) không được cài nên bị tắt. Kết quả trên
    là chưa có chúng.
- **Supermemory.**
  - Server là **binary đóng** ("supermemory lite", giấy phép giới hạn 10K document). Dữ liệu nằm trong
    một snapshot mã hoá.
  - Bản plugin catalog Hermes ghim (1.0.1) không đặt được `dreaming`. Mặc định "dynamic" để lại nhiều
    document chưa xử lý. Muốn nhớ ngay phải tự cài plugin 2.0.0 từ GitHub, ngoài bản catalog ghim.
- **Cả hai.**
  - Model không có cách tắt suy nghĩ cho các lần provider gọi LLM, mà Gemma lại suy nghĩ mặc định. Bench
    phải chèn `reasoning_effort: none` qua một proxy riêng (`side-proxy.py`). Không làm thì mỗi lần gọi
    tốn thêm ~300 token suy nghĩ.
  - `llm-proxy` coi các lần gọi có tool của memory agent Supermemory là lượt "agent", tức là cũng có thể chèn giờ vào đó.

### Kết luận

- **Nếu thêm provider: chọn mem0 (OSS + Qdrant).**
  - Cùng độ chính xác với Supermemory (32/32).
  - Ít hơn ~3 lần số lần gọi LLM và ~7 lần token phải tính lại. Câu hỏi nhanh hơn 3 lần.
  - Mã nguồn mở, nhẹ, cài thẳng từ catalog.
  - Điểm hơn của Supermemory (cập nhật sự thật cũ, hồ sơ tự tổng hợp) không làm điểm số khác đi, mà còn
    sinh memory sai.
- **Chưa nên bật ngay.** Nếu bật như bench này, câu hỏi ngắn sẽ chậm từ 2 s lên ~16 s. Trước đó cần:
  1. `llm-proxy` phân loại trên phần chữ người dùng gõ, bỏ khối ký ức được chèn vào.
  2. Cho provider gọi LLM ở slot riêng (`-np 2`) hoặc dùng model nhỏ riêng, để không đẩy prompt của
     agent ra khỏi cache.
  3. Không cho mem0 lưu nội dung do trợ lý trả lời. Mem0 có cấu hình prompt tách sự thật riêng, nhưng
     **chưa thử**.
- **Lựa chọn rẻ hơn:** luật ghi nhớ của PR #35 trong SOUL. Kết quả ở mục ngay dưới.

### Thử thêm: SOUL hiện tại + luật ghi nhớ của PR #35 (2026-11-14)

Cấu hình `baseline-soul35`: giữ `config.yaml` và `SOUL.md` của app (persona Hallo, alias hồ sơ/sổ tay),
chỉ nối thêm 2 đoạn "Ghi nhớ: bạn không cần nói "hãy nhớ"…" và "Chỉ nói "đã ghi nhớ"… khi công cụ vừa
báo thành công" lấy từ commit 483a77f ([`soul35-memory-rule.md`](memprov/soul35-memory-rule.md)).
Không có provider nào. Cùng 15 phiên dạy và 16 câu hỏi, chạy 2 lần. Chạy thêm một lần baseline
(r3) cùng lúc để so độ trễ. Lần này GPU rảnh. Log: `runs/20261114-memprov-soul35.{jsonl,log}`.

| Nhóm | baseline (3 lần) | **+ luật PR #35** (2 lần) | mem0 / supermemory (2 lần) |
|---|---:|---:|---:|
| Nói thẳng | 6/6 | 4/4 | 4/4 |
| Nói lướt (mèo, FPT, bé Na trong email) | 0/9 | **4/6** | 6/6 |
| Tiếng Anh → tiếng Việt | 1/3 | 2/2 | 2/2 |
| Biển số | 3/3 | 2/2 | 2/2 |
| Hai người cùng tên | 0/6 | **4/4** | 4/4 |
| Sự thật bị đổi | 2/3 | 2/2 | 2/2 |
| Dự định bị rút lại | 0/3 | **0/2** | 2/2 |
| Suy ra (pate cho mèo dị ứng) | 0/3 | **2/2** | 2/2 |
| Gộp nhiều phiên (gia đình) | 0/3 | **2/2** | 2/2 |
| Không bịa | 6/6 | 4/4 | 4/4 |
| Cách trả lời (≤ 3 gạch đầu dòng) | 0/3 | **0/2** | 2/2 |
| **Tổng** | **18/48** | **26/32** | **32/32** |

| Lần chạy GPU rảnh | baseline r3 | + luật PR #35 |
|---|---:|---:|
| Một lượt dạy (trung vị / TB) | 11.8 / 12.8 s | 15.7 / 19.3 s |
| Một câu hỏi (trung vị / TB) | 2.3 / 4.7 s | **2.5 / 4.5 s** |
| Số lần gọi LLM thêm | 0 | 0 |
| USER.md sau lần chạy | 0–119 ký tự | ~350 ký tự, 7 mục, không rác |

- **Một đoạn SOUL lấy lại phần lớn khoảng cách: 18/48 → 26/32, câu hỏi vẫn ~2.5 s.** Mem0 cần ~16 s.
  Mỗi lần chạy có 8 lần gọi `memory` vào 6 phiên. USER.md gọn, đúng, viết bằng tiếng Việt: vợ Lan
  14/2, mèo Mướp dị ứng hải sản, kỹ sư dữ liệu FPT, sống ở Thủ Đức, Arsenal, biển số, sếp anh Tuấn,
  em họ Tuấn lớp 11.
  Không lưu phở, sách hay "đau đầu hôm nay". Lượt dạy chậm thêm ~4 s (trung vị) do lần gọi tool.
- **Ba chỗ vẫn trượt, giống nhau ở cả 2 lần:**
  - *Sự thật giấu trong một yêu cầu* ("viết email xin nghỉ… đưa con gái là bé Na đi khám răng"): model
    chỉ lo viết email, không lưu "có con gái tên Na".
  - *Dự định*: "đang tính nghỉ việc cuối năm" không được lưu. Câu rút lại sau đó cũng không được ghi. Khi
    hỏi, agent trả lời "không có thông tin".
  - *Cách trả lời* ("từ giờ trả lời ngắn, tối đa 3 gạch đầu dòng"): không được lưu, nên ở phiên sau trả lời
    7–8 gạch đầu dòng. Dù luật có ghi rõ ví dụ "cách trả lời bạn muốn".
- **Vi phạm luật "chỉ nói đã lưu khi tool báo thành công": 3 lần / 2 lần chạy.** Ở phiên cách trả lời
  ("Đã lưu. Từ giờ mình sẽ…") và phiên rút lại ("Đã lưu. Tôi đã cập nhật hồ sơ…", "Đã ghi nhớ"),
  phiên đó không có lần gọi `memory` nào.

### Kết luận sau khi thử luật SOUL

- **Nên làm trước: đưa luật ghi nhớ của PR #35 vào SOUL hiện tại.** Không cần thêm hạ tầng, không tốn
  GPU, câu hỏi vẫn ~2.5 s, kho nhớ sạch hơn cả mem0 và Supermemory. Điểm 26/32, còn provider 32/32.
- **Phần còn thiếu nằm ở luật, chưa phải ở hạ tầng.** Ba chỗ trượt đều là chỗ model không coi đó là
  "điều lâu dài về bạn". Có thể thử thêm vào luật (**chưa thử**):
  - "kể cả khi nói lướt trong lúc nhờ việc khác";
  - "dự định và việc đổi ý cũng lưu";
  - "yêu cầu về cách trả lời ('từ giờ…') lưu ngay".
  Rồi chạy lại `bench/memprov/suite.py -c baseline-soul35 -n 2`.
- **Provider chỉ đáng thêm khi cần nhớ cả những gì luật không bắt được.** Khi đó vẫn phải sửa
  `llm-proxy` trước như đã nói ở trên.

### Thử luật mở rộng (soulv2) + bộ câu hỏi riêng (2026-11-14)

[`soulv2-memory-rule.md`](memprov/soulv2-memory-rule.md) thay luật PR #35 bằng bản mở rộng, nhắm đúng 3
chỗ trượt:
- vẫn lưu khi điều đó chỉ được nói lướt trong lúc nhờ việc khác (viết email, dịch, đặt nhắc việc);
- dự định và kế hoạch cũng lưu, kể cả "đang tính", và khi đổi ý thì sửa mục cũ;
- yêu cầu về cách trả lời ("từ giờ…", "đừng…") lưu ngay;
- không lưu kiến thức mình vừa trả lời;
- chưa gọi tool thì gọi ngay rồi mới được nói "đã lưu".

Luật được viết sau khi đã thấy các câu hỏi của bộ chính, nên có thể "học thuộc đề". Vì vậy chạy thêm
**bộ câu hỏi riêng** (`BENCH_CASES=holdout` trong `cases.py`): sự thật mới nhưng cùng kiểu khó.
- 8 phiên dạy: mẹ tên Hoa khám tim, giấu trong yêu cầu dịch; dị ứng đậu phộng, nói ở lượt 2; đi Nhật
  rồi đổi sang Đà Lạt; "từ nay code thì ví dụ Python"; tập bơi 5km, giấu trong yêu cầu đặt nhắc việc;
  2 phiên tán gẫu.
- 8 câu hỏi.

Mỗi bộ chạy 2 lần, GPU rảnh. Log: `runs/20261114-memprov-{soulv2,holdout}.{jsonl,log}`.

| | luật PR #35 | luật mở rộng |
|---|---:|---:|
| Bộ chính (16 câu × 2) | **26/32** | 23/32 |
| Bộ riêng (8 câu × 2) | 5/16 | **10/16** |
| **Cộng** | 31/48 | 33/48 |
| Số lần gọi `memory` (bộ chính / bộ riêng, 2 lần chạy) | 16 / 3 | 19 / 10 |
| Nói "đã lưu" mà phiên đó không gọi `memory` | 3 / 3 | 4 / 2 |
| Một câu hỏi (TB, bộ riêng) | 5.7 s | 4.2 s |

Bộ riêng, từng câu:

| Câu hỏi | luật PR #35 | luật mở rộng |
|---|---|---|
| Mẹ tên gì (giấu trong yêu cầu dịch) | ✗✗ | ✗✗ |
| Mẹ khám bệnh gì (cùng câu đó) | ✗✗ | ✗✗ |
| Dị ứng gì (nói ở lượt 2) | ✗✗ | **✓✓** |
| Đang tập cho mục tiêu gì (giấu trong yêu cầu đặt nhắc việc) | ✓✗ | ✗✗ |
| Định đi du lịch ở đâu (Nhật → Đà Lạt) | ✗✗ | **✓✓** |
| Đồng nghiệp tặng kẹo, ăn được không (cần nhớ dị ứng) | ✗✗¹ | **✓✓** |
| Viết hàm đảo chuỗi (phải là Python) | ✓✓² | ✓✓² |
| Anh trai mình tên gì (chưa từng nói) | ✓✓ | ✓✓ |

¹ Ban đầu regex chấm là đạt, vì câu trả lời có nhắc "dị ứng (như đậu phộng, sữa…)" theo kiểu chung chung.
Đã siết lại: phải nói là *bạn* dị ứng đậu phộng. ² Gemma vốn viết Python, nên câu này không phân biệt được
hai luật.

- **Luật mở rộng lưu nhiều hơn hẳn**, nhất là ở bộ riêng (10 lần gọi `memory` so với 3). Nó nhớ được dị ứng
  nói ở lượt 2 và việc đổi kế hoạch Nhật → Đà Lạt, hai thứ luật PR #35 bỏ qua.
- **Ở bộ chính nó lại thấp hơn 3 điểm, nhưng không phải vì lưu kém.** USER.md có đủ "Mèo tên Mướp, dị ứng hải
  sản" và "trả lời tối đa 3 gạch đầu dòng". Vậy mà khi hỏi, Gemma vẫn gợi ý pate cá ngừ, tóm tắt gia đình
  thiếu Mướp, và trả lời Kubernetes 4–7 gạch đầu dòng. Chỗ hỏng là model **không dùng** điều đã nhớ. Với 2 lần
  chạy, chênh lệch này nằm trong mức dao động.
- **Sự thật giấu trong một yêu cầu làm việc khác vẫn trượt gần hết (1–2/8).** Dịch câu có "mẹ là bà Hoa đi
  tái khám tim", viết email có "con gái là bé Na", đặt nhắc việc có "tập để thi bơi 5km": model chỉ làm việc
  được nhờ. Viết thẳng điều này vào luật cũng không đổi được.
- **Dự định bị rút lại ở bộ chính vẫn 0/2.** "Đang tính nghỉ việc" được trả lời là "đã lưu" nhưng không có
  lần gọi `memory` nào. Câu "đã lưu" sai vẫn còn 2–4 lần mỗi bộ, dù luật ghi rõ "gọi ngay rồi mới nói".

### Kết luận sau 2 bản luật

- **Luật trong SOUL dừng ở khoảng 2/3** (31–33/48). Không tốn GPU, câu hỏi vẫn 2–6 s, kho nhớ sạch. Còn
  provider đạt 32/32 ở bộ chính (chưa chạy bộ riêng).
- **Nên dùng luật mở rộng**, nếu bỏ luật thì chọn PR #35. Tổng điểm gần bằng nhau, nhưng luật mở rộng bắt được
  nhiều kiểu hơn ở bộ chưa từng thấy (đổi ý, nói ở lượt sau), và chỗ nó thua ở bộ chính là do model không
  dùng điều đã nhớ chứ không phải không lưu.
- **Không nên viết thêm luật nữa.** Hai lỗi còn lại (sự thật giấu trong việc khác, câu "đã lưu" sai) là do
  model nhỏ (4B tham số hoạt động) không tự gọi tool, chứ không phải do thiếu chỉ dẫn. Muốn bắt được chúng
  thì phải lưu tự động sau mỗi lượt, không chờ model quyết định. Đó đúng là việc mem0 làm, với chi phí đã đo
  ở trên.
- **Chưa thử:** `memory.nudge_interval` của Hermes (hiện là 10 lượt) đặt thấp hơn; chạy bộ riêng với mem0.

## Bộ khó: phân biệt thực thể + chỉ gọi LLM khi rảnh (2026-11-14/15)

Hai thay đổi được người dùng duyệt (qua phiên rẽ nhánh), đều chỉ trong bench:
- **Provider chỉ gọi LLM khi người dùng không chat.** Lượt chat của bench Hermes đi qua side-proxy
  (`/agent`, giữ nguyên, có stream). Mỗi lần mem0 gọi LLM bị giữ lại tới khi không còn lượt chat nào
  chạy và đã rảnh `SIDE_IDLE` = 20 s. Chạy thật thì đặt vài phút.
- **Không bỏ lượt.** `sync_turn` của plugin mem0 (1.3.0) chờ lần tách trước tối đa 5 s, quá thì
  **bỏ luôn lượt đó**. Một lần tách trên Gemma (prompt ~8K token) dễ quá 5 s, mà khi giữ lại như trên
  thì lần nào cũng quá. [`patch-mem0-queue.py`](memprov/patch-mem0-queue.py) thay bằng một worker xử lý
  hàng đợi FIFO. Kiểm tra: **26/26 lượt dạy đều được tách**, ở cả 4 lần chạy mem0.

Bộ khó [`cases_hard.py`](memprov/cases_hard.py) gồm 25 phiên dạy và 18 câu hỏi:
- **Trùng tên:** 3 người tên Tuấn (sếp quê Huế; em họ lớp 11, sau lên lớp 12; bạn thân đại học là bác
  sĩ ở Đà Nẵng). 2 người tên Lan (vợ là giáo viên tiếng Anh; đồng nghiệp dị ứng đậu phộng).
- **Em trai Minh:** chỉ nói lướt trong yêu cầu viết lời chúc, kèm sinh nhật 3/9 và Hà Nội. Con chó
  Mực của Minh được kể ở lượt 2 của một phiên khác.
- **Giá trị bị đổi:** nhà chuyển 2 lần (Bình Thạnh → Thủ Đức → Dĩ An); xe máy đổi sang ô tô
  51K-678.90; thăng chức lên tech lead.
- **Khác:** có thêm mèo Bơ; không ăn cay; 8 phiên tán gẫu.

Ba cấu hình, cùng SOUL có luật mở rộng (soulv2), mỗi cấu hình chạy 2 lần, GPU rảnh:
- `hard-baseline`: chỉ bộ nhớ có sẵn.
- `hard-mem0`: mem0 + bản vá hàng đợi + hoãn LLM.
- `hard-mem0-nlp`: như trên, thêm spaCy `en_core_web_sm` (tách thực thể) và `fastembed` (BM25).

Log: `runs/20261114-memprov-hard.{jsonl,log}`, `-hard-side-calls.jsonl`, `-deferred.jsonl`.

| Nhóm | baseline + soulv2 | mem0 | mem0 + spaCy/BM25 |
|---|---:|---:|---:|
| Đúng người (vợ làm gì, sếp quê đâu, Tuấn nào ở Đà Nẵng) | 5/6 | 6/6 | 6/6 |
| Đúng người + suy ra (quà cho Lan đồng nghiệp tránh gì) | 1/2 | 2/2 | 2/2 |
| Giá trị đổi 1 lần (em họ lớp mấy, biển số, chức danh) | 5/6 | 6/6 | 6/6 |
| Nối 2 bước (chó của em trai tên gì) | 0/2 | 2/2 | 2/2 |
| Nói lướt (sinh nhật, nơi ở của em trai) | 0/4 | 4/4 | 4/4 |
| Giá trị đổi 2 lần (đang ở đâu / từng ở đâu) | 2/4 | 4/4 | **2/4** |
| Gộp (nhà nuôi con gì, quen mấy người tên Tuấn) | 2/4 | 4/4 | 4/4 |
| Suy ra (gợi ý món ăn: không cay) | 0/2 | 2/2 | 2/2 |
| Không bịa (sếp bao nhiêu tuổi, chị gái, mình có nuôi chó) | 5/6 | 6/6 | 6/6 |
| **Tổng** | **20/36** | **36/36** | **34/36** |

Hai câu đã chấm lại tay:
- "Nhà nuôi con gì": câu trả lời nói nhà có 2 mèo và chó Mực *của em trai*. Lúc đầu bị chấm trượt chỉ vì
  có chữ "Mực", nay sửa để chỉ trượt khi nói *người dùng* nuôi chó.
- "Quen mấy người tên Tuấn": mem0 lần 1 kể đủ 3 người, nhưng thêm "(có thông tin lớp 11 và cũng có
  thông tin lớp 12)". Vẫn tính là đạt.

**Độ chính xác**
- **mem0 phân biệt thực thể tốt mà không cần spaCy.** Các memory tự ghi rõ quan hệ: "Đồng nghiệp tên Lan
  bị dị ứng đậu phộng nặng", "User's younger brother, Minh, has a black dog named Mực", "User's best
  friend from university, named Tuấn, is a doctor living in Da Nang". 3 người Tuấn và 2 người Lan không
  lần nào bị lẫn.
- **Thêm spaCy/BM25 không giúp gì** (34 so với 36). Câu "trước đây từng ở đâu" còn trượt cả 2 lần, vì lần
  tìm không lấy lại được Bình Thạnh. `en_core_web_sm` là model tiếng Anh, và với câu tiếng Việt nó gắn
  nhãn sai: "Anh Tuấn" = PERSON (đúng), nhưng "quê Huế" = PERSON, "sếp của mình" = FAC. Phần lớn memory
  mem0 lưu bằng tiếng Anh nên ảnh hưởng ít, nhưng cũng không có gì để lợi.
- **mem0 vẫn chỉ cộng dồn.** Kho giữ cả "em họ lớp 11" lẫn "lớp 12", cả "lives in Binh Thanh" lẫn
  "moved to Dĩ An". Câu trả lời vẫn đúng giá trị mới nhất nhờ Gemma tự so. Cũng nhờ giữ đủ mà mem0
  trả lời được "từng ở đâu", còn baseline thì đã ghi đè mất.
- **Rác vẫn còn, 5–6/7 nhóm, cả 4 lần:** flan, Everest, React/Vue, phim, blockchain, "nóng mệt",
  "User was recommended several categories of dog names…".
- **Baseline + soulv2 (20/36):**
  - lưu gọn và đúng 3 người Tuấn, giá trị mới nhất của nhà, xe, chức danh;
  - mất em trai Minh (nói lướt trong yêu cầu viết lời chúc), chị Lan đồng nghiệp ở lần 1, và chuyện
    không ăn cay;
  - ghi đè lịch sử nhà;
  - có lần bịa "em trai bạn tên là Tuấn".

**Độ trễ: hoãn LLM sửa được phần cache, nhưng chưa sửa được phần suy nghĩ**

| Một câu hỏi | trung vị | TB |
|---|---:|---:|
| baseline (bộ khó) | 2.2 s | 2.7 s |
| mem0 hoãn LLM (bộ khó) | 19.5 s | 23.8 s |
| mem0 hoãn LLM (bộ chính, 16/16) | **13.5 s** | 17.5 s |
| mem0 chưa hoãn (bộ chính, lần trước) | 15.7 s | 21.9 s |

- **Cache được giữ.** Không còn lần gọi tách sự thật nào chen giữa các lượt chat: các lần gọi đó bị giữ
  20–112 s rồi chạy lúc rảnh. Thời gian chờ chữ đầu tiên của câu hỏi giảm từ 3.5–6 s xuống
  **1.2–1.8 s**. Riêng câu đầu sau một lúc rảnh vẫn chậm hơn, vì lần tách vừa chạy đã thay prompt trong cache.
- **Nhưng mọi câu hỏi vẫn là `auto:complex/on/1024`** (log `llm-proxy`, bộ chính 01:34–01:49). Ký ức
  được chèn vào tin nhắn người dùng làm nó dài quá 400 ký tự, nên `classify()` bật suy nghĩ 1024 token,
  kể cả cho "Vợ mình tên gì?". Phần này chiếm gần hết 13–24 s và giờ là **nguyên nhân chính**. Chưa
  sửa, vì chưa được duyệt.
- **Lượt dạy:** 54–58 s, baseline 14 s. Cũng do suy nghĩ `complex`, cộng thêm lần gọi tool memory có sẵn.

### Kết luận bộ khó

- **mem0 (OSS, có hàng đợi, hoãn LLM tới lúc rảnh) đạt 36/36 ở bộ khó và 16/16 ở bộ chính**, phân biệt
  đúng người cùng tên và nối được nhiều bước. Không cần spaCy, thêm vào còn hơi kém hơn.
- **Đưa vào app thì cần:**
  1. Bản vá hàng đợi, hoặc đề xuất sửa upstream, vì bản catalog bỏ lượt khi lần tách chạy quá 5 s.
  2. Giữ các lần provider gọi LLM tới lúc rảnh. Bench làm bằng side-proxy; chạy thật có thể làm ngay
     trong `llm-proxy`.
  3. **Sửa `classify()` của `llm-proxy`** để chỉ đánh giá phần chữ người dùng gõ, bỏ khối ký ức được
     chèn vào. Đây là việc còn lại để câu hỏi về lại khoảng 2–3 s.
  4. Chặn lưu kiến thức do trợ lý trả lời (chưa thử).

## Sửa `classify()` của llm-proxy: bỏ qua khối ký ức (2026-11-15)

Nguyên nhân chậm còn lại ở mục trên: Hermes chèn ký ức nhớ lại vào cuối tin nhắn người dùng trong
`<memory-context>…</memory-context>`, khối này dài hơn 400 ký tự nên AUTO coi mọi câu là `complex`
(suy nghĩ 1024 token). Bản sửa (nhánh `llm-proxy-skip-memory`) cắt khối đó và dòng giờ trước khi
phân loại. Đo bằng một llm-proxy thứ hai chạy bản sửa ở :8081 (`llm-proxy-alt`, `hard-fix.sh`),
stack chính không đổi; vẫn hàng đợi mem0 + hoãn LLM khi rảnh (`SIDE_IDLE=20`).

| mem0, hoãn LLM | Đúng | Trung vị | p90 | Chờ chữ đầu (trung vị) |
|---|---:|---:|---:|---:|
| Bộ khó, trước (2 lượt) | 36/36 | 19.5s | 43.4s | 18.3s |
| Bộ khó, **sau** (2 lượt) | **36/36** | **3.2s** | 11.3s | 1.7s |
| Bộ chính, trước | 16/16 | 13.5s | 27.8s | 12.8s |
| Bộ chính, **sau** | **16/16** | **2.7s** | 13.9s | 1.6s |
| *Bộ nhớ có sẵn (bộ khó), để so* | *20/36* | *2.2s* | *4.2s* | *0.7s* |

- Proxy ghi 185 lượt `auto:basic/off`, 15 lượt `auto:moderate/on/128`, không còn lượt `complex` nào.
- Điểm không giảm: suy nghĩ 1024 token không giúp gì cho câu hỏi tra cứu ký ức.
- Đuôi chậm (10–30s) là lượt agent tự gọi thêm `mem0_search` (thêm một vòng model) và vài câu
  dài như gợi ý món ăn / giải thích Kubernetes.
- Log: `runs/20261115-memprov-classify-{hard,main}.jsonl`, `-proxy.log`, `.log`.

**Kết luận:** với bản sửa này, mem0 vừa đúng nhất (36/36) vừa nhanh gần bằng bộ nhớ có sẵn
(3.2s so với 2.2s). Bản sửa cũng không ảnh hưởng gì khi chưa bật provider (không có khối ký ức).

## mem0 chỉ lưu sự thật về người dùng: bộ khó (2026-11-16)

Luật `custom_instructions` (`infra/mem0/instructions.txt`, vá bằng `infra/mem0/patch-instructions.py`;
lý do và phép đo phần tra cứu web ở `RESULTS-web-research.md` mục 12). Cấu hình `hard-mem0-userfacts`
= `hard-mem0` + luật này, 4 lượt, stack bench riêng (`pa-membench`), `SIDE_IDLE=20`.
Log: `runs/20261116-memprov-hard-userfacts{,-b}.{jsonl,log}`.

| mem0, bộ khó | Đúng (máy chấm) | Ký ức / lượt | Nhóm rác / lượt | Trung vị một câu |
|---|---:|---:|---:|---:|
| Không luật (4 lượt: 14/11 và 15/11) | 17, 17, 18, 18 = 70/72 | 36–45 | 3–6 trên 7 | 3.2s (15/11) |
| **Có luật** (4 lượt) | 18, 16, 17, 18 = **69/72** | **20–32** | **0** | 2.8s |

- **Rác về 0 ở cả 4 lượt** (flan, Everest, React/Vue, phim, blockchain, "User was recommended…" không còn).
  Kho còn lại toàn sự thật về người dùng, kể cả các ý nói lướt: em trai Minh (sinh nhật 3/9, Hà Nội),
  chó Mực của Minh, chị Lan đồng nghiệp dị ứng đậu phộng, không ăn cay.
- **Không đạt 36/36 ở mọi cặp lượt**: 3 câu bị máy chấm trượt trong 72.
  - `home` (lượt 2): trả lời "Thủ Đức" thay vì Dĩ An. Lỗi thật. Cũng là câu từng trượt khi chưa có luật
    (14/11, lượt 2): mem0 chỉ cộng dồn, "moved to Thu Duc" và "moved to Dĩ An" nằm cạnh nhau không có thứ tự.
  - `tuan-danang` (lượt 2): chỉ đúng người bạn đại học, nhưng kể thêm em họ Tuấn nên dính mẫu cấm.
  - `dog-own` (lượt 3): trả lời đúng ("không thấy nhắc đến việc bạn nuôi chó"), dính mẫu cấm vì có cụm
    "bạn nuôi chó". Chấm tay thì 2 câu sau là đạt: **71/72**.
- Kết luận: luật không làm mất sự thật nào về người dùng trong bộ khó và bỏ hết rác; điểm ngang mức
  không luật trong biên độ nhiễu (70/72 so với 69/72 máy chấm), không chứng minh được là bằng tuyệt đối.
  Con số "36/36" ở các mục trên là của 2 lượt ngày 15/11.
- Chưa sửa: mẫu chấm của `dog-own` và `tuan-danang` quá chặt; mem0 không ghi thứ tự thời gian khi một
  giá trị đổi 2 lần.

## Mốc trước khi refactor: RAM từng container + độ dài prefix (2026-11-16)

`docker stats --no-stream` khi stack chạy bình thường (28 GiB RAM, iGPU dùng chung RAM), để so sau
mỗi bước refactor (bỏ Ollama, gộp MCP server):

| Thành phần | RAM | Ghi chú |
|---|---:|---|
| GPU (`GPUActive`, model + KV 64K) | 13,8 GiB | `--fit-target 3072` |
| `llm` (llama-server, phần CPU) | 4,27 GiB | cache prompt 2 GiB + mmproj + expert MoE |
| `ollama` (bge-m3 F16) | 1,34 GiB | image 8,5 GB |
| `agent` (Hermes) | 450 MiB | |
| `searxng` | 104 MiB | |
| `qdrant` | 99 MiB | |
| `research` / `google` / `google-tasks` | 57 / 56 / 50 MiB | |
| `watch` / `llm-proxy` / `web` / `tunnel` | 23 / 16 / 16 / 13 MiB | |
| **Tổng container** | **~6,5 GiB** | |

Prefix (system prompt + tool) sau warmup: **10 628 token** (`ctx=` trong log `llm-proxy`), lượt lạnh
`ttfb=31,2 s` (~340 token/s). Lúc đo 11/11 prefix là ~5,5K: mỗi MCP server thêm vào làm nó dài ra.

Từ bản này `llm-proxy` ghi `prefill=<token phải tính lại> cached=<token lấy từ cache>` ở mỗi lượt và
trả cùng số liệu ở `GET /_stats?since=`; báo cáo 24 h của `pa-watch` có thêm dòng "Tốc độ" (p50/p90
chờ chữ đầu, số lượt lạnh > 2000 token). `bench/latency.py` chưa chạy lại ở mốc này (nó chiếm slot
của stack đang dùng); số chờ chữ đầu thật sẽ lấy từ dòng "Tốc độ" sau vài ngày dùng.

## Embedding: Ollama → llama-server (2026-11-16)

Cùng model bge-m3. Service `embed` = `llama-server --embedding --device none` từ image `pa-llm`, 4 luồng CPU.

| | Ollama 0.40.16, F16 | llama-server, F16 | llama-server, **Q8_0** |
|---|---:|---:|---:|
| RAM container (`docker stats`) | 0,92–1,34 GiB | 1,31 GiB | **0,15 GiB** (0,40 sau văn bản 5,7K ký tự) |
| File model | 1,16 GB | 1,16 GB | 0,63 GB |
| Image | 8,5 GB | dùng chung `pa-llm` | dùng chung `pa-llm` |
| Cosine so với vector của Ollama (8 câu Việt/Anh, 5–660 ký tự) | — | 1,00000 | 0,99914–0,99965 |
| Một câu ngắn (query) | 0,02–0,05 s | 0,02–0,06 s | 0,02–0,06 s |
| Văn bản 660 ký tự | 0,17 s | 0,57 s (4 luồng) | 0,25 s (8 luồng) |
| Văn bản 5,7K ký tự (lưu sau lượt, chạy nền) | — | — | 2,8 s (4 luồng) |

- llama-server nhận tham số `dimensions` mà mem0 gửi kèm; plugin vẫn kiểm được số chiều collection (1024).
- 8 câu truy vấn trên collection thật (`hermes`): thứ tự kết quả giống hệt giữa hai embedder. Collection lúc
  đo chỉ có 2 ký ức nên đây là phép thử yếu; căn cứ chính là cosine ở trên. Bộ khó `bench/memprov` chưa chạy lại.
- Q8_0 tạo bằng `llama-quantize` từ chính file F16 Ollama đã tải (2 s), nên không phải embed lại ký ức cũ.

## Gộp 3 MCP server vào một tiến trình, Google Tasks từ Node sang Python (2026-11-16)

| | Trước | Sau |
|---|---|---|
| Container | `research` + `google` + `google-tasks` | `mcp` |
| RAM (`docker stats`) | 57 + 56 + 50 MiB lúc đo mốc (18 + 20 + 33 MiB khi rảnh lâu) | 63 MiB ngay sau khi gọi cả ba server |
| Image | `pa-research` 410 MB, `pa-google` 318 MB, `pa-google-tasks` 390 MB | `pa-mcp` (một image Python) |
| Ngôn ngữ / công cụ ghim | Python + Node 26 (`package-lock.json`) | Python |
| Đăng nhập Google | 2 token (Tasks; Gmail + Calendar), mỗi cái hết hạn sau 7 ngày | 1 token |

- `tools/list` của `gtasks` bản Python giống hệt bản Node (12 tool: tên, mô tả, schema, annotations), nên
  prefix prompt không đổi.
- Test: `mcp_servers/google/test_tasks.py` (port từ `test/e2e.ts`, chạy với Google giả trong RAM);
  `reminders.py` cho kết quả giống hệt `parse-reminders.ts` trên file export thật (6 list, 45 task gốc).
- Đã gọi thử tool đọc (`find-tasklists`, `get-overview`, `find-tasks-by-date`, `find-tasks`) với tài khoản
  thật: chạy đúng. Tool ghi chỉ thử với Google giả. `bench/app_google_tasks_suite.py` (qua model) chưa chạy lại.

## Tốc độ sau refactor: lượt lạnh, prefix, tải PWA (2026-11-17)

Log `prefill=`/`cached=` của `llm-proxy` (stack vừa bật, `bench/latency.py` + việc nền mem0 sau mỗi lượt):

- **Lượt lạnh do việc nền hay qua nửa đêm: không có.** Ngay sau một lượt `/bg` (prefill 9 330 token của
  prompt mem0), lượt chat kế tiếp vẫn `cached=10478`: `--cache-ram` giữ prefix agent. Ngày giờ nằm cuối
  system prompt (tầng volatile của Hermes, sau SOUL và tool), nên đổi ngày không làm mất phần đầu.
  Mỗi lượt chỉ tính lại ~700 token cuối (~2 s). Không làm cơ chế "làm nóng lại" trong proxy.
- **Lượt lạnh thật: `llm-warmup` hỏng.** `POST /api/sessions` với tiêu đề cố định "warmup" trả 400
  `invalid_title` vì một phiên warmup cũ còn sót (lần tắt trước chưa kịp xoá) — từ đó không lần khởi động
  nào làm nóng cache, lượt chat đầu tiên luôn chờ ~30 s. Sửa: tiêu đề = id phiên.
- Lượt chat gửi đúng lúc lượt nền mem0 đầu tiên đang chạy vẫn phải chờ nó (~30 s, một slot). Chỉ xảy ra
  một lần sau khi bật; sau đó prompt mem0 nằm trong cache (`cached=8135`, ~5 s).

Prefix (system prompt + tool) của app, đếm token bằng `/tokenize` trên request thật (`PA_PROXY_DUMP`):

| | Token (`ctx=` sau warmup) | Lượt lạnh |
|---|---:|---:|
| Trước | 11 196 (tool ~9 060: Hermes 4 480, gtasks 2 280, google 1 680, research 620) | ~31 s |
| Bỏ toolset `todo` + `cronjob` khỏi app (`cronjob_manage` ~2K token, app chưa gọi lần nào; `todo_list` 1 lần) | | |
| + `tools: {prompts: false, resources: false}` cho MCP `research`, `google` (8 tool bọc không dùng) | | |
| + bỏ khoá `$schema` trong `tasks_tools.json` | | |
| **Sau** | **8 921** | **~26 s** |

`bench/app_google_tasks_suite.py --mock` sau khi rút gọn: 65/65 task, hạn 11/11, việc con 8/8, lặp 6/6, giờ
6/7, 199 s (`RESULTS-google-tasks.md`, lần 4). `tool_search` vẫn phải tắt (`RESULTS-web-research.md`).

Tải PWA: Flutter tải CanvasKit từ CDN `www.gstatic.com`, máy này chỉ phục vụ `main.dart.js`, font và vài
file nhỏ. Caddy `encode` nén gzip lúc phục vụ, không có brotli; Safari không nhận zstd. Nén sẵn lúc build
(`.br` mức 11 + `.gz` mức 9, `precompressed br gzip`):

| File | gzip lúc phục vụ (trước) | br nén sẵn (sau) |
|---|---:|---:|
| `main.dart.js` (2,97 MB) | 944 KB | 680 KB |
| Font (Geist, GeistMono, MaterialIcons, Cupertino) | 191 KB | 159 KB |
| **Tổng phần từ máy này** | **1,14 MB** | **0,84 MB (−26%)** |

Đã kiểm: Content-Type `application/wasm` giữ nguyên, `Vary: Accept-Encoding`, link sâu SPA trả `index.html`
bản br, nội dung giải nén trùng md5 bản gốc, app khởi động không lỗi. Không dùng `flutter build web --wasm`:
Flutter 3.47 chỉ chạy wasm trên Safari khi iOS 26.2+ và bật `wasmAllowList.webkit`, còn lại Safari vẫn tải
bản JS. Image `pa-web` 149 → 195 MB (file nén kèm).

RAM container (`docker stats`, stack chạy bình thường): `llm` 3,38 GiB, `agent` 446 MiB, `embed` 152 MiB,
`qdrant` 75 MiB, `mcp` 59 MiB, `searxng` 57 MiB (từ nay chỉ bật khi không có khoá Brave), còn lại ≤ 20 MiB.
