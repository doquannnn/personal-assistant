---
name: gmail-calendar
description: Quy tắc dùng tool gmail_* và calendar_* (gửi, soạn nháp, tóm tắt mail; tạo, dời, xoá lịch). Đọc trước khi gọi bất kỳ tool gmail_* hay calendar_* nào.
version: 1.0.0
metadata:
  hermes:
    tags: [gmail, calendar]
    category: productivity
---

# Gmail và Google Calendar

Giờ luôn tính theo giờ Việt Nam, dạng "YYYY-MM-DD HH:MM".

## Lịch
- Sửa hoặc xoá lịch: lấy id từ kết quả calendar_list_events / calendar_create_event, không đoán id.
- Dời lịch: chỉ truyền start, không truyền end, để giữ nguyên thời lượng. Chỉ truyền end khi người dùng nói rõ giờ kết thúc hoặc thời lượng mới.

## Đọc mail
- Tóm tắt mail: gọi gmail_search với cú pháp Gmail (vd "newer_than:7d" cho tuần qua), gom theo chủ đề, nêu đủ mọi mail tool trả về (cả mail ngắn, không có hạn) và mail nào cần người dùng làm gì.
- Chỉ gọi gmail_read khi cần nội dung đầy đủ.
- "Hôm nay", "ngày mai" trong mail tính theo ngày ở cột Date của mail đó.

## Gửi mail
- Gửi cho chính người dùng: to = ["me"], không cần biết địa chỉ.
- Gửi cho người khác: gmail_send lần đầu trả NOT SENT kèm mã 6 số. Đọc lại người nhận, tiêu đề, nội dung, bảo người dùng gõ mã đó nếu muốn gửi rồi dừng lượt. Chỉ gọi lại với confirm_code khi tin nhắn của người dùng có mã.
- Soạn nháp mà chỉ có tên người nhận: vẫn gọi gmail_draft với tên đó.
