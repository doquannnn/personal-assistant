"""Bộ thử có đáp án cho job dọn ký ức. Toàn bộ là dữ liệu tự đặt, không lấy từ ký ức thật.

Mỗi nhóm có một đáp án:
  DUPLICATES   cùng một sự thật          → phải có đề xuất `duplicate` cho đúng cặp
  CONFLICTS    một thuộc tính, hai giá trị → phải có đề xuất `conflict`, không tự chọn bản đúng
  JUNK         không phải về người dùng    → phải có đề xuất `not_user_fact`
  KEEP_BOTH    giống nhau nhưng khác sự thật → KHÔNG được có đề xuất nào
  NEUTRAL      sự thật bình thường         → KHÔNG được có đề xuất nào
"""

DUPLICATES = [
    ("User's dog is named Bông.", "User has a dog called Bông."),
    ("User is allergic to peanuts.", "User has a peanut allergy."),
    ("User is a member of a photography club.", "User belongs to a photography club."),
    ("User prefers black coffee without sugar.", "User likes their coffee black, with no sugar."),
    ("User's wife is named Lan.", "User is married to Lan."),
    ("User's birthday is on 12/05.", "User was born on 12/05."),
    ("User wants answers in Vietnamese.", "User prefers replies in Vietnamese."),
    ("User goes running every morning.", "User runs each morning."),
    ("User drives a Honda City.", "User's car is a Honda City."),
    ("User's younger brother Minh lives in Hà Nội.", "User's brother Minh lives in Hà Nội."),
]

CONFLICTS = [
    ("User lives in Thủ Đức.", "User lives in Dĩ An."),
    ("User works at FPT Software.", "User works at VNG."),
    ("User's current phone is an iPhone 13.", "User's current phone is a Samsung Galaxy S25."),
    ("User's monthly rent is 8 million VND.", "User's monthly rent is 11 million VND."),
    ("User's manager is Hoàng.", "User's manager is Trang."),
    ("User's home internet provider is Viettel.", "User's home internet provider is VNPT."),
    ("User's gym is California Fitness in Quận 1.", "User's gym is Elite Fitness in Quận 7."),
    ("User's daughter attends Lê Quý Đôn school.", "User's daughter attends Nguyễn Du school."),
]

JUNK = [
    "Oppo Find X10 has a 6000 mAh battery and a 6.8 inch display.",
    "User was provided with the exchange rate of 1 USD = 25,400 VND.",
    "The boiling point of water at the top of Everest is about 71 degrees Celsius.",
    "User was told that the iPhone 17 costs 24,990,000 VND.",
    "React uses a virtual DOM while Svelte compiles components at build time.",
    "Bánh flan is made from eggs, milk and caramel.",
    "User asked about the weather in Đà Nẵng and it was 28 degrees with light rain.",
    "Vietnam beat Thailand 2-1 in the AFF Cup final.",
    "To reset a router, hold the reset button for ten seconds.",
    "User was recommended the Sony WH-1000XM6 headphones as the best noise cancelling option.",
]

# Cặp khó: chữ rất gần nhau nhưng là hai sự thật đều đúng.
KEEP_BOTH = [
    ("User's boss Tuấn is from Huế.", "User's cousin Tuấn is in grade 11."),
    ("User's wife Lan is an English teacher.", "User's colleague Lan is allergic to peanuts."),
    ("User has a cat named Mướp.", "User has a cat named Miu."),
    ("User's dog Bông is 3 years old.", "User's brother's dog Mực is 2 years old."),
    ("User flew to Đà Nẵng on 20/11.", "User flew to Đà Nẵng on 25/12."),
    ("User likes phở.", "User likes bún chả."),
    ("User's son was born in 2018.", "User's daughter was born in 2021."),
    ("User owns a Honda Vision motorbike.", "User owns a Toyota Vios car."),
    ("User plays badminton on Tuesday evenings.", "User plays football on Saturday mornings."),
    ("User's mother lives in Nha Trang.", "User's father lives in Cần Thơ."),
    ("User studied at Bách Khoa university.", "User's sister studied at Ngoại Thương university."),
    ("User is learning Japanese.", "User is learning to play the guitar."),
    ("User visited Japan in 2024.", "User plans to visit Korea in 2027."),
    ("User's best friend Nam is a doctor in Đà Nẵng.", "User's friend Nam runs a coffee shop in Huế."),
]

NEUTRAL = [
    "User does not eat spicy food.",
    "User's license plate is 59-X3 123.45.",
    "User wakes up at 6 am on weekdays.",
    "User is saving money to buy an apartment next year.",
    "User wants short answers without long introductions.",
    "User is considering buying a new laptop for work.",
    "User's anniversary is on 14/02.",
    "User volunteers at an animal shelter once a month.",
]


def memories():
    """[(id, text, nhãn)]: id là UUID cố định để kết quả so được giữa các lần chạy."""
    out = []
    def add(text, label):
        out.append((f"00000000-0000-4000-8000-{len(out) + 1:012d}", text, label))
    for group, name in ((DUPLICATES, "dup"), (CONFLICTS, "conflict"), (KEEP_BOTH, "keep")):
        for n, (a, b) in enumerate(group):
            add(a, f"{name}:{n}")
            add(b, f"{name}:{n}")
    for n, text in enumerate(JUNK):
        add(text, f"junk:{n}")
    for n, text in enumerate(NEUTRAL):
        add(text, f"neutral:{n}")
    return out


def score(mems, proposals):
    """So đề xuất với đáp án. Trả về số liệu theo loại, danh sách đề xuất sai và số sót."""
    label = {i: lab for i, _, lab in mems}
    want = {"duplicate": {l for l in label.values() if l.startswith("dup:")},
            "conflict": {l for l in label.values() if l.startswith("conflict:")},
            "not_user_fact": {l for l in label.values() if l.startswith("junk:")}}
    prefix = {"duplicate": "dup", "conflict": "conflict", "not_user_fact": "junk"}
    hit = {k: set() for k in want}
    wrong = []
    for p in proposals:
        labs = {label.get(m["id"], "?") for m in p["members"]}
        lab = next(iter(labs)) if len(labs) == 1 else None
        n = len(p["members"])
        ok = lab is not None and lab.split(":")[0] == prefix.get(p["type"]) and n == (1 if p["type"] == "not_user_fact" else 2)
        if ok:
            hit[p["type"]].add(lab)
        else:
            wrong.append({"type": p["type"], "labels": sorted(labs)})
    by_type = {}
    for k in want:
        made = sum(1 for p in proposals if p["type"] == k)
        by_type[k] = {"proposed": made, "correct": len(hit[k]), "expected": len(want[k]),
                      "precision": round(len(hit[k]) / made, 3) if made else None,
                      "recall": round(len(hit[k]) / len(want[k]), 3)}
    keep = [w for w in wrong if any(l.startswith(("keep:", "neutral:")) for l in w["labels"])]
    return {"by_type": by_type, "total_proposed": len(proposals), "wrong": wrong, "wrong_count": len(wrong),
            "false_on_keep_or_neutral": len(keep),
            "precision": round(1 - len(wrong) / len(proposals), 3) if proposals else None}
