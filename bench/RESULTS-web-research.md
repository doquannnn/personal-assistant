# Tra cứu web — `bench/app_web_research_suite.py` (2026-11-15)

Model: Gemma 4 26B-A4B local, mức suy nghĩ `minimal` (app "Tự động"), 1 lượt mỗi câu, đi qua Hermes y như app.
Đáp án kỳ vọng đối chiếu tay ngày 2026-11-14 (nguồn ghi trong file bench).

## Kết quả

| Cấu hình | Đạt | Độ phủ dữ kiện | Thời gian TB / lâu nhất | Log |
|---|---|---|---|---|
| Mốc: toolset `web` của Hermes (`web_search` + `web_extract`) | **4/15** | 0,60 | 22 s / 56 s | `runs/web-baseline.jsonl` |
| Tool riêng `mcp_servers/research` + đoạn SOUL, tool còn bị hoãn nạp sau `tool_search` | **8/15** | 0,70 | 72 s / 267 s | `runs/web-new-deferred.jsonl` |
| Tool riêng, `tools.tool_search.enabled: off` (tool nạp sẵn), SearXNG chỉ còn Bing trả kết quả | **8/15** | 0,74 | 75 s / 230 s | `runs/web-new-eager.jsonl` |
| Như trên + Brave Search API trộn với SearXNG (`BRAVE_API_KEY`) | **12/15** | 0,88 | 118 s / 229 s | `runs/web-new-brave.jsonl` |
| Như trên + các sửa ở mục 8-9 (bản đang chạy) | **12/15**, 3 câu hỏng chạy lại sau khi sửa: 5/6 | 0,82 | 139 s / 361 s | `runs/web-final.jsonl`, `runs/web-final-fix.jsonl` |

Lượt thứ ba đạt: oppo-specs, oppo-launch-date, oppo-retable, gold-today, tet-2027, read-link, hai câu kiến thức
chung. Hỏng: iphone-compare-apple, s26-table, oppo-table (bảng thiếu ô: ít dữ kiện), fake-product (nói không
thấy Z99 nhưng đưa thông số Find X9 Ultra), macbook-advice và followup-pro (không tìm), flutter-english (không
có link). Mỗi cấu hình mới chạy 1 lượt: chênh lệch 1-2 câu giữa các lượt chưa có ý nghĩa.

| Câu | Mốc | Tool riêng (hoãn nạp) |
|---|---|---|
| oppo-specs | ✗ không tìm ("chưa ra mắt") | ✅ bảng, 3 nguồn, 114 s |
| oppo-launch-date | ✗ không có link nguồn | ✗ có `[1][2][3]` nhưng không liệt kê link |
| iphone-compare-apple | ✗ không tìm | ✅ bảng 3 cột, 7 nguồn, 267 s |
| s26-table | ✗ không tìm | ✅ bảng 4 cột, 175 s |
| oppo-table | ✗ không tìm | ✗ không tìm ("cannot find…") |
| oppo-retable | ✗ "chưa có thông tin chính thức" | ✗ bảng chỉ 3 dòng (lượt đầu tra thiếu) |
| gold-today | ✗ không có link nguồn | ✗ có số và nguồn, mất nhãn mua/bán |
| tet-2027 | ✗ không tìm | ✗ không tìm |
| macbook-advice | ✗ không tìm | ✗ không tìm ("chưa ra mắt") |
| followup-pro | ✗ không tìm | ✅ 210 s |
| read-link | ✅ | ✅ |
| fake-product | ✅ | ✅ dừng sau 2 vòng, nói không tìm thấy |
| flutter-english | ✗ không có link nguồn | ✗ không tìm |
| general-capital / general-explain | ✅ ✅ (không tìm) | ✅ ✅ (không tìm) |

## Nhận xét

1. **Khi tool được gọi thì kết quả tốt**: 6/7 câu có gọi `search_web` đạt hoặc chỉ hụt vì trình bày (thiếu
   danh sách link, mất nhãn mua/bán). Vòng lặp dừng đúng: 1 vòng cho câu đơn giản (36–70 s), 2 vòng cho
   bảng thông số (~100 s), hết ngân sách 4 vòng một lần (193 s), máy bịa dừng sau 2 vòng không có dữ kiện.
2. **Lỗi còn lại chủ yếu là không gọi tool (4/7 câu hỏng)**. Tool MCP bị Hermes hoãn nạp: model chỉ thấy
   `tool_search` kèm danh sách tên, phải đi `tool_search` → `tool_describe` → gọi. Cùng hiện tượng đã đo với
   `session_search` (`RESULTS-session-search.md`): tool bị hoãn thì model nhỏ hay trả lời luôn.
