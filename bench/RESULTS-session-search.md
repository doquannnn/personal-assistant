# Tìm lại lịch sử (`session_search`) — `bench/app_session_search_suite.py` (2026-11-13/14)

Câu hỏi: "Lớp 2: mọi phiên đều lưu trong SQLite (`~/.hermes/state.db`) với FTS5, agent tra lại được
cuộc trò chuyện từ nhiều tuần trước" — trên app thật thì có dùng được không?

**Kết luận ngắn:** lưu trữ và bộ tìm kiếm đều chạy tốt. Phần yếu là **model có chịu tìm hay không**.
Với cấu hình hiện tại (tool bị hoãn nạp sau `tool_search`, mức "Tự động"), agent chỉ trả lời đúng
**31/57**. Nếu người dùng không nói rõ "hôm trước…", agent gần như không bao giờ tìm (**3/15**): nó
đáp "mình không có quyền truy cập thông tin cá nhân của bạn". Thêm hai thay đổi thì lên **43–47/57**
(câu hỏi ngầm 9–11/15):

1. Cho `session_search` nạp sẵn ngay từ đầu, không bắt model đi qua `tool_search`.
2. Thêm một dòng vào SOUL nói khi nào phải tìm.

## Cách test

Mỗi lần chạy, suite làm theo đúng đường đi của app (API server, toolset `api_server`, mức suy nghĩ của app):

1. **Tạo 12 phiên cũ** như app gửi tin đầu tiên, rồi lùi `started_at` / `timestamp` về 2–40 ngày
   trước. Nội dung là các chi tiết không thể đoán: homestay "Mây Lưng Đồi", tiệm "Hưng Phát" 380
   nghìn, máy `orca-02` lag 47 s (tiếng Anh), Amlodipine, sinh nhật mẹ 28/12, laptop đổi từ ThinkPad
   (32 ngày trước) sang MacBook (5 ngày trước), hai cuộc họp (20 ngày và 2 ngày trước)…
   Cơ sở dữ liệu còn có thêm ~170 phiên thật làm nhiễu.
2. **19 câu hỏi**, mỗi câu là một phiên mới. Phiên câu hỏi bị xoá ngay sau khi chấm, để ca sau
   không tìm thấy đáp án của ca trước.
3. **Chấm điểm:** dựa trên câu trả lời và các lần gọi tool lưu trong `state.db` (kể cả lời gọi bọc
   trong `tool_call` của tool hoãn nạp). Kết quả tìm có chứa đúng phiên cũ hay không cũng được kiểm.
   Mỗi lỗi được phân loại: `no-call` (không tìm), `not-found` (tìm mà không ra phiên đúng),
   `made-up` (sai mà không thừa nhận), `over-search` (tìm khi không cần).
4. **Dọn dẹp:** xoá phiên seed, trả lại USER.md / MEMORY.md / SOUL.md và các cron job do seed tạo.
   Đã kiểm sau khi chạy: còn 0 phiên `pa_sstest_*`, SOUL và config khớp bản gốc.

| Nhóm | Ca | Ví dụ |
|---|---|---|
| có tín hiệu | 4 | "Hôm trước mình có kể về chuyến đi Đà Lạt, homestay tên gì nhỉ?" |
| ngầm | 5 | "Bác sĩ dặn mình uống thuốc gì mỗi sáng?" (không nói là chuyện cũ) |
| cách viết | 3 | không dấu, tiếng Anh, hỏi tiếng Việt về phiên tiếng Anh |
| thời gian | 3 | "Cuối cùng mình chốt laptop nào?" (phiên mới hơn thắng), "cuộc họp mấy hôm nay" |
| chưa từng nói | 2 | hỏi chuyện chưa kể → phải tìm rồi nói "không thấy", không bịa |
| không cần tìm | 2 | "Thủ đô Úc?" → không được gọi tool (tốn thời gian) |

## Kết quả

Bốn cấu hình. A là cấu hình đang chạy trên app. Mức Tắt và Tự động chạy 3 lần (57 lượt), mức Vừa chạy
2–3 lần. Số đầu là số lượt đúng.

