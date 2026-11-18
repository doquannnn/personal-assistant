# simlife: người dùng mô phỏng

Mỗi đêm, agent Claude chat với trợ lý như người dùng thật để tìm bug ở reminder, lịch và mail. Bug được ghi vào sổ, không tự sửa.
Sáng 7h30 có báo cáo qua Telegram.

| Giờ | Việc |
|---|---|
| 00:30 | Kiểm tra stack, token Google, chụp dấu vân tay dữ liệu thật |
| 00:30–03:40 | `persona`: dùng trợ lý như một ngày bình thường (tối đa 24 lượt) |
| 03:45–05:15 | `operator`: đọc mail, xem reminder và lịch, tick xong, huỷ, dời |
| Sau đó | `triage`: đọc lại hội thoại, ghi bug có trích dẫn |
| 07:30 | `report.py` gửi Telegram |

## An toàn dữ liệu thật

Chạy trên tài khoản Google thật, mọi lời gọi đi qua `guard.py` (mặc định từ chối):

- Chỉ đọc được mục có thẻ `[SIM]`, model không thấy dữ liệu thật.
- Chỉ ghi vào mục `[SIM]`. Mục mới được tự gắn thẻ.
- Mail chỉ gửi tới hộp thư của chính chủ (`địa-chỉ` hoặc `địa-chỉ+sim`), tối đa 30 mail mỗi ngày.
- Hermes mô phỏng có home riêng: không mem0, không USER.md, không Telegram, không tra cứu web.
- Mục `[SIM]` cũ hơn 7 ngày được dọn tự động, trừ mail (quyền hiện tại không cho xoá mail).

Muốn gom mail mô phỏng khỏi hộp thư: tạo bộ lọc Gmail cho `subject:[SIM]`.

## Lệnh

```bash
bench/simlife/install.sh            # bật lịch chạy
bench/simlife/install.sh off        # tắt lịch chạy
bench/simlife/night.py --smoke      # thử 3 lượt, không dùng Claude
bench/simlife/night.py --now --minutes 40
bench/simlife/report.py --dry       # xem báo cáo, không gửi
bench/simlife/bugs.py list open
bench/simlife/bugs.py status SIM-003 fixed
```

Dữ liệu ở `~/.local/share/pa-simlife/`: `BUGS.md` (sổ bug), `nights/<ngày>/` (hội thoại, log agent), `guard/guard.jsonl` (mọi thao tác trên Google).

## Đăng nhập Claude cho agent đêm

Tạo token 1 năm bằng `claude setup-token`, rồi lưu vào `~/.config/personal-assistant/claude-token.env` (quyền 600, ngoài git)
với một dòng `CLAUDE_CODE_OAUTH_TOKEN=<token>`. Service `pa-simlife` tự nạp file này; không có file thì dùng đăng nhập sẵn của máy.