3. Sau lượt đo này đã sửa prompt của tool: giữ nhãn cho từng con số (mua/bán…), và luôn nhắc liệt kê link
   nguồn ở cuối. Chưa đo lại.

4. **Nạp sẵn tool sửa được "không tìm"**: 9/11 câu cần tra cứu đã gọi `search_web` (hoãn nạp: 7/11). Giá:
   prompt của app dài thêm ~2.000 token (4.370 → 6.400 cho một câu ngắn).
5. **Nút thắt là máy tìm kiếm, không phải vòng lặp.** Bản SearXNG đang ghim mặc định chỉ bật 3 engine web
   (duckduckgo, google cse, brave). Sau ~100 truy vấn/giờ của bench cả ba chặn (CAPTCHA, "too many requests")
   và một lượt đo trả rỗng từ câu thứ tư (6/15, đã bỏ). Bật thêm bing/google/qwant: từ máy này chỉ Bing trả
   kết quả, google và qwant "access denied". Chỉ với Bing, bảng so sánh thiếu ô (iPhone, S26, Oppo dạng bảng)
   dù lượt trước với 3 engine các câu đó đạt. Đã thêm: truy vấn lần lượt cách nhau 1,5 s; khi mọi engine từ
   chối tool trả "SEARCH UNAVAILABLE" thay vì "không tìm thấy".
6. Việc nên làm tiếp: một nguồn tìm kiếm dự phòng có khoá API (không bị chặn theo IP), và chạy mỗi cấu hình
   2-3 lượt để có số ổn định.

7. **Thêm Brave API: 12/15.** Mọi nhóm bảng đạt (s26-table, oppo-table, oppo-retable), macbook-advice và
   flutter-english đạt lần đầu. Chậm hơn (TB 118 s) vì có nhiều trang tốt để đọc hơn. Còn hỏng:
   - fake-product: tool đọc trang của máy khác (Find X9 Ultra) và điền vào bảng dưới tên "Find Z99 Ultra";
     agent chép lại. Lỗi của vòng lặp: chưa kiểm tra tên đối tượng có trong đoạn nguồn.
   - iphone-compare-apple: không gọi tool (40 s, trả lời theo trí nhớ).
   - followup-pro: câu hỏi gửi tool là "specifications and rumors", ra tin đồn cũ, thiếu chip và camera.
   Hạn mức Brave gói miễn phí: 2.000 truy vấn/tháng, 1 truy vấn/giây; một lượt bench tốn khoảng 50 (đo qua header hạn mức).
   Vẫn chỉ 1 lượt cho cấu hình này.
8. **Sửa lỗi máy bịa** (`rank.names`): bỏ dữ kiện từ trang không chứa số hiệu của máy được hỏi. Chạy lại 4
   câu (`runs/web-new-brave-names.jsonl`): fake-product đạt (0 dữ kiện, dừng sau 2 vòng, nói không tìm
   thấy), oppo-specs và s26-table vẫn đạt, iphone-compare-apple vẫn hỏng (lần này có tìm, 3 lần gọi tool,
   nhưng thiếu dữ kiện của Pro Max). Các câu chậm hơn lượt trước (271-315 s): chưa rõ do tải máy hay do
   đọc nhiều trang hơn. Chưa chạy lại cả 15 câu sau lần sửa này.
9. **Lượt đầy đủ sau khi sửa (`runs/web-final.jsonl`): 12/15**, khác câu hỏng so với lượt trước:
   - Đã sửa và đạt: fake-product, followup-pro (mục "specifications"/"features" lẫn với mục khác giờ cũng được
     tách thành màn hình, chip, camera...).
   - Service `research` từng sập giữa lượt tra cứu (`malloc_consolidate` / `double free`): 8 luồng cùng chạy
     lxml (trafilatura). Tái hiện được bằng 8 trang tải song song; khoá phần phân tích HTML thì 9 đợt không
     sập, và cả lượt 15 câu không sập lần nào. Đây là nguyên nhân câu iPhone trước đó ra thiếu dữ kiện.
   - Hỏng trong lượt này: iphone-compare-apple (kế hoạch chỉ có một mục "so sánh"), gold-today (mất nhãn
     mua/bán và ngày), read-link (agent nói đã đọc mà không gọi `read_page`). Sửa: "so sánh" cũng tách thành
     các mục cụ thể; giá có hai chiều thì lập hai mục giá mua / giá bán; kết quả ghi ngày tra cứu; SOUL bắt
     buộc gọi `read_page` khi có link và `search_web` khi hỏi thông số, giá, so sánh.
   - Chạy lại ba câu đó, mỗi câu 2 lượt (`runs/web-final-fix.jsonl`): 5/6. gold-today 2/2, read-link 2/2,
     iphone-compare-apple 1/2 (lượt hỏng dừng sau 2 vòng, thiếu kích thước màn hình và bộ nhớ).
   - Thời gian tăng: câu thông số và so sánh mất 3-6 phút. Chưa chạy lại cả 15 câu với bản cuối cùng.
