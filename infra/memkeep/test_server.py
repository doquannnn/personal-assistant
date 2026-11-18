"""infra/memkeep/server.py: xác thực Bearer và các đường dẫn /_memories."""
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import fakes
from fakes import FakeQdrant, point
from keeper import Keeper, member_of
from scan import Scanner
from server import make_handler


class Api(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.q = FakeQdrant([point("11111111-aaaa", "Người dùng sống ở Dĩ An"), point("22222222-bbbb", "Thông số điện thoại")])
        self.k = Keeper(self.tmp.name, self.q, fakes.embed)
        self.s = Scanner(self.k, None)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.k, self.s, lambda: ["khoa"]))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.base = f"http://127.0.0.1:{srv.server_address[1]}"

    def call(self, method, path, body=None, key="khoa"):
        h = {"Content-Type": "application/json"}
        if key:
            h["Authorization"] = f"Bearer {key}"
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data, h, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                raw = r.read()
                return r.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            raw = e.read()
            return e.code, json.loads(raw) if raw else None

    def test_every_route_needs_the_key(self):
        for method, path in [("GET", "/_memories"), ("GET", "/_memories/trash"), ("GET", "/_memories/proposals"),
                             ("GET", "/_memories/status"), ("POST", "/_memories/scan"),
                             ("DELETE", "/_memories/items/11111111-aaaa?hash=x")]:
            self.assertEqual(self.call(method, path, key=None)[0], 401, path)
            self.assertEqual(self.call(method, path, key="sai")[0], 401, path)
        self.assertEqual(len(self.q.points), 2)

    def test_list_delete_restore(self):
        items = self.call("GET", "/_memories")[1]["items"]
        self.assertEqual(len(items), 2)
        m = next(i for i in items if i["id"] == "11111111-aaaa")
        self.assertEqual(self.call("DELETE", f"/_memories/items/{m['id']}?hash={m['hash']}")[0], 200)
        trash = self.call("GET", "/_memories/trash")[1]["items"]
        self.assertEqual(trash[0]["days_left"], 30)
        self.assertNotIn("vector", trash[0])
        self.assertEqual(self.call("POST", f"/_memories/trash/{trash[0]['id']}/restore", {})[0], 200)
        self.assertIn("11111111-aaaa", self.q.points)

    def test_delete_with_old_hash_conflicts(self):
        code, body = self.call("DELETE", "/_memories/items/11111111-aaaa?hash=cu")
        self.assertEqual((code, body["error"]), (409, "stale"))

    def test_approve_stale_is_409_and_keeps_data(self):
        pid = self.k.add_proposal("not_user_fact", [member_of(self.q.points["22222222-bbbb"])], "r", ["22222222-bbbb"])
        fp = self.call("GET", "/_memories/proposals")[1]["items"][0]["fingerprint"]
        self.q.points["22222222-bbbb"] = point("22222222-bbbb", "Đã đổi")
        self.assertEqual(self.call("POST", f"/_memories/proposals/{pid}/approve", {"fingerprint": fp})[0], 409)
        self.assertIn("22222222-bbbb", self.q.points)

    def test_unknown_and_bad_paths(self):
        self.assertEqual(self.call("GET", "/_memories/nope")[0], 404)
        self.assertEqual(self.call("GET", "/khac")[0], 404)
        self.assertEqual(self.call("DELETE", "/_memories/items/..%2Fx?hash=a")[0], 400)

    def test_scan_request_only_sets_a_flag(self):
        self.assertEqual(self.call("POST", "/_memories/scan", {})[0], 202)
        self.assertEqual(self.q.writes, [])


if __name__ == "__main__":
    unittest.main()
