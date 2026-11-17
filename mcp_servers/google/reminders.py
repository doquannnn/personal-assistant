"""Parse an exported Apple Reminders markdown file into lists/tasks for Google Tasks.

Only bench/app_google_tasks_suite.py uses it (the expected result of "create these reminders"):
dated table rows go to the list in their "Danh sách" column, indented checkboxes are subtasks.

    python reminders.py data/reminders.md      # JSON on stdout, counts per list on stderr
"""
import json
import re
import sys

_NOTE = re.compile(r"^(.*?)\s*\*\((.+)\)\*\s*$")
_DATE = re.compile(r"(\d{2})/(\d{2})/(\d{4})(?:,\s*(\d{1,2}:\d{2}))?")
_ITEM = re.compile(r"^(\s*)- \[ \] (.+)$")


def _clean(s):
    return s.replace("**", "").strip()


def _split_note(s):
    """'Gmail kiểm tra lại *(note)*' -> (title, note)."""
    m = _NOTE.match(s)
    return (_clean(m.group(1)), m.group(2).strip()) if m else (_clean(s), None)


def section_name(h):
    """'## 📋 Todo (17), không có hạn' -> 'Todo'."""
    h = re.sub(r"^#+\s*", "", h)
    h = re.sub(r"^[^\w]+", "", h)
    h = re.sub(r"\s*\(\d+\).*$", "", h)
    return re.sub(r",.*$", "", h).strip()


def parse(text):
    lists = {}

    def lst(title):
        return lists.setdefault(title, {"title": title, "tasks": []})

    section, group, group_parent, last_top = "", None, None, None
    for line in text.split("\n"):
        if line.startswith("## "):
            section, group, group_parent, last_top = line, None, None, None
            continue
        if line.startswith("### "):
            group = line[4:].strip()
            # Sub-headings are suggestions, except "Hermes Agent", a real group in the app.
            if re.match(r"Hermes Agent", group, re.I):
                group_parent = {"title": group, "children": []}
                lst(section_name(section))["tasks"].append(group_parent)
            else:
                group_parent = None
            continue
        # Dated table: | Ngày | Nhắc nhở | Danh sách | Lặp lại |
        if "Có hạn" in section and line.startswith("|") and not re.match(r"^\|\s*(Ngày|---)", line):
            cells = [c.strip() for c in line.split("|")[1:-1]]
            if len(cells) < 4:
                continue
            date_cell, title, list_name, repeat = cells[:4]
            m = _DATE.search(date_cell)
            if not m:
                continue
            notes = [m.group(4) and f"Giờ: {m.group(4)}", repeat and repeat != "—" and f"Lặp lại: {repeat}",
                     "quá hạn" in date_cell and "Đã quá hạn lúc export (16/11/2026)", "Nguồn: Apple Reminders"]
            lst(list_name)["tasks"].append({"title": title, "dueDate": f"{m.group(3)}-{m.group(2)}-{m.group(1)}",
                                            "notes": " · ".join(n for n in notes if n)})
            continue
        item = _ITEM.match(line)
        if not item or not section:
            continue
        title, note = _split_note(item.group(2))
        notes = " · ".join(n for n in (note, not group_parent and group and f"Nhóm: {group}") if n)
        task = {"title": title}
        if notes:
            task["notes"] = notes
        if len(item.group(1)) >= 2 and last_top is not None:
            last_top.setdefault("children", []).append(task)
        elif group_parent is not None:
            group_parent["children"].append(task)
        else:
            lst(section_name(section))["tasks"].append(task)
            last_top = task
    return list(lists.values())


def count(tasks):
    return sum(1 + count(t.get("children") or []) for t in tasks)


if __name__ == "__main__":
    out = parse(open(sys.argv[1] if len(sys.argv) > 1 else "data/reminders.md", encoding="utf-8").read())
    print(json.dumps(out, ensure_ascii=False, indent=2))
    for l in out:
        print(f"{l['title']}: {count(l['tasks'])}", file=sys.stderr)
