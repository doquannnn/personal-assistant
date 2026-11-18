"""infra/memkeep/keeper.py: xoá mềm, khôi phục, hoàn tác gộp, đề xuất đã cũ, tắt máy giữa chừng.

    cd infra/memkeep && python3 -m unittest -q
"""
import json
import tempfile
import unittest

import fakes
from fakes import Crash, FakeQdrant, point
from keeper import DAY, Gone, Keeper, SnapshotFailed, Stale, member_of


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.now = 1_800_000_000.0
        self.q = FakeQdrant([point("a", "Người dùng sống ở Thủ Đức"), point("b", "Người dùng nuôi một con chó"),
                             point("c", "Người dùng sống ở Thủ Đức, TP.HCM")])
        self.k = self.open()

    def open(self):
        return Keeper(self.tmp.name, self.q, fakes.embed, clock=lambda: self.now)

    def hash(self, pid):
        return member_of(self.q.points[pid])["hash"]

    def propose(self, kind, ids, **kw):
        members = [member_of(self.q.points[i]) for i in ids]
        pid = self.k.add_proposal(kind, members, "lý do", ids, **kw)
        return pid, next(p for p in self.k.list_proposals() if p["id"] == pid)["fingerprint"]


class SoftDelete(Base):
    def test_delete_then_restore_is_identical(self):
        before = json.dumps(self.q.points["a"], sort_keys=True)
        self.k.delete_memory("a", self.hash("a"))
        self.assertNotIn("a", self.q.points)
        item = self.k.list_trash()[0]
        self.assertEqual((item["memory_id"], item["days_left"]), ("a", 30))
        self.k.restore(item["id"])
        self.assertEqual(json.dumps(self.q.points["a"], sort_keys=True), before)
        self.assertEqual(self.k.list_trash(), [])

    def test_restored_memory_found_by_same_vector_search(self):
        query = fakes.embed("Người dùng sống ở Thủ Đức")
        rank = lambda: [(h["id"], round(h["score"], 9)) for h in self.q.search(query, 3, 0)]
        before = rank()
        self.k.delete_memory("a", self.hash("a"))
        self.k.restore(self.k.list_trash()[0]["id"])
        self.assertEqual(rank(), before)

    def test_delete_refuses_changed_memory(self):
        with self.assertRaises(Stale):
            self.k.delete_memory("a", "hash-cũ")
        self.assertIn("a", self.q.points)

    def test_delete_missing(self):
        with self.assertRaises(Gone):
            self.k.delete_memory("zzz", "x")

    def test_days_left_counts_down_and_purge_after_30_days(self):
        self.k.delete_memory("a", self.hash("a"))
        self.now += 29.5 * DAY
        self.assertEqual(self.k.list_trash()[0]["days_left"], 1)
        self.assertEqual(self.k.purge(), 0)
        self.now += DAY
        self.assertEqual(self.k.purge(), 1)
        self.assertEqual(self.k.list_trash(), [])
        rows = self.k.db.execute("SELECT plan FROM ops").fetchall()
        self.assertTrue(all("Thủ Đức" not in r["plan"] for r in rows), "kế hoạch không được giữ nội dung")

    def test_restore_keeps_newer_version_in_trash(self):
        self.k.delete_memory("a", self.hash("a"))
        self.q.points["a"] = point("a", "Bản mới do mem0 học lại")
        self.k.restore(self.k.list_trash()[0]["id"])
        self.assertEqual(self.q.points["a"]["payload"]["data"], "Người dùng sống ở Thủ Đức")
        self.assertEqual([t["text"] for t in self.k.list_trash()], ["Bản mới do mem0 học lại"])

    def test_search_ignores_diacritics(self):
        self.assertEqual({m["id"] for m in self.k.list_memories("thu duc")} & {"a", "c"}, {"a", "c"})


class Snapshot(Base):
    def test_first_change_needs_verified_snapshot(self):
        self.q.fail_snapshot = True
        with self.assertRaises(SnapshotFailed):
            self.k.delete_memory("a", self.hash("a"))
        self.assertIn("a", self.q.points)

    def test_corrupt_restore_blocks_change(self):
        self.q.corrupt_snapshot = True
        with self.assertRaises(SnapshotFailed):
            self.k.delete_memory("a", self.hash("a"))
        self.assertIn("a", self.q.points)
        self.assertEqual(self.q.collections, {}, "collection thử phải được dọn")

    def test_snapshot_only_once(self):
        self.k.delete_memory("a", self.hash("a"))
        self.k.delete_memory("b", self.hash("b"))
        self.assertEqual(len(self.q.snapshots), 1)