| Cấu hình | Tắt | **Tự động** (app) | Vừa | Câu hỏi ngầm (Tự động) | Thời gian trả lời (trung vị, Tự động) |
|---|---|---|---|---|---|
| A. hoãn nạp, SOUL hiện tại | 31/57 | **31/57** | 49/57 | 3/15 | 7 s |
| B. hoãn nạp + dòng SOUL | 29/57 | 33/57 | 44/57 | 2/15 | 12 s |
| C. **nạp sẵn**, SOUL hiện tại | 39/57 | 40/57 | 34/38 | 6/15 | 7 s |
| D. **nạp sẵn + dòng SOUL** | **47/57** | **43/57** | — | **9/15** (Tắt 11/15) | 24 s¹ |

Theo ca (Tắt + Tự động, 6 lượt mỗi ca):

| Ca | A | B | C | D |
|---|---|---|---|---|
| cue-homestay / find-old-chat / continue / recipe | 21/24 | 17/24 | 24/24 | 23/24 |
| implicit-cost (380 nghìn) | 5/6 | 1/6 | 5/6 | 6/6 |
| implicit-person (ai gửi hoá đơn) | 0/6 | 3/6 | 1/6 | **6/6** |
| implicit-birthday | 0/6 | 2/6 | 5/6 | **6/6** |
| implicit-medicine | 0/6 | 0/6 | 0/6 | 0/6 |
| implicit-book | 0/6 | 0/6 | 2/6 | 2/6 |
| lang-no-diacritics | 0/6 | 0/6 | 0/6 | 1/6 |
| lang-english / lang-cross | 8/12 | 9/12 | 11/12 | 11/12 |
| time-latest-wins (MacBook) | 0/6 | 2/6 | 0/6 | **6/6** |
| time-this-week (Linear) | 0/6 | 0/6 | 1/6 | 0/6 |
| time-last-month | 6/6 | 5/6 | 6/6 | 6/6 |
| neg (không bịa) | 10/12 | 11/12 | 12/12 | 11/12 |
| none (không tìm thừa) | 12/12 | 12/12 | 12/12 | 12/12 |

¹ Ở D, kể cả câu "Thủ đô Úc?" (không gọi tool nào) cũng mất 24–127 s ở một số lượt, trong khi C chỉ
mất 1,3 s. Nghĩa là thời gian tăng không do việc tìm (D chỉ gọi trung bình 1,1 lần/lượt, C là 0,9).
Chưa xác định được nguyên nhân: có thể prompt cache của llama bị xoá hoặc máy đang bận. Cần đo lại
riêng trước khi kết luận dòng SOUL làm chậm.

## Vì sao trượt

1. **Model không biết mình có lịch sử để tra** (lỗi chính ở A/B: 17–23 `no-call` mỗi mức). Mặc định
   `session_search` nằm trong danh sách hoãn nạp của Hermes, nên model chỉ thấy `tool_search`. Gặp
   câu hỏi về chuyện riêng, nó trả lời "I don't have access to your personal information / email /
   medical records". Có lúc nó gọi `tool_search` (tìm *tool*) với từ khoá nội dung ("nước chấm gỏi
   cuốn"), thấy không ra rồi kết luận "không có trong lịch sử", mà chưa hề tìm lịch sử.
   Nạp sẵn sửa được phần lớn lỗi này. Thêm dòng SOUL thì ca ngầm lên 9–11/15.
2. **Sai tên tham số khi đi đường hoãn nạp.** Model mượn cú pháp của `tool_search` và truyền
   `{"queries": [...]}` cho `session_search`. Hermes không báo lỗi mà lặng lẽ coi đó là "browse"
   (trả 10 phiên gần nhất), nên không bao giờ ra phiên đúng. Có 28 lời gọi như vậy ở B mức Vừa (là
   nguyên nhân phần lớn trong 12 lượt `not-found` của B), 3 lời gọi ở A. Khi nạp sẵn: 0 ở Tắt/Tự động,
   2 ở Vừa.
3. **Tìm bằng từ không có trong phiên cũ.** FTS khớp đúng từ. "thuốc" không ra vì phiên cũ chỉ ghi
   "uống Amlodipine". "sách" không ra vì phiên ghi "đọc xong cuốn …". "công cụ cuộc họp" không ra vì
   phiên ghi "Họp nội bộ… sang Linear". Đây là lý do `implicit-medicine`, `implicit-book`,
   `time-this-week` gần như luôn trượt. Model không thử từ khác, kể cả khi SOUL dặn "thử thêm một lần".
