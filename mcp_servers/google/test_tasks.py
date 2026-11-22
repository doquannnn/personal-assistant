"""Google Tasks tools against the in-memory fake Google (fake_tasks.py); no network, no `mcp` package.
Ported from the Node server's test/e2e.ts.  python3 -m unittest test_tasks"""
import json
import unittest

import reminders
import tasks
from fake_tasks import FakeTasks
from google_api import ApiError, Google


class Base(unittest.TestCase):
    def setUp(self):
        self.fake = FakeTasks()
        self.g = Google("mock", "mock", "mock", "Asia/Ho_Chi_Minh", http=self.fake)

    def call(self, name, **args):
        return tasks.call(self.g, name, args)

    def titles(self, **args):
        return [t["title"] for t in self.call("find-tasks", **args)["tasks"]]


class Tools(Base):
    def test_definitions_match_handlers(self):
        names = [t["name"] for t in tasks.TOOLS]
        self.assertEqual(len(names), 12)
        self.assertEqual(set(names), set(tasks.HANDLERS))
        for t in tasks.TOOLS:
            self.assertEqual(t["inputSchema"]["type"], "object")
            self.assertTrue(t["description"])
        json.dumps(tasks.TOOLS)

    def test_lists(self):
        made = self.call("add-tasklists", titles=["Work", "Me"])
        self.assertEqual([m["status"] for m in made], ["created", "created"])
        self.assertEqual(self.call("add-tasklists", titles=["Work"])[0], {"id": made[0]["id"], "title": "Work", "status": "exists"})
        self.assertEqual(self.call("add-tasklists", titles=["Work"], allowDuplicates=True)[0]["status"], "created")
        self.assertEqual([l["title"] for l in self.call("find-tasklists", search="me")], ["Me"])
        ren = self.call("update-tasklists", lists=[{"tasklist": "me", "title": "Cá nhân"}])   # by title, any case
        self.assertEqual(ren, [{"id": made[1]["id"], "title": "Cá nhân"}])

    def test_add_task_subtask_and_dates(self):
        tl = self.call("add-tasklists", titles=["T"])[0]["id"]
        parent = self.call("add-tasks", tasks=[{"tasklist": tl, "title": "Mua đồ", "dueDate": "2026-11-20", "notes": "Giờ: 18:00"}])[0]
        child = self.call("add-tasks", tasks=[{"tasklist": "T", "title": "Sữa chua Hy Lạp", "parentId": parent["id"]}])[0]
        self.assertEqual(parent["due"], "2026-11-20")
        self.assertEqual(parent["tasklistId"], tl)
        self.assertEqual(child["parentId"], parent["id"])
        self.assertNotIn("notes", child)                      # absent fields are left out, like the Node server

    def test_nested_subtasks_and_batch_keep_order(self):
        tl = self.call("add-tasklists", titles=["T"])[0]["id"]
        nested = self.call("add-tasks", tasks=[{"tasklist": tl, "title": "Tìm hiểu router", "subtasks": [
            {"title": "DNS"}, {"title": "VPN", "dueDate": "2026-11-01"}, {"title": "NAT"}]}])[0]
        self.assertEqual([k["parentId"] for k in nested["subtasks"]], [nested["id"]] * 3)
        self.assertEqual(self.titles(tasklist=tl, parentId=nested["id"]), ["DNS", "VPN", "NAT"])
        self.assertEqual(nested["subtasks"][1]["due"], "2026-11-01")       # a past due date is kept
        self.call("add-tasks", tasks=[{"tasklist": tl, "title": t} for t in ("Một", "Hai", "Ba")])
        top = [t["title"] for t in self.call("find-tasks", tasklist=tl)["tasks"] if "parentId" not in t]
        self.assertEqual(top[:3], ["Một", "Hai", "Ba"])

    def test_update_complete_move_delete(self):
        tl = self.call("add-tasklists", titles=["T"])[0]["id"]
        parent = self.call("add-tasks", tasks=[{"tasklist": tl, "title": "Mua đồ", "dueDate": "2026-11-20", "notes": "x"}])[0]
        child = self.call("add-tasks", tasks=[{"tasklist": tl, "title": "Con", "parentId": parent["id"]}])[0]
        upd = self.call("update-tasks", tasks=[{"tasklist": tl, "id": parent["id"], "title": "Mua đồ siêu thị",
                                                 "dueDate": "2026-11-21", "notes": None}])[0]
        self.assertEqual((upd["title"], upd["due"]), ("Mua đồ siêu thị", "2026-11-21"))
        self.assertNotIn("notes", upd)                                      # null clears
        self.assertNotIn("due", self.call("update-tasks", tasks=[{"tasklist": tl, "id": parent["id"], "dueDate": None}])[0])

        done = self.call("complete-tasks", tasks=[{"tasklist": tl, "id": child["id"]}])[0]
        self.assertEqual(done["status"], "completed")
        self.assertEqual(self.call("find-tasks", tasklist=tl)["count"], 1)
        self.assertEqual(self.call("find-tasks", tasklist=tl, includeCompleted=True)["count"], 2)
        again = self.call("uncomplete-tasks", tasks=[{"tasklist": tl, "id": child["id"]}])[0]
        self.assertEqual(again["status"], "needsAction")
        self.assertNotIn("completed", again)

        self.assertNotIn("parentId", self.call("move-task", tasklist=tl, id=child["id"]))   # un-nest
        other = self.call("add-tasklists", titles=["Khác"])[0]["id"]
        moved = self.call("move-task", tasklist=tl, id=child["id"], destinationTasklist="khác")
        self.assertEqual(moved["tasklistId"], other)
        self.assertEqual(self.titles(tasklist=other), ["Con"])

        self.assertEqual(self.call("delete-object", type="task", tasklist=other, id=child["id"])["deleted"], "task")
        self.assertEqual(self.call("delete-object", type="tasklist", tasklist=other)["deleted"], "tasklist")
        self.assertEqual(self.call("find-tasklists", search="Khác"), [])

    def test_dates_and_overview(self):
        tl = self.call("add-tasklists", titles=["T"])[0]["id"]
        today = tasks._today(self.g)
        rows = [("quá hạn", tasks.add_days(today, -3)), ("hôm nay", today), ("tuần sau", tasks.add_days(today, 7)), ("không hạn", None)]
        self.call("add-tasks", tasks=[{"tasklist": tl, "title": t, **({"dueDate": d} if d else {})} for t, d in rows])
        by_date = lambda **a: [t["title"] for t in self.call("find-tasks-by-date", **a)["tasks"]]  # noqa: E731
        self.assertEqual(by_date(), ["hôm nay"])                                     # default: today only
        self.assertEqual(by_date(overdue=True), ["quá hạn"])
        self.assertEqual(by_date(startDate=today, endDate=tasks.add_days(today, 7)), ["hôm nay", "tuần sau"])  # inclusive
        self.assertEqual(by_date(startDate=tasks.add_days(today, 7), tasklist="T"), ["tuần sau"])
        ov = self.call("get-overview")
        row = next(o for o in ov["lists"] if o["title"] == "T")
        self.assertEqual((row["open"], row["overdue"], row["dueToday"]), (4, 1, 1))
        # SIM-025: the tasks themselves, not just counts, so "what is due today" cannot be missed.
        self.assertEqual(ov["today"], today)
        self.assertEqual([(t["title"], t["tasklist"]) for t in ov["dueTodayTasks"]], [("hôm nay", "T")])
        self.assertEqual([t["title"] for t in ov["overdueTasks"]], ["quá hạn"])

    def test_slipped_list_name(self):  # SIM-026: the model wrote "Nh Nhà cửa" for "Nhà cửa"
        self.call("add-tasklists", titles=["Nhà cửa", "Việc nhà"])
        t = self.call("add-tasks", tasks=[{"tasklist": "Nhà cửa", "title": "giặt đồ"}])[0]
        for ref in ("Nh Nhà cửa", "nha cua"):
            done = self.call("complete-tasks", tasks=[{"id": t["id"], "tasklist": ref}])[0]
            self.assertEqual(done["status"], "completed")
        with self.assertRaisesRegex(tasks.ToolError, "not found"):
            self.call("complete-tasks", tasks=[{"id": t["id"], "tasklist": "Nhà cửa Việc nhà"}])  # two candidates

    def test_by_date_accepts_words_for_dates(self):  # SIM-002
        tl = self.call("add-tasklists", titles=["T"])[0]["id"]
        today = tasks._today(self.g)
        self.call("add-tasks", tasks=[{"tasklist": tl, "title": "cũ", "dueDate": tasks.add_days(today, -2)},
                                      {"tasklist": tl, "title": "mai", "dueDate": tasks.add_days(today, 1)}])
        found = lambda **a: [t["title"] for t in self.call("find-tasks-by-date", **a)["tasks"]]  # noqa: E731
        self.assertEqual(found(overdue=True, startDate="today"), ["cũ"])
        self.assertEqual(found(startDate="tomorrow"), ["mai"])
        self.assertEqual(found(startDate="Hôm nay", endDate="ngày mai"), ["mai"])

    def test_find_ignores_accents_and_a_wrong_list(self):  # SIM-008
        self.call("add-tasklists", titles=["Du lịch"])
        self.call("add-tasks", tasks=[{"tasklist": "Du lịch", "title": "Đặt vé máy bay"},
                                      {"tasklist": "Du lịch", "title": "dat khach san"}])
        self.assertEqual(self.titles(search="dat ve may bay"), ["Đặt vé máy bay"])
        self.assertEqual(self.titles(search="đặt khách sạn"), ["dat khach san"])
        found = self.call("find-tasks", search="dat ve may bay", tasklist="@default")
        self.assertEqual((found["count"], found["searchedAllLists"]), (1, True))
        self.assertEqual(found["tasks"][0]["tasklist"], "Du lịch")
        self.assertNotIn("searchedAllLists", self.call("find-tasks", search="dat ve", tasklist="Du lịch"))

    def test_find_falls_back_to_completed_tasks(self):  # SIM-017, SIM-020
        tl = self.call("add-tasklists", titles=["Việc của tôi"])[0]["id"]
        t = self.call("add-tasks", tasks=[{"tasklist": tl, "title": "Mua sữa"}])[0]
        self.call("complete-tasks", tasks=[{"tasklist": tl, "id": t["id"]}])
        found = self.call("find-tasks", search="sữa")
        self.assertEqual((found["count"], found.get("onlyCompletedMatches")), (1, True))
        self.call("uncomplete-tasks", tasks=[{"tasklist": tl, "id": t["id"]}])
        self.assertNotIn("onlyCompletedMatches", self.call("find-tasks", search="sữa"))
        self.assertEqual(self.call("find-tasks", search="trứng")["count"], 0)

    def test_update_accepts_due_and_rejects_empty_patch(self):  # SIM-018, SIM-019
        tl = self.call("add-tasklists", titles=["T"])[0]["id"]
        t = self.call("add-tasks", tasks=[{"tasklist": tl, "title": "Ký hợp đồng thuê kho", "due": "2026-11-23"}])[0]
        self.assertEqual(t["due"], "2026-11-23")
        upd = self.call("update-tasks", tasks=[{"tasklist": tl, "id": t["id"], "due": "2026-11-25"}])[0]
        self.assertEqual(upd["due"], "2026-11-25")
        upd = self.call("update-tasks", tasks=[{"tasklist": tl, "id": t["id"], "dueDate": "2026-11-26T00:00:00Z"}])[0]
        self.assertEqual(upd["due"], "2026-11-26")
        with self.assertRaises(tasks.ToolError):
            self.call("update-tasks", tasks=[{"tasklist": tl, "id": t["id"], "deadline": "2026-11-27"}])

    def test_pagination(self):
        self.call("add-tasks", tasks=[{"tasklist": "@default", "title": f"việc {i:03d}"} for i in range(100)])
        self.call("add-tasks", tasks=[{"tasklist": "@default", "title": f"thêm {i}"} for i in range(30)])
        found = self.call("find-tasks", tasklist="@default")
        self.assertEqual(found["count"], 130)                       # more than one page of 100
        self.assertEqual(len(self.call("find-tasks", tasklist="@default", limit=5)["tasks"]), 5)
        self.assertEqual(self.call("find-tasks", search="THÊM 2")["count"], 11)   # 2, 20..29; case-insensitive

    def test_guard_rails(self):
        with self.assertRaisesRegex(tasks.ToolError, "default list"):
            self.call("delete-object", type="tasklist", tasklist="@default")
        with self.assertRaisesRegex(tasks.ToolError, 'not found. Existing: My Tasks'):
            self.call("find-tasks", tasklist="Không tồn tại")
        with self.assertRaisesRegex(tasks.ToolError, "id is required"):
            self.call("delete-object", type="task", tasklist="@default")
        with self.assertRaisesRegex(tasks.ToolError, "Unknown tool"):
            self.call("nope")
        with self.assertRaisesRegex(tasks.ToolError, "Invalid date"):
            tasks.to_due("20/11/2026")
        self.assertEqual(tasks.to_due("2026-11-24T09:00:00+07:00"), "2026-11-24T00:00:00.000Z")

    def test_delete_tasklist_when_model_copies_type_into_tasklist(self):
        tl = self.call("add-tasklists", titles=["Xoá tôi"])[0]["id"]
        r = self.call("delete-object", type="tasklist", tasklist="tasklist", id=tl)
        self.assertEqual((r["deleted"], r["title"]), ("tasklist", "Xoá tôi"))

    def test_deleting_a_parent_removes_subtasks(self):
        p = self.call("add-tasks", tasks=[{"tasklist": "@default", "title": "cha", "subtasks": [{"title": "con"}]}])[0]
        self.call("delete-object", type="task", tasklist="@default", id=p["id"])
        self.assertEqual(self.call("find-tasks", tasklist="@default")["count"], 0)


