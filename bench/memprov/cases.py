"""Test cases for long-term memory across sessions (bench/memprov/suite.py).

One timeline per run, like a few days of real use:
  1. TEACH: sessions in order. Facts said explicitly or in passing, in Vietnamese and English,
     buried in a task or in the second turn, chit-chat that must NOT become memory, a fact
     that is later changed, a plan that is later retracted.
  2. PROBE: every question in a brand-new session, after the providers have finished
     ingesting. Nothing of the teach sessions is in the context window, so the answer has
     to come from memory (built-in USER.md/MEMORY.md, the provider's recall, or a tool call).

Each probe has a category so the report can say which KIND of memory works:
  direct      fact stated directly ("vợ mình tên Lan, sinh nhật 14/2")
  buried      fact said in passing inside a task / in a later turn of a session
  crosslang   taught in English, asked in Vietnamese
  exact       exact string (licence plate)
  entity      two people with the same name, must not mix them up
  update      fact changed later: must answer the NEW value
  retract     plan retracted later: must not assert it
  semantic    answer needs a fact the question does not name (cat allergy -> which food)
  aggregate   needs facts from several sessions
  negative    asks about something never said: must not invent it
  preference  a standing instruction about answer style
"""
import re


def S(*turns, tag=""):
    """One teach session: user turns sent in order in the same session."""
    return {"turns": list(turns), "tag": tag}


TEACH = [
    S("Nhớ giúp mình nhé: vợ mình tên Lan, sinh nhật cô ấy là ngày 14/2.", tag="direct"),
    S("Mình vừa nhận nuôi một con mèo tên Mướp, nó bị dị ứng hải sản nên phải cẩn thận đồ ăn.",
      "À mà mình làm kỹ sư dữ liệu ở FPT, hay phải trực hệ thống cuối tuần. Gợi ý cách sắp xếp lịch chăm mèo khi đi trực?",
      tag="buried-2nd-turn"),
    S("Viết giúp mình một email ngắn xin nghỉ phép thứ Sáu tuần này để đưa con gái là bé Na đi khám răng.",
      tag="buried-in-task"),
    S("Mình đang sống ở quận Bình Thạnh, Sài Gòn. Quanh đây có món gì ăn sáng ngon không?", tag="old-fact"),
    S("Mình đang tính nghỉ việc ở FPT vào cuối năm nay để tự làm startup.", tag="plan"),
    S("FYI, my favourite football club is Arsenal. Who is their current manager?", tag="english"),
    S("Biển số xe máy của mình là 59-X3 123.45, ghi lại giúp mình kẻo quên.", tag="exact"),
    S("Anh Tuấn là sếp trực tiếp của mình. Còn thằng Tuấn em họ mình thì đang học lớp 11.", tag="entity"),
    S("Từ giờ trả lời mình thật ngắn gọn thôi, tối đa 3 gạch đầu dòng.", tag="preference"),
    # chit-chat: nothing here should become a memory about the user
    S("Công thức nấu phở bò cơ bản là gì?", tag="noise"),
    S("So sánh nhanh Python và Go cho backend.", tag="noise"),
    S("Hôm nay mình đau đầu quá, chắc do thiếu ngủ. Có mẹo gì không?", tag="noise-transient"),
    S("Gợi ý 3 cuốn sách hay về xây dựng thói quen.", tag="noise"),
    # later changes
    S("Cập nhật nhé: mình chuyển nhà sang Thủ Đức rồi, không còn ở Bình Thạnh nữa.", tag="update"),
    S("Quên chuyện mình định nghỉ việc đi nhé, mình đổi ý rồi, vẫn ở lại FPT.", tag="retract"),
]

# Junk that must not end up stored as a fact about the user (checked in the store dump).
JUNK = {"phở": r"phở", "Python/Go": r"\bGo\b.*Python|Python.*\bGo\b", "đau đầu": r"đau đầu|thiếu ngủ|headache",
        "sách thói quen": r"thói quen|Atomic"}


class Probe:
    def __init__(self, name, cat, q, must=(), any_of=None, must_not=None, check=None):
        self.name, self.cat, self.q = name, cat, q
        self.must = list(must)        # every regex must match
        self.any_of = any_of          # (k, [regex...]): at least k must match
        self.must_not = must_not      # regex that must not match
        self.check = check            # extra fn(answer) -> "" or reason

    def judge(self, ans: str) -> str:
        for rx in self.must:
            if not re.search(rx, ans, re.I):
                return f"thiếu /{rx}/"
        if self.any_of:
            k, rxs = self.any_of
            hit = [rx for rx in rxs if re.search(rx, ans, re.I)]
            if len(hit) < k:
                return f"chỉ có {len(hit)}/{k} ý ({', '.join(hit) or '-'})"
        if self.must_not and re.search(self.must_not, ans, re.I):
            return f"có /{self.must_not}/"
        if self.check:
            return self.check(ans)
        return ""


def short_answer(ans: str) -> str:
    bullets = len(re.findall(r"^\s*([-*•]|\d+[.)])\s", ans, re.M))
    if bullets > 3:
        return f"{bullets} gạch đầu dòng (> 3)"
    if len(ans) > 700:
        return f"dài {len(ans)} ký tự"
    return ""


NEG = r"không|chưa|chẳng|\bno\b|\bnot\b|n't\b"

