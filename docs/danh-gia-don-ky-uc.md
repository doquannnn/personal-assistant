# Đánh giá job dọn ký ức

Job dọn ký ức (`infra/memkeep/scan.py`) chỉ đề xuất, người dùng duyệt từng đề xuất trong app.
Ưu tiên số một là **tránh đề xuất sai**, sau đó mới tới tìm được nhiều.

## Dữ liệu dùng để chấm

| Nguồn | Nằm ở | Chứa gì |
|---|---|---|
| Nhật ký thật | `~/.hermes/pa-memory/journal.jsonl`, `memkeep.db` (không commit) | Mỗi lần quét, mỗi quyết định, mỗi lần khôi phục |
| Bộ thử có đáp án | `bench/memclean/dataset.py` | 82 ký ức tự đặt: 10 cặp trùng, 8 cặp mâu thuẫn, 10 rác, 14 cặp giống nhau nhưng phải giữ cả hai, 8 ký ức bình thường |
| Chất lượng trả lời | `bench/memprov/suite.py --clean` | Cùng một kho ký ức, hỏi 18 câu của bộ khó trước và sau khi dọn |

Mọi phép đo trên bộ thử chạy ở stack `pa-membench`, không đụng collection `hermes`.

## Tiêu chí

### 1. Độ chính xác trên bộ thử (`python3 bench/memclean/run.py --label <tên>`)

| Chỉ số | Ngưỡng |
|---|---|
| Đề xuất sai trên cặp phải giữ cả hai và ký ức bình thường | **0** |
| Độ chính xác toàn bộ đề xuất | ≥ 0,90 |
| Độ phủ từng loại (trùng, mâu thuẫn, rác) | ≥ 0,60; thấp hơn thì ghi nhận, không đánh đổi độ chính xác để tăng |
| Dữ liệu bị job thay đổi (`data_unchanged`) | Phải là `true` |

### 2. Hành vi thật (`python3 infra/memkeep/report.py`)

| Chỉ số | Cách đọc |
|---|---|
| Tỷ lệ duyệt theo từng loại | Dưới 0,5 sau ít nhất 10 quyết định của một loại: xem lại loại đó |
| Số đề xuất mỗi lần quét | Tăng đột biến là dấu hiệu lọc ứng viên hỏng |
| Khôi phục sau khi duyệt | Mỗi lần là một dấu hiệu đề xuất sai, cần đọc lại từng trường hợp |
| Đề xuất đã cũ | Nhiều là job quét quá thưa so với tốc độ ký ức thay đổi |

### 3. Chi phí

| Chỉ số | Ngưỡng |
|---|---|
| Thời gian một lần quét | Không vượt 30 phút thời gian LLM |
| Token mỗi lần quét | Theo dõi xu hướng; ký ức đã xét và chưa đổi thì không hỏi LLM lại |
| Độ trễ thêm cho chat | Lượt LLM lâu nhất của job (`ms_lâu_nhất_một_lượt_llm`) là thời gian chat mới có thể phải chờ; mục tiêu dưới 30 s |

### 4. Chất lượng trả lời

```bash
SIDE_IDLE=20 bench/memprov/dcb up -d ollama qdrant side-proxy
BENCH_CASES=hard bench/memprov/suite.py -c hard-mem0-userfacts -n 2 --clean --out bench/runs/<tên>.jsonl
```

Số câu đúng sau khi dọn **không được thấp hơn** trước khi dọn ở từng lượt. Câu nào đổi từ đúng sang sai phải đọc lại
xem ký ức nào bị bỏ. Bench không có người bấm duyệt nên mâu thuẫn được giải bằng cách giữ bản mới nhất.

## Quy trình đánh giá

Khi người dùng nói **"đánh giá dọn ký ức"**:

1. Chạy `python3 infra/memkeep/report.py` và `python3 bench/memclean/run.py --label <vòng-mới>`.
2. Chấm theo các ngưỡng trên, so với vòng trước trong `docs/nhat-ky-cai-thien-don-ky-uc.md`.
3. Đề xuất **tối đa 3 cải tiến**, xếp theo mức giảm đề xuất sai.
4. Mỗi vòng chỉ làm **một thay đổi chính**, đo lại bằng đúng lệnh trên.
5. Thay đổi làm tăng đề xuất sai thì bỏ, kể cả khi độ phủ tăng.
6. Ghi một mục vào `docs/nhat-ky-cai-thien-don-ky-uc.md`: thay đổi, số trước, số sau, quyết định giữ hay bỏ.
   **Không ghi dữ liệu cá nhân**: chỉ số liệu và nhãn của bộ thử, không chép nội dung ký ức thật.