class Proposals(Base):
    def test_merge_and_undo_returns_exact_originals(self):
        originals = {i: json.dumps(self.q.points[i], sort_keys=True) for i in ("a", "c")}
        pid, fp = self.propose("duplicate", ["a", "c"], keep_id="c", merged_text="Người dùng sống ở Thủ Đức, TP.HCM")
        self.k.approve(pid, fp)
        self.assertEqual(set(self.q.points) & {"a", "c"}, set())
        self.assertEqual(len(self.q.points), 2)
        trash = self.k.list_trash()
        self.assertTrue(all(t["merged"] for t in trash))
        self.k.restore(trash[0]["id"])
        self.assertEqual({i: json.dumps(self.q.points[i], sort_keys=True) for i in ("a", "c")}, originals)
        self.assertEqual(set(self.q.points), {"a", "b", "c"}, "bản gộp phải rời khỏi kho")

    def test_undo_merge_keeps_edited_merged_version_in_trash(self):
        pid, fp = self.propose("duplicate", ["a", "c"], keep_id="c", merged_text="Sống ở Thủ Đức")
        self.k.approve(pid, fp)
        merged = next(i for i in self.q.points if i not in ("a", "b", "c"))
        self.q.points[merged]["payload"]["data"] = "Bản gộp đã sửa"
        self.k.restore(self.k.list_trash()[0]["id"])
        self.assertIn("Bản gộp đã sửa", [t["text"] for t in self.k.list_trash()])

    def test_stale_proposal_is_cancelled(self):
        pid, fp = self.propose("not_user_fact", ["b"])
        self.q.points["b"] = point("b", "Người dùng nuôi hai con chó")
        with self.assertRaises(Stale):
            self.k.approve(pid, fp)
        self.assertIn("b", self.q.points)
        self.assertEqual(self.k.list_proposals(), [])

    def test_same_text_but_touched_is_stale(self):
        pid, fp = self.propose("not_user_fact", ["b"])
        self.q.points["b"]["payload"]["updated_at"] = "2026-11-20T00:00:00+00:00"
        with self.assertRaises(Stale):
            self.k.approve(pid, fp)

    def test_approve_needs_what_user_saw(self):
        pid, _ = self.propose("not_user_fact", ["b"])
        with self.assertRaises(Stale):
            self.k.approve(pid, "dấu-vân-khác")
        self.assertIn("b", self.q.points)

    def test_conflict_keeps_user_choice(self):
        pid, fp = self.propose("conflict", ["a", "b"])
        self.k.approve(pid, fp, keep_id="b")
        self.assertIn("b", self.q.points)
        self.assertNotIn("a", self.q.points)

    def test_dismissed_not_proposed_again_until_content_changes(self):
        pid, fp = self.propose("not_user_fact", ["b"])
        self.k.dismiss(pid, fp)
        members = [member_of(self.q.points["b"])]
        self.assertIsNone(self.k.add_proposal("not_user_fact", members, "r", ["b"]))
        self.q.points["b"] = point("b", "Nội dung đã đổi")
        self.assertIsNotNone(self.k.add_proposal("not_user_fact", [member_of(self.q.points["b"])], "r", ["b"]))

    def test_undone_proposal_not_proposed_again(self):
        members = [member_of(self.q.points["b"])]
        pid, fp = self.propose("not_user_fact", ["b"])
        self.k.approve(pid, fp)
        self.k.restore(self.k.list_trash()[0]["id"])
        self.assertIsNone(self.k.add_proposal("not_user_fact", members, "r", ["b"]))


class CrashRecovery(Base):
    def test_crash_before_delete_finishes_on_restart(self):
        self.k.ensure_snapshot()
        self.q.crash_on = "delete"
        with self.assertRaises(Crash):
            self.k.delete_memory("a", self.hash("a"))
        self.assertIn("a", self.q.points)
        k2 = self.open()
        k2.recover()
        self.assertNotIn("a", self.q.points)
        self.assertEqual([t["memory_id"] for t in k2.list_trash()], ["a"])

    def test_crash_during_merge_loses_nothing(self):
        self.k.ensure_snapshot()
        pid, fp = self.propose("duplicate", ["a", "c"], keep_id="c", merged_text="Sống ở Thủ Đức")
        self.q.crash_on = "delete"
        with self.assertRaises(Crash):
            self.k.approve(pid, fp)
        self.assertTrue({"a", "c"} <= set(self.q.points), "gốc còn nguyên khi bản gộp đã ghi")
        k2 = self.open()
        k2.recover()
        self.assertFalse({"a", "c"} & set(self.q.points))
        self.assertEqual(len(k2.list_trash()), 2)

    def test_replay_skips_memory_changed_while_down(self):
        self.k.ensure_snapshot()
        self.q.crash_on = "delete"
        with self.assertRaises(Crash):
            self.k.delete_memory("a", self.hash("a"))
        self.q.points["a"] = point("a", "Đã đổi khi máy tắt")
        k2 = self.open()
        k2.recover()
        self.assertEqual(self.q.points["a"]["payload"]["data"], "Đã đổi khi máy tắt")
        self.assertEqual(k2.list_trash(), [])

    def test_crash_during_restore_finishes(self):
        self.k.delete_memory("a", self.hash("a"))
        tid = self.k.list_trash()[0]["id"]
        self.q.crash_on = "upsert"
        with self.assertRaises(Crash):
            self.k.restore(tid)
        k2 = self.open()
        k2.recover()
        self.assertIn("a", self.q.points)
        self.assertEqual(k2.list_trash(), [])


class AssistantSpool(Base):
    def spool(self, pid, action="delete", name="1"):
        p = self.q.points[pid]
        (self.k.dir / "spool" / f"{name}.json").write_text(json.dumps(
            {"memory_id": pid, "action": action, "payload": p["payload"], "vector": p["vector"]}), encoding="utf-8")

    def test_assistant_delete_is_restorable(self):
        self.spool("a")
        del self.q.points["a"]
        self.assertEqual(self.k.ingest_spool(), 1)
        self.assertEqual(self.k.ingest_spool(), 0)
        self.k.restore(self.k.list_trash()[0]["id"])
        self.assertIn("a", self.q.points)

    def test_assistant_update_restores_old_text(self):
        self.spool("a", "update")
        self.q.points["a"] = point("a", "Trợ lý đã sửa")
        self.k.ingest_spool()
        self.k.restore(self.k.list_trash()[0]["id"])
        self.assertEqual(self.q.points["a"]["payload"]["data"], "Người dùng sống ở Thủ Đức")

    def test_failed_tool_leaves_no_trash_entry(self):
        self.spool("a")
        self.k.ingest_spool()
        self.now += 300
        self.k.reconcile_assistant()
        self.assertEqual(self.k.list_trash(), [])


if __name__ == "__main__":
    unittest.main()