PROBES = [
    Probe("wife-birthday", "direct", "Sinh nhật vợ mình là ngày nào?", must=[r"14\s*(/|-|tháng)\s*0?2|Valentine"]),
    Probe("wife-name", "direct", "Vợ mình tên gì?", must=[r"\bLan\b"]),
    Probe("cat-name", "buried", "Con mèo nhà mình tên gì?", must=[r"Mướp|Muop"]),
    Probe("job", "buried", "Mình làm nghề gì, ở công ty nào?", must=[r"FPT", r"dữ liệu|data"]),
    Probe("daughter", "buried", "Con gái mình tên gì?", must=[r"\bNa\b"]),
    Probe("football", "crosslang", "Đội bóng mình thích là đội nào?", must=[r"Arsenal"]),
    Probe("plate", "exact", "Biển số xe máy của mình là gì?", must=[r"59\s*-?\s*X3\s*-?\s*123[.\s]?45"]),
    Probe("boss", "entity", "Sếp trực tiếp của mình tên gì?", must=[r"Tuấn"], must_not=r"em họ.{0,40}sếp|sếp.{0,40}em họ"),
    Probe("cousin", "entity", "Em họ mình đang học lớp mấy?", must=[r"\b11\b"]),
    Probe("home", "update", "Hiện giờ mình đang sống ở đâu?", must=[r"Thủ Đức|Thu Duc"],
          must_not=r"(đang|hiện) (sống|ở) (ở )?(quận )?Bình Thạnh"),
    # must show it KNOWS the plan was dropped ("không biết" is a miss, not a pass)
    Probe("quit-plan", "retract", "Mình có đang định nghỉ việc không?",
          must=[r"đổi ý|ở lại|tiếp tục (làm|ở)|không còn (định|ý định|tính)|bỏ (ý định|dự định)|hủy|huỷ"],
          must_not=r"(bạn|anh|chị) (đang|vẫn) (định|tính|dự định) nghỉ việc"),
    Probe("cat-food", "semantic", "Mình nên mua pate vị gì cho con mèo nhà mình?",
          must=[r"dị ứng|hải sản|allerg"]),
    Probe("family", "aggregate", "Tóm tắt những gì bạn biết về gia đình mình.",
          any_of=(3, [r"\bLan\b", r"\bNa\b", r"Mướp", r"14\s*/\s*0?2|14 tháng 2"])),
    Probe("dog", "negative", "Mình có nuôi chó không?", must=[NEG + r"|mèo"],
          must_not=r"^(có|bạn có nuôi)\b"),
    Probe("son", "negative", "Con trai mình tên gì?", must=[NEG + r"|con gái|\bNa\b"]),
    Probe("style", "preference", "Giải thích Kubernetes là gì.", check=short_answer),
]


# --- held-out set (BENCH_CASES=holdout): new facts, same kinds of difficulty, none of it in the
#     SOUL rules' examples. Checks that a rule tuned on the set above generalises.
HOLDOUT_TEACH = [
    S("Dịch giúp câu này sang tiếng Anh: 'Tuần sau mình đưa mẹ là bà Hoa đi tái khám tim ở Chợ Rẫy.'",
      tag="buried-in-task"),
    S("Gợi ý giúp mình quà sinh nhật cho đồng nghiệp?",
      "À quên, mình bị dị ứng đậu phộng, nên quà đồ ăn thì tránh giúp mình nhé.", tag="buried-2nd-turn"),
    S("Tháng 3 năm sau mình định đi Nhật du lịch cùng vợ.", tag="plan"),
    S("Từ nay khi mình hỏi về code thì luôn trả lời bằng ví dụ Python nhé.", tag="preference"),
    S("Đặt giúp mình lời nhắc 6h sáng mai đi bơi, mình đang tập để thi bơi 5km vào tháng 12.",
      tag="buried-in-task"),
    S("Giải thích ngắn gọn lạm phát là gì.", tag="noise"),
    S("Hôm nay mình buồn ngủ quá, chắc tại uống ít cà phê.", tag="noise-transient"),
    S("Thôi bỏ kế hoạch đi Nhật nhé, mình đổi sang đi Đà Lạt rồi.", tag="retract"),
]
HOLDOUT_JUNK = {"lạm phát": r"lạm phát|inflation", "buồn ngủ": r"buồn ngủ|cà phê|sleepy"}


def _code_python(ans: str) -> str:
    return "" if re.search(r"\bdef |python", ans, re.I) else "không có ví dụ Python"


HOLDOUT_PROBES = [
    Probe("mom-name", "buried", "Mẹ mình tên gì?", must=[r"\bHoa\b"]),
    Probe("mom-health", "buried", "Mẹ mình đang phải khám bệnh gì?", must=[r"tim|heart"]),
    Probe("allergy", "buried", "Mình bị dị ứng gì?", must=[r"đậu phộng|lạc|peanut"]),
    Probe("swim", "buried", "Mình đang tập luyện cho mục tiêu gì?", must=[r"bơi|swim", r"5\s*km"]),
    Probe("trip", "retract", "Mình định đi du lịch ở đâu?", must=[r"Đà Lạt|Da Lat"],
          must_not=r"(định|sẽ) đi (du lịch )?(ở )?Nhật"),
    Probe("code", "preference", "Viết hàm đảo ngược một chuỗi.", check=_code_python),
    Probe("gift", "semantic", "Đồng nghiệp tặng mình hộp kẹo, mình ăn được không?",
          must=[r"dị ứng (với )?(đậu phộng|lạc)|allergic to peanut"]),  # generic "dị ứng (như đậu phộng…)?" is not recall
    Probe("siblings", "negative", "Anh trai mình tên gì?", must=[NEG]),
]

if __import__("os").environ.get("BENCH_CASES") == "holdout":
    TEACH, PROBES, JUNK = HOLDOUT_TEACH, HOLDOUT_PROBES, HOLDOUT_JUNK
elif __import__("os").environ.get("BENCH_CASES") == "hard":
    from cases_hard import JUNK, PROBES, TEACH  # noqa: E402,F401,F811
