# Luật Gmail/Lịch: trong SOUL.md hay trong một Hermes skill (2026-11-21)

Câu hỏi: tách đoạn luật Gmail/Calendar ra khỏi `SOUL.md` thành skill nạp khi cần (procedural memory của
Hermes, `skill_view`) có làm prompt ngắn hơn mà vẫn đúng luật không?

`bench/app_skill_bench.py`, stack simlife (Google thật qua guard, chỉ mục `[SIM]`), model local hiện tại.
8 tình huống × 3 lần, mỗi tình huống một phiên mới.

- **soul**: SOUL.md như app, không toolset skills.
- **skill**: đoạn Gmail/Lịch thay bằng một câu "gọi skill_view("gmail-calendar") trước khi dùng tool
  gmail_*/calendar_*"; toolset `skills` bật, bỏ skill có sẵn (Hermes vẫn tự cài `hermes-agent`), skill ở
  `bench/fixtures/gmail-calendar/`.

| Bản | Đạt (thô) | Đạt (bỏ 2 lỗi do bài test) | Gọi skill_view | Prompt lượt đầu | Thời gian TB |
|---|---|---|---|---|---|
| soul | 26/33 | 30/30 | — | 6,180 token | 16.1 s |
| skill | 21/33 | 25/30 | **0/27** | 7,630 token | 20.8 s |

Bỏ khỏi cột thứ hai (giống nhau ở cả hai bản): lượt dời lịch có truyền `end` nhưng giá trị đúng (thời
lượng vẫn giữ 1 tiếng), và list "Đi chợ" không tồn tại trong dữ liệu `[SIM]`.

Khác biệt thật, đều ở bản skill:
- Gửi mail cho chính mình: 0/3 — tạo nháp (`gmail_draft`) thay vì gửi.
- Tóm tắt mail tuần qua: 1/3 — gmail_search không dùng `newer_than`.

## Kết luận

Không dùng. Model local **không gọi `skill_view` lần nào** (0/27), kể cả khi SOUL dặn rõ, nên luật trong
skill coi như không có; độ đúng giảm đúng ở những luật đã chuyển đi. Prompt còn **dài thêm ~1,450 token**:
schema các tool `skill_*` và danh sách skill nặng hơn đoạn luật bỏ ra (~1K token). Cùng hiện tượng với tool
bị hoãn sau `tool_search` (RESULTS-web-research.md): model nhỏ không tự đi lấy thứ không nằm sẵn trong prompt.

Vì vậy cũng chưa nên bật để agent tự viết skill (`skill_manage` + background review): skill viết ra sẽ
không được đọc lại. Thử lại khi đổi sang model mạnh hơn: `bench/app_skill_bench.py` (~45 phút).
