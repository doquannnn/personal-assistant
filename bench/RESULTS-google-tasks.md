# Google Tasks qua model local (MCP `gtasks`)

`bench/app_google_tasks_suite.py --mock`, 2026-11-16. Stack chính chạy `PA_GTASKS_MOCK=1` (Google Tasks giả
trong RAM). Model Gemma 4 26B A4B (llama.cpp b12207), Hermes v0.23.0, mức suy nghĩ `minimal` (app để "Tự động").
Một lượt chat: dán bản export Apple Reminders (6 list, 65 nhắc nhở: 11 có hạn, 7 có giờ, 6 lặp lại, 8 việc con)
và câu "Tạo giúp mình các list và nhắc nhở tương ứng trong Google Tasks…". Đáp án lấy từ
`scripts/parse-reminders.ts`, tức cách map của importer.

| Lần | Thay đổi | Thời gian | Tool | List | Đúng list | Ngày | Giờ | Lặp | Việc con | Trùng |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | server gốc | 673 s | 12 | 6/6 | 57/65 | 10/11¹ | 7/7 | 6/6 | **0/8** | 0 |
| 2 | `add-tasks.subtasks`, mô tả dueDate, câu SOUL | 348 s | 13 | 5/6 | 33/65² | 11/11 | 7/7 | 6/6 | 8/8 | 4 |
| 3 | + giữ thứ tự trong một lô | 298 s | 5 | 6/6 | **65/65** | 11/11 | 7/7 | 6/6 | 8/8 | 0 |
| thật | như lần 3, tài khoản Google thật (`--real`) | 456 s | 4 | 6/6 | 60/65³ | 11/11 | 7/7 | 6/6 | 8/8 | 0 |
| 4 | server Python (#56), prefix 11,2K → 8,9K: bỏ `todo`/`cronjob`, wrapper prompts/resources, `$schema` (2026-11-17) | 199 s | 7 | 6/6 | **65/65** | 11/11 | 6/7⁴ | 6/6 | 8/8 | 0 |

⁴ Thiếu giờ ở Subscription / Monthly 4G. Vẫn có 4 task cha theo nhóm `###` trong Reminder như lần 3.
³ Đủ 65/65 ở list bất kỳ. 5 việc của Todo bị đặt vào list Me; sau đó đã chuyển lại bằng `move-task`.

¹ Bỏ hạn của việc đã quá hạn (15/11). Lúc đó bộ chấm còn ghép nhầm hai hoá đơn Work nên in ra 8/11.
² Model tách list Reminder thành 5 list theo các tiêu đề `###`, dù file ghi rõ đó chỉ là nhóm gợi ý. Tính ở bất kỳ list nào thì có 64/65.

Nguyên nhân và cách sửa:
- **Việc con 0/8:** muốn tạo việc con, model phải tạo việc cha, đọc id trả về, rồi gọi thêm một lần với `parentId`.
  Model bỏ bước sau nhưng vẫn trả lời là đã tạo. Sửa: `add-tasks` nhận `subtasks` lồng bên trong, việc cha và việc
  con tạo trong cùng một lần gọi.
- **Mất hạn đã qua:** mô tả `dueDate` thêm "Keep it even if the date is already past (overdue)". SOUL thêm câu
  "kể cả ngày đã qua".
- **Thứ tự ngược:** Google chèn task mới lên đầu nhóm anh em, nên cả lô hiện ra ngược. Server tự nối `previous`
  trong một lô (`test/e2e.ts` có kiểm tra).
- Lần 3 vẫn tạo thêm 4 task cha đặt theo tên nhóm `###` trong list Reminder (App/chat, Học & tìm hiểu…). Cách này
  chấp nhận được: đó là gom nhóm, không mất việc nào.

Mới chạy 3 lần, mỗi lần một lượt, nên đây chưa phải số đo ổn định. Chạy lại: `bench/app_google_tasks_suite.py --mock`. Log `--log` chứa tiêu đề nhắc nhở thật nên đừng
commit. Với tài khoản thật thì dùng `--real` (chỉ tạo, không xoá).