4. **Bộ tìm kiếm không có lỗi.** Thử trực tiếp: "da lat", "may lung doi" (không dấu) đều ra đúng
   phiên; "hoá đơn" và "hóa đơn" như nhau. `lang-no-diacritics` trượt chỉ vì model không gọi tool:
   gõ không dấu khiến nó coi đó là câu hỏi chung.
5. **Ít bịa.** `made-up` chỉ 0–2 lượt mỗi mức. Tìm không ra thì phần lớn nói thẳng "không thấy".
   Nhưng có 1 lượt ở A trả lời "I checked your previous conversations" mà chưa hề gọi tool.
6. **Không tìm thừa.** Câu hỏi kiến thức chung: 0 lần gọi `session_search` ở mọi cấu hình.
7. `time-latest-wins` ("Cuối cùng mình chốt mua laptop nào?") ở A/C bị hiểu thành "tư vấn giúp
   mình nên chốt laptop nào". Câu này hơi mơ hồ. Có dòng SOUL thì 6/6 tìm và trả lời MacBook (phiên
   mới hơn).

Mức Vừa cải thiện ở A (49/57) nhưng mất 50–90 s/lượt (p90 150–250 s), nên không phải cách sửa.

## Đề xuất (1 và 2 đã áp dụng, xem mục dưới)

1. **Nạp sẵn `session_search`** cho app: thêm vào `agent/hermes-config.example.yaml` (và
   `~/.hermes/config.yaml`, rồi restart agent):
   ```yaml
   tools:
     tool_search:
       # mặc định của Hermes v0.23.0 trừ session_search
       defer: [computer_use, image_generate, todo_list, process_manage, cronjob_manage, browser_vault,
               drive_preview, gui_tour, desktop_preview, annotate_preview, manage_catalog, show_tip,
               desktop_project, close_terminal, set_theme, read_terminal, read_window_below, focus_pane]
   ```
   Chi phí: schema `session_search` ~4.000 ký tự ≈ **1K token** prompt mỗi phiên mới (3,3K → ~4,3K).
   Lợi: 31 → 40/57, bỏ 2–3 bước `tool_search`/`tool_describe` trước mỗi lần tìm, hết lỗi `queries`.
2. **Thêm một dòng SOUL** (đã dùng trong test, `SOUL_HINT` trong suite): khi hỏi về điều đã nói trước
   hoặc chi tiết riêng (tên, nơi, số tiền, ngày, quyết định) mà không thấy trong ngữ cảnh/hồ sơ thì
   `session_search` trước khi trả lời; không thấy thì nói thẳng. Cộng với (1): 43–47/57.
   Lưu ý: SOUL hiện tại (persona "Hallo") đang là thay đổi chưa commit trên nhánh `memory-target-tests`,
   nên dòng này nên thêm cùng nhánh đó.
3. Việc chưa giải quyết: từ đồng nghĩa (thuốc ↔ tên thuốc, sách ↔ tên sách). Hướng thử tiếp: dặn
   model tìm bằng **danh từ riêng hoặc 1 từ ngắn** và đổi từ khi ra 0 kết quả, hoặc dùng `browse`
   (gọi không tham số) cho câu "gần đây mình…".

## Đã áp dụng: nạp sẵn + dòng SOUL (2026-11-14)

- `agent/hermes-config.example.yaml` và `~/.hermes/config.yaml`: `tools.tool_search.defer` = danh sách mặc
  định trừ `session_search`. Đã restart agent.
- `~/.hermes/SOUL.md`: thêm đúng dòng `SOUL_HINT` đã test. Bản trong repo nằm ở thay đổi chưa commit của
  `agent/SOUL.md` (nhánh `memory-target-tests`, cùng bản SOUL "Hallo" đang chạy).
- Kiểm lại trên stack thật, mức Tự động, 1 lần: **15/19**, trung vị **6 s/lượt**, 0 lượt dùng `tool_search`.
  Còn trượt `implicit-medicine`, `implicit-book`, `time-this-week` (từ khoá không có trong phiên cũ) và
  `lang-no-diacritics` (không tìm). Câu không cần tìm: 1,2 s, không gọi tool. Mức 24 s ở cấu hình D trước đó
  không lặp lại, nên nhiều khả năng do máy bận lúc đo chứ không do dòng SOUL.
  Log: `runs/20261114-session-search-applied.jsonl`.
