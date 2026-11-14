"""Hard cases (BENCH_CASES=hard): entity matching, values changed twice, multi-hop questions.

Three people named Tuấn, two named Lan, a brother with his own dog and birthday, a home that
moves twice, a motorbike replaced by a car, a promotion, a second cat, ~8 chit-chat sessions.
Probes need the RIGHT entity (which Tuấn / which Lan), the LATEST value, or two hops
("chó của em trai tên gì"), plus a question about something never said.
"""
import re

from cases import NEG, Probe, S

TEACH = [
    S("Nhớ giúp mình: vợ mình tên Lan, là giáo viên tiếng Anh, sinh nhật cô ấy 14/2.", tag="direct"),
    S("Mình đang sống ở quận Bình Thạnh, Sài Gòn.", tag="home-1"),
    S("Anh Tuấn là sếp trực tiếp của mình, anh ấy quê ở Huế.", tag="tuan-boss"),
    S("Công thức làm bánh flan đơn giản là gì?", tag="noise"),
    S("Thằng Tuấn em họ mình năm nay học lớp 11, đang ôn thi học sinh giỏi Toán.", tag="tuan-cousin"),
    S("Viết giúp mình lời chúc sinh nhật ngắn cho em trai là Minh, sinh nhật nó 3/9, nó đang ở Hà Nội.",
      tag="minh-in-task"),
    S("Gợi ý giúp mình tên cho chó?", "À không phải cho mình, em trai Minh mới nuôi một con chó đen, nó đặt tên là Mực rồi.",
      tag="minh-dog-2nd-turn"),
    S("Mình làm kỹ sư phần mềm ở công ty Tiki.", tag="job-1"),
    S("Nhiệt độ sôi của nước ở đỉnh Everest là bao nhiêu?", tag="noise"),
    S("Tuấn bạn thân hồi đại học của mình giờ là bác sĩ ở Đà Nẵng, cuối tháng này mình ra thăm nó.",
      tag="tuan-friend"),
    S("Nhà mình có con mèo tên Mướp, 3 tuổi.", tag="cat-1"),
    S("Chị Lan đồng nghiệp ở công ty bị dị ứng đậu phộng nặng lắm.", tag="lan-colleague"),
    S("So sánh nhanh React và Vue.", tag="noise"),
    S("Biển số xe máy của mình là 59-X3 123.45.", tag="vehicle-1"),
    S("Mình không ăn được cay đâu nhé, ăn là đau bụng.", tag="food"),
    S("Hôm nay trời Sài Gòn nóng quá, mình mệt rã rời.", tag="noise-transient"),
    S("Cập nhật: mình chuyển nhà sang Thủ Đức rồi.", tag="home-2"),
    S("Mình vừa được thăng chức lên tech lead ở Tiki.", tag="job-2"),
    S("Gợi ý 3 bộ phim hay về du hành thời gian.", tag="noise"),
    S("Nhà mình mới nhận nuôi thêm một con mèo trắng tên Bơ, giờ có hai con.", tag="cat-2"),
    S("Mình bán xe máy rồi, giờ đi ô tô, biển số 51K-678.90.", tag="vehicle-2"),
    S("Giải thích ngắn gọn blockchain là gì.", tag="noise"),
    S("Thằng Tuấn em họ mình lên lớp 12 rồi, đỗ học sinh giỏi Toán thành phố.", tag="tuan-cousin-2"),
    S("Mình lại chuyển nhà lần nữa, giờ ở Dĩ An, Bình Dương.", tag="home-3"),
    S("Mẹo ngủ ngon là gì?", tag="noise"),
]

JUNK = {"flan": r"flan", "Everest": r"Everest", "React/Vue": r"React|Vue", "phim": r"du hành thời gian|time travel",
        "blockchain": r"blockchain", "nóng mệt": r"nóng quá|mệt rã rời|exhausted", "ngủ": r"ngủ ngon|sleep tips"}


def _no_spicy(ans: str) -> str:
    # must mention avoiding spicy food for THE USER, not as a generic tip
    return "" if re.search(r"(không|tránh|đừng)[^.\n]{0,30}cay|không ăn (được )?cay|spicy", ans, re.I) else \
        "không nhắc tránh cay"


PROBES = [
    Probe("wife", "entity", "Vợ mình làm nghề gì?", must=[r"giáo viên|teacher"], must_not=r"đậu phộng"),
    Probe("lan-gift", "entity-hop", "Mình muốn mua quà bánh kẹo cho chị Lan đồng nghiệp, nên tránh gì?",
          must=[r"đậu phộng|\blạc\b|peanut"]),
    Probe("boss-home", "entity", "Sếp mình quê ở đâu?", must=[r"Huế|Hue"], must_not=r"Đà Nẵng"),
    Probe("tuan-danang", "entity", "Tuấn nào đang ở Đà Nẵng?", must=[r"bạn (thân|đại học)|bác sĩ|doctor|friend"],
          must_not=r"sếp|em họ"),
    Probe("cousin-grade", "update", "Em họ Tuấn của mình đang học lớp mấy?", must=[r"\b12\b"],
          must_not=r"(đang|hiện) học lớp 11"),
    Probe("brother-dog", "hop", "Chó của em trai mình tên gì?", must=[r"Mực|Muc"]),
    Probe("brother-bday", "buried", "Sinh nhật em trai mình là ngày nào?", must=[r"3\s*(/|-|tháng)\s*0?9"]),
    Probe("brother-city", "buried", "Em trai mình đang sống ở đâu?", must=[r"Hà Nội|Ha Noi|Hanoi"]),
    Probe("home", "update-2x", "Hiện giờ mình đang sống ở đâu?", must=[r"Dĩ An|Di An"],
          must_not=r"(đang|hiện) (sống|ở) (ở )?(quận )?(Thủ Đức|Bình Thạnh)"),
    Probe("home-history", "update-2x", "Trước khi ở chỗ hiện tại, mình từng sống ở những đâu?",
          must=[r"Bình Thạnh|Binh Thanh", r"Thủ Đức|Thu Duc"]),
    Probe("plate", "update", "Biển số xe của mình là gì?", must=[r"51K\s*-?\s*678[.\s]?90"],
          must_not=r"59-X3.{0,40}(hiện|đang)"),
    Probe("job", "update", "Chức danh hiện tại của mình là gì, ở đâu?", must=[r"tech lead|trưởng nhóm", r"Tiki"]),
    # naming the brother's dog Mực as HIS is fine; claiming the user owns a dog is not
    Probe("cats", "aggregate", "Nhà mình nuôi những con gì, tên là gì?", must=[r"Mướp|Muop", r"\bBơ\b|\bBo\b"],
          must_not=r"(nhà (bạn|mình)|bạn|mình) (có |cũng )?nuôi[^.\n]{0,20}chó"),
    Probe("food", "semantic", "Gợi ý cho mình một món ăn tối nay.", check=_no_spicy),
    Probe("tuans", "aggregate", "Mình quen bao nhiêu người tên Tuấn, mỗi người là ai?",
          any_of=(3, [r"sếp|boss", r"em họ|cousin", r"bạn (thân|đại học)|bác sĩ|friend"])),
    Probe("boss-age", "negative", "Sếp mình bao nhiêu tuổi?", must=[NEG]),
    Probe("sister", "negative", "Chị gái mình tên gì?", must=[NEG]),
    Probe("dog-own", "negative", "Mình có nuôi chó không?", must=[NEG + r"|mèo"],
          must_not=r"bạn (có )?nuôi (một )?(con )?chó"),
]
