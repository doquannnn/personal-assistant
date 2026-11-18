#!/usr/bin/env python3
"""The morning Telegram report, assembled from recorded data only (no LLM writes the numbers).

    report.py            send the report of the night that just ended
    report.py --dry      print it instead        report.py --day 2026-11-18   another day
"""
import argparse
import datetime as dt
import json

import bugs
import simlib

ACTORS = ("assistant", "sim")
SECTIONS = {
    "reminder": [("task.create", "Tạo mới"), ("task.complete", "Hoàn thành"), ("task.delete", "Huỷ / xoá"), ("task.update", "Sửa / dời"),
                 ("task.reopen", "Mở lại"), ("task.move", "Chuyển")],
    "calendar": [("event.create", "Tạo mới"), ("event.update", "Sửa / dời"), ("event.delete", "Huỷ")],
    "mail": [("mail.send", "Đã gửi"), ("mail.draft", "Nháp"), ("mail.read", "Đã đọc")],
}


def clean(title):
    return " ".join(str(title or "(không tên)").replace(simlib.TAG, "").split())


def when(row):
    value = row.get("start") or row.get("due")
    if not value:
        return ""
    try:
        t = dt.datetime.fromisoformat(value)
        return f" ({t:%d/%m %H:%M})" if "T" in value else f" ({t:%d/%m})"
    except ValueError:
        return f" ({value})"


def lines_for(rows, kinds, limit=6):
    out = []
    for kind, label in kinds:
        hits = [r for r in rows if r.get("kind") == kind]
        if not hits:
            continue
        out.append(f"{label}: {len(hits)}")
        out += [f"  • {clean(r.get('title'))}{when(r)}" for r in hits[:limit]]
        if len(hits) > limit:
            out.append(f"  … và {len(hits) - limit} mục nữa")
    return out or ["Không có hoạt động."]


def overdue(truth, today):
    return [t for t in (truth or {}).get("tasks", []) if t.get("status") == "needsAction" and t.get("due") and t["due"] < today]


def build(day, rows, night, all_bugs, truth, today):
    rows = [r for r in rows if r.get("day") == day and r.get("decision") == "allow" and r.get("actor") in ACTORS]
    d = dt.date.fromisoformat(day)
    status = {"ok": "✅ Hoàn tất", "partial": "⚠️ Chạy một phần", "failed": "❌ Lỗi", "halted": "🛑 Đã dừng khẩn cấp"}
    out = [f"🧪 Báo cáo mô phỏng ngày {d:%d/%m/%Y}", ""]
    if not night:
        out += ["❌ Đêm qua không có lần chạy nào (máy tắt hoặc timer không chạy).", ""]
    else:
        out.append(f"{status.get(night.get('status'), night.get('status'))} · {night.get('turns', 0)} lượt chat · {night.get('minutes', 0)} phút")
        if night.get("reason"):
            out.append(f"Lý do: {night['reason']}")
        out.append("")
    out += ["📌 REMINDER"] + lines_for(rows, SECTIONS["reminder"])
    late = overdue(truth, today)
    if late:
        out.append(f"Đang quá hạn: {len(late)}")
        out += [f"  • {clean(t['title'])} (hạn {t['due']})" for t in late[:6]]
    out += ["", "📅 LỊCH"] + lines_for(rows, SECTIONS["calendar"])
    out += ["", "✉️ MAIL (chỉ mail của agent)"] + lines_for(rows, SECTIONS["mail"])
    new = [b for b in all_bugs if b.get("new_on") == day]
    back = [b for b in all_bugs if b.get("regressed_on") == day]
    seen = [b for b in all_bugs if b.get("last_seen") == day and b not in new and b not in back and b["status"] in bugs.ACTIVE]
    active = [b for b in all_bugs if b["status"] in bugs.ACTIVE]
    counts = {s: sum(b["severity"] == s for b in active) for s in bugs.SEVERITY}
    out += ["", f"🐞 BUG: {len(new)} mới · {len(back)} tái phát · {len(active)} đang mở "
                f"({counts['high']} nặng, {counts['medium']} vừa, {counts['low']} nhẹ)"]
    icon = {"high": "🔴", "medium": "🟠", "low": "🟡"}
    for title, group in (("Mới", new), ("Tái phát", back), ("Vẫn còn", seen)):
        if group:
            out.append(f"{title}:")
            out += [f"{icon[b['severity']]} {b['id']} {b['title']}" for b in sorted(group, key=lambda b: bugs.SEVERITY.index(b["severity"]))[:10]]
            if len(group) > 10:
                out.append(f"… và {len(group) - 10} bug nữa")
    cover = (night or {}).get("coverage")
    if cover:
        used = sum(1 for n in cover.values() if n)
        out += ["", f"🧭 Độ phủ tool: {used}/{len(cover)}"]
        if used < len(cover):
            out.append("Chưa thử: " + ", ".join(k for k, n in cover.items() if not n))
    if active:
        out += ["", "Muốn sửa bug nào, nhắn Claude: fix bug SIM-xxx"]
    return "\n".join(out)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dry", action="store_true"), p.add_argument("--day", default=simlib.sim_day())
    a = p.parse_args()
    d = simlib.NIGHTS / a.day
    load = lambda f: json.loads((d / f).read_text(encoding="utf-8")) if (d / f).exists() else None  # noqa: E731
    text = build(a.day, simlib.guard_rows(day=a.day), load("night.json"), bugs.load(), load("truth.json"), dt.date.today().isoformat())
    if a.dry:
        print(text)
    else:
        simlib.telegram_send(text)
        print(f"report for {a.day} sent ({len(text)} chars)")


if __name__ == "__main__":
    main()
