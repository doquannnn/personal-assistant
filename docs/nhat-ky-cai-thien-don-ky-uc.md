# Nhật ký cải thiện job dọn ký ức

Mỗi vòng chỉ có một thay đổi chính. Tiêu chí và quy trình ở [danh-gia-don-ky-uc.md](danh-gia-don-ky-uc.md).
File này chỉ ghi số liệu và nhãn của bộ thử, không chép nội dung ký ức thật.

## Vòng v2 (18/11/2026): sửa nhãn bộ thử

**Thay đổi:** cặp `dup:2` mô tả một nơi làm việc khác với cặp `conflict:1`, nên job đề xuất mâu thuẫn là đúng nhưng
bị chấm sai. Đã thay `dup:2` bằng một sự thật không liên quan. Code của job không đổi.

| Chỉ số | Ngưỡng | v1 | v2 |
|---|---|---|---|
| Đề xuất sai trên cặp phải giữ cả hai và ký ức bình thường | 0 | 0 | 0 |
| Độ chính xác toàn bộ đề xuất | ≥ 0,90 | 0,875 | 1,00 |
| Độ phủ trùng lặp | ≥ 0,60 | 1,00 | 1,00 |
| Độ phủ mâu thuẫn | ≥ 0,60 | 1,00 | 1,00 |
| Độ phủ không phải sự thật về người dùng | ≥ 0,60 | 1,00 | 1,00 |
| `data_unchanged` | `true` | `true` | `true` |
| Thời gian quét 82 ký ức | | 607 s | 667 s |
| Số lượt LLM | | 160 | 160 |
| Token vào / ra | | 46.933 / 12.892 | 46.930 / 12.841 |
| Thời gian trung bình một lượt LLM | | 3,8 s | 4,2 s |

**Lưu ý khi đọc số:** mức tăng từ 0,875 lên 1,00 đến từ việc sửa đáp án, không phải job tốt lên. Bộ thử do chính người
viết job đặt ra và có 82 ký ức, nên 1,00 chưa nói được độ chính xác trên ký ức thật.

### Chất lượng trả lời trước và sau khi dọn

Bộ `hard-mem0-userfacts`, 18 câu mỗi lượt, 2 lượt. Bench tự duyệt mọi đề xuất, mâu thuẫn giữ bản mới nhất.

| Lượt | Đề xuất đã áp dụng | Trước dọn | Sau dọn | Câu đổi kết quả |
|---|---|---|---|---|
| 1 | 12 trùng lặp, 2 mâu thuẫn | 17/18 | 18/18 | `cousin-grade` sai thành đúng |
| 2 | 10 trùng lặp, 1 mâu thuẫn | 18/18 | 17/18 | `tuan-danang` đúng thành sai |
| Tổng | | 35/36 | 35/36 | |

**Ngưỡng "không giảm ở từng lượt": lượt 2 không đạt.** Đã đọc lại câu `tuan-danang`: trợ lý trả lời đúng người, nhưng
liệt kê thêm người cùng tên nên dính mẫu cấm của bench. Ký ức cần cho câu này vẫn còn sau khi dọn. Hai lượt là quá ít
để kết luận việc dọn làm câu trả lời tốt hơn hay kém đi.

**Quyết định:** giữ. Không nới ngưỡng và không sửa mẫu chấm của bench.