SAMPLE = """# Reminders

## 📅 Có hạn (3)

| Ngày | Nhắc nhở | Danh sách | Lặp lại |
|---|---|---|---|
| 15/11/2026, 10:00 (quá hạn) | Clean Devices | Me | Hằng tuần |
| 20/11/2026 | Gemini Pro | Reminder | — |

## 📋 Todo (4), không có hạn

- [ ] Tìm hiểu Deco *(mesh wifi)*
  - [ ] DNS
  - [ ] VPN
- [ ] **Sổ tay**

## 🛒 Reminder (3)

### Hermes Agent
- [ ] Thử cron
### Gợi ý
- [ ] Gmail kiểm tra lại
"""


class Reminders(unittest.TestCase):
    def test_parse(self):
        got = {l["title"]: l["tasks"] for l in reminders.parse(SAMPLE)}
        self.assertEqual(list(got), ["Me", "Reminder", "Todo"])
        self.assertEqual(got["Me"], [{"title": "Clean Devices", "dueDate": "2026-11-15", "notes":
                                      "Giờ: 10:00 · Lặp lại: Hằng tuần · Đã quá hạn lúc export (16/11/2026) · Nguồn: Apple Reminders"}])
        self.assertEqual(got["Reminder"][0], {"title": "Gemini Pro", "dueDate": "2026-11-20", "notes": "Nguồn: Apple Reminders"})
        deco = got["Todo"][0]
        self.assertEqual((deco["title"], deco["notes"]), ("Tìm hiểu Deco", "mesh wifi"))
        self.assertEqual([c["title"] for c in deco["children"]], ["DNS", "VPN"])
        self.assertEqual(got["Todo"][1], {"title": "Sổ tay"})
        self.assertEqual(got["Reminder"][1], {"title": "Hermes Agent", "children": [{"title": "Thử cron"}]})
        self.assertEqual(got["Reminder"][2], {"title": "Gmail kiểm tra lại", "notes": "Nhóm: Gợi ý"})
        self.assertEqual(sum(reminders.count(t) for t in got.values()), 9)


if __name__ == "__main__":
    unittest.main()