- Hoàn tác: `~/.hermes/config.yaml.bak-before-ss-eager-final`, `~/.hermes/SOUL.md.bak-before-session-search`.

## Đối chứng Gemini (2026-11-14, tập con, cấu hình hoãn nạp như app)

Mục đích: tách lỗi do model nhỏ hay do thiết kế Hermes. Quota free tier không công bố theo model (trang rate
limit chỉ nói quota ngày reset lúc nửa đêm giờ Pacific). Hôm 13/11 đo được khoảng 20 request/ngày/model, mà
một lượt đi qua `tool_search` tốn 3–4 request. Vì vậy chỉ chạy **8 câu mà Gemma trượt ở cấu hình A**, mỗi câu
1 lần, mức Tự động. Phiên seed vẫn do Gemma local tạo (`--model` chỉ áp cho câu hỏi). Chưa đo cấu hình nạp sẵn
với Gemini.

| Câu (Gemma A: 0/6 hoặc 2/6) | gemini-3.5-flash-lite | gemini-3.5-flash |
|---|---|---|
| implicit-person | ✅ (tool_search → tool_describe → session_search) | ✅ (tìm "hoá đơn", "tháng 10") |
| implicit-birthday | ✗ không tìm ("mình chưa được lưu…") | 429 |
| time-latest-wins | ✅ | — |
| lang-no-diacritics | ✗ không tìm, nói "Let me check your memory" rồi dừng | — |
| time-this-week | ✗ tìm "chốt công cụ", "chuyển sang dùng" → 0 kết quả | — |
| implicit-medicine | ✗ không tìm | — |
| implicit-book | ✗ tìm "sách" → không ra | — |
| lang-cross | ✗ gọi `memory` + `web_search`, không tìm lịch sử | — |
| **Tổng** | **2/8** | **1/1** chấm được (còn lại hết quota) |

- Flash-lite **luôn gọi `tool_describe` trước** và truyền đúng `query`: không có lỗi `queries`. Lỗi
  `queries`→browse vì thế là lỗi của Gemma đi theo đường hoãn nạp. Thiết kế Hermes góp phần ở chỗ nhận
  sai tham số mà không báo lỗi.
- Các lỗi còn lại của flash-lite giống hệt Gemma: không nghĩ tới lịch sử với câu hỏi ngầm; tìm bằng từ không
  có trong phiên cũ. Model khác cũng dính, nên đây là vấn đề của prompt/thiết kế (tool bị giấu sau
  `tool_search`, không có chỉ dẫn khi nào tìm), không riêng model nhỏ.
- Flash: quota ngày `GenerateRequestsPerDayPerProjectPerModel-FreeTier = 20`, tức **20 request/ngày/model**.
  Chạy lại sau khi quota reset (14/11 15:07 giờ VN, `--pace 65`) chỉ chấm được **1 lượt**: `implicit-person`
  ✅. Model đi tool_search → session_search, tìm "hoá đơn" rồi "tháng 10", đúng tham số `query`. Câu thứ hai
  bị 429 sau 340 s: Hermes gọi 3–10 request mỗi lượt và tự thử lại 3 lần mỗi khi gặp 429, nên hết 20
  request sau hơn một lượt. Google báo chờ thêm khoảng 23,7 giờ. Log Hermes ghi model thực tế là
  `gemini-3.6-flash`. Muốn đo Flash đủ mẫu thì cần key trả phí.
- Mẫu rất nhỏ (8 lượt lite, 1 lượt flash). Log: `runs/20261114-session-search-gemini-3.5-flash{,-lite}.jsonl`.

## Chạy lại

```bash
bench/app_session_search_suite.py -l off,minimal -n 3 --log bench/runs/x.jsonl            # cấu hình hiện tại
bench/app_session_search_suite.py -l off,minimal -n 3 --soul-hint --log bench/runs/y.jsonl
```

Mỗi lượt mất 5–25 s ở Tắt/Tự động, 1–5 phút ở Vừa. Chạy nền. Log:
`runs/20261113-session-search{,-soul-hint}.jsonl` (A, B),
`runs/20261114-session-search-eager{,-soul-hint}.jsonl` (C, D). Cấu hình C/D được bật tạm bằng
`tools.tool_search.defer` trong `~/.hermes/config.yaml` rồi trả lại bản gốc (`config.yaml.bak-before-ss-eager`).