10. **Chỉ Brave, không SearXNG (`PA_SEARCH=fallback`, `runs/web-brave-only.jsonl`): 11/15**, cover 0,86, TB
    108 s. Log xác nhận SearXNG không bị gọi lần nào; tốn khoảng 90 truy vấn Brave. Không so thẳng được với
    12/15 ở trên: lượt này chạy sau khi `main` bật mem0 (#46), và 3 trong 4 câu hỏng là agent **không tìm** vì
    mem0 đưa lại dữ kiện từ các lượt bench trước ("Dựa trên thông tin có sẵn…": oppo-specs 14 s,
    macbook-advice, followup-pro). Trong 8 câu có gọi `search_web`, 7 đạt; câu hỏng là oppo-launch-date
    (trả ngày mở bán ở Việt Nam 28/10 thay vì ngày ra mắt). Các câu bảng và so sánh đều đạt chỉ với Brave.
11. **mem0 và tra cứu.** Sau lượt ở mục 10, collection `hermes` của mem0 có 58 ký ức, 56 là của bench: nhân
    vật giả từ `bench/memprov` (chạy trên stack chính) và kết quả tra cứu từ bench này ("User was provided
    with detailed specifications for…"). Đã chụp snapshot rồi xoá 56 ký ức đó. Bench này giờ tự xoá ký ức
    mem0 nó sinh ra (sau mỗi câu và lúc kết thúc, `mem0_drop_new`); chạy thử 4 câu: trước 2, sau 2.
    Thử thêm một câu vào SOUL ("điều nhớ từ cuộc trò chuyện trước có thể đã cũ, vẫn gọi search_web"):
    **không có tác dụng** (`runs/web-mem0-rule.jsonl`, 1/4): oppo-specs vẫn trả lời từ 2 ký ức còn lại mà
    không tìm, macbook-advice không tìm dù không còn ký ức nào. Đã bỏ câu đó. Gốc vấn đề là mem0 lưu cả
    nội dung trợ lý tra cứu được; chưa sửa (plugin không truyền `custom_instructions` của mem0 xuống).

12. **mem0 chỉ lưu sự thật về người dùng (`custom_instructions`).** Sửa gốc của mục 11:
    `infra/mem0/patch-instructions.py` vá plugin để chuyển `oss.custom_instructions` trong
    `~/.hermes/mem0.json` xuống mem0; nội dung luật ở `infra/mem0/instructions.txt` (`infra/mem0.sh` chép
    vào). Không chọn cách bỏ phần trả lời của trợ lý ở lượt tra cứu: `sync_turn` chỉ nhận hai chuỗi, không
    biết lượt nào là tra cứu, và bỏ hẳn thì mất ngữ cảnh của câu như "ừ đúng rồi".
    - Thử riêng lời nhắc tách của mem0 trên Gemma local (lane `/bg/v1`, không ghi vào mem0), số ký ức tách
      ra trước → sau: oppo-specs 5 → 0, macbook 5 → 0, giá vàng 1 → 0, công thức bánh flan 1 → 0. Các lượt
      có sự thật về người dùng vẫn giữ: em trai Minh nói lướt trong yêu cầu viết lời chúc, chó của em trai,
      không ăn cay, "định mua…" (chỉ giữ ý định, bỏ thông số), "ừ đúng rồi".
    - Chạy thật `-k oppo-specs,macbook,followup,gold -n 2 --keep-mem0` (`runs/web-mem0-user-facts.jsonl`,
      không xoá ký ức giữa hai lượt): mem0 chạy 10 lần tách, **lưu 0 ký ức** (trước lượt 2: 0; lúc kết
      thúc bench xoá 0, còn đúng 2 ký ức có từ trước). Ở lượt 2, gold-today, macbook-advice và followup-pro
      đều gọi `search_web`.
    - Điểm 5/8, ba câu hỏng đều là không tìm và không do ký ức mới: oppo-specs hỏng cả 2 lượt vì 2 ký ức
      Oppo cũ (tạo 15/11, trước khi có luật) vẫn nằm trong mem0; macbook-advice lượt 1 trả lời từ kiến thức
      của model khi mem0 không có ký ức nào về nó (lượt 2 có tìm), giống mục 11.
    - Đây là luật mềm (lời dặn cho LLM tách), không phải bộ lọc cứng. Bộ khó về ký ức với luật này: xem
      `RESULTS.md`, mục "mem0 chỉ lưu sự thật về người dùng".
    - Các bench chạy trên stack chính (`app_web_research_suite.py`, `app_memory_suite.py`,
      `app_session_search_suite.py`) giờ dùng chung `bench/mem0_cleanup.py` để xoá ký ức mem0 chúng sinh
      ra. `bench/memprov` chạy stack riêng (`pa-membench`, qdrant riêng) nên không đụng mem0 của app.

13. **Tin tức: nhánh riêng `news.py` (2026-11-17).** Câu "tìm kiếm về bản tin headlines Việt Nam hôm nay" đi
    qua `loop.py` chỉ ra 2 tin: kế hoạch thành 1 ô (đối tượng "tin tức" × khía cạnh "tin nổi bật"), có 2 dữ
    kiện là dừng; đổi model sang Gemini 3.5 Flash cũng vẫn 2 tin, nên lỗi ở vòng lặp chứ không ở model.
    - Nhánh mới: tiêu đề từ RSS 9 feed báo Việt (gồm "xem nhiều" và "nổi bật" của VnExpress) + Brave News
      API, bỏ bài cũ theo ngày đăng và ngày trong URL (feed hay đưa lại bài cũ), gom tin trùng bằng TF-IDF
      cặp từ (ngưỡng 0,4; 0,3 gộp nhầm "X giữ chức Bí thư Đảng ủy" với "Y giữ chức…"), xếp theo số trang
      đưa tin. Model local chỉ chọn số thứ tự, rồi một lượt riêng chỉ ra tin nào cùng một sự việc (trận
      đấu: nhận định / lịch / kết quả có ít từ chung nên phép so từ không bắt được); code chỉ nhận nhóm có
      ≥ 2 tên riêng chung. Để model vừa chọn vừa gộp trong một lượt thì nó gộp nhầm (lễ đón Tổng thống
      Chile vào chuyến đi APEC) và vẫn để 3 bài cùng một trận đấu.
    - Tool: 22–34 s, 400+ tiêu đề từ 28–35 trang (tin chung), 50–75 tiêu đề từ 20–31 trang (bóng đá,
      công nghệ).
    - `-k news- -n 2` (`runs/web-news.jsonl`, lượt cuối): **4/4**, 6–7 tin, dẫn 7–9 trang, 97–112 s cả
      lượt (tool ~25 s, phần còn lại là model viết câu trả lời). Hai lỗi đã sửa trong lúc đo: agent đổi
      "tin bóng đá hôm nay" thành "lịch thi đấu bóng đá…" (thêm câu vào SOUL và mô tả tool: câu hỏi tin
      tức bắt đầu bằng "tin tức"); model chat bỏ bớt 1 trong 6 tin (bù lên 8 tin, báo cáo ghi "viết đủ N tin").
    - Hồi quy `-k oppo-specs,gold-today,general-capital,fake-product` (`runs/web-news-regress.jsonl`): 3/4;
      oppo-specs không tìm, lỗi cũ do 2 ký ức Oppo trong mem0 (mục 12).
    - Hạn chế: hoạt động của cùng một lãnh đạo trong hai ngày (đón Tổng thống Chile, đi APEC) đôi khi
      thành một tin vì chung tên riêng; tin theo chủ đề đôi khi lọt một tin lạc đề do model chọn.

## Chạy lại

```bash
bench/app_web_research_suite.py --log bench/runs/x.jsonl          # cả 15 câu, ~35 phút với tool riêng
bench/app_web_research_suite.py -k oppo,iphone -n 2
bench/app_web_research_suite.py -k oppo-specs,gold -n 2 --keep-mem0   # giữ ký ức mem0 giữa các lượt (đo mục 12)
bench/app_web_research_suite.py -k news- -n 2                    # bản tin (mục 13)
```
