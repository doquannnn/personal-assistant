"""In-memory fake of the Google Tasks v1 REST API + OAuth token endpoint, as an `http` callable for
google_api.Google. Used by the unit tests and by PA_GTASKS_MOCK=1 (try the agent without a Google
account; data lives in the process: restart = empty).

Mimics what matters: date-only `due`, maxResults default 20 / max 100 with nextPageToken,
showCompleted / showHidden, dueMin / dueMax, parent / previous (a new task goes to the TOP of its
siblings without `previous`), move, deleting a parent removes its subtasks, undeletable default list.
"""
import datetime as dt
import json
import threading
import urllib.parse
import uuid


def _now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _date_only(d):
    return d[:10] + "T00:00:00.000Z" if d else None


def _err(code, message):
    return code, {"error": {"code": code, "message": message}}


class FakeTasks:
    def __init__(self):
        self.lists = [{"id": "DEFAULT", "title": "My Tasks", "updated": _now()}]
        self.tasks = {"DEFAULT": []}
        self.calls = 0
        self._lock = threading.Lock()

    def __call__(self, method, url, headers=None, body=None, timeout=30):
        with self._lock:
            self.calls += 1
            status, data = self._route(method, url, headers or {}, body)
        # A copy, like a real HTTP round trip: callers never hold the fake's own objects.
        return status, (None if data is None else json.loads(json.dumps(data)))

    def _route(self, method, url, headers, body):
        u = urllib.parse.urlsplit(url)
        if u.path.endswith("/token"):
            return 200, {"access_token": "mock-access", "expires_in": 3600, "token_type": "Bearer"}
        if headers.get("authorization") != "Bearer mock-access":
            return _err(401, "bad token")
        q = dict(urllib.parse.parse_qsl(u.query))
        p = [urllib.parse.unquote(x) for x in u.path.split("/tasks/v1", 1)[-1].split("/") if x]
        body = json.loads(body) if body else {}
        res = lambda lid: "DEFAULT" if lid == "@default" else lid  # noqa: E731

        if p[:1] == ["users"] and p[2:3] == ["lists"]:
            lid = res(p[3]) if len(p) > 3 else None
            if lid is None and method == "GET":
                return 200, {"kind": "tasks#taskLists", "items": self.lists}
            if lid is None and method == "POST":
                l = {"id": uuid.uuid4().hex[:22], "title": body["title"], "updated": _now()}
                self.lists.append(l)
                self.tasks[l["id"]] = []
                return 200, l
            l = next((x for x in self.lists if x["id"] == lid), None)
            if not l:
                return _err(404, "Not Found")
            if method == "GET":
                return 200, l
            if method == "PATCH":
                l.update(title=body.get("title", l["title"]), updated=_now())
                return 200, l
            if method == "DELETE":
                if l["id"] == "DEFAULT":
                    return _err(400, "Invalid Value")
                self.lists.remove(l)
                del self.tasks[l["id"]]
                return 204, None

        if p[:1] == ["lists"] and len(p) > 2:
            lid = res(p[1])
            arr = self.tasks.get(lid)
            if arr is None:
                return _err(404, "Not Found")
            if p[2] == "clear":
                for t in arr:
                    if t["status"] == "completed":
                        t["hidden"] = True
                return 204, None
            tid = p[3] if len(p) > 3 else None
            if tid is None and method == "GET":
                n = min(int(q.get("maxResults", 20)), 100)
                keep = [t for t in arr
                        if (q.get("showCompleted") != "false" or t["status"] != "completed")
                        and (q.get("showHidden") == "true" or not t.get("hidden"))
                        and (not q.get("dueMin") or (t.get("due") and t["due"] >= q["dueMin"]))
                        and (not q.get("dueMax") or (t.get("due") and t["due"] <= q["dueMax"]))]
                start = int(q.get("pageToken", 0))
                page = {"items": keep[start:start + n]}
                if start + n < len(keep):
                    page["nextPageToken"] = str(start + n)
                return 200, page
            if tid is None and method == "POST":
                parent = q.get("parent")
                if parent and not any(t["id"] == parent for t in arr):
                    return _err(400, "Invalid parent")
                t = {"id": uuid.uuid4().hex[:22], "title": body.get("title", ""), "status": body.get("status", "needsAction"),
                     "position": "", "updated": _now()}
                for k, v in (("notes", body.get("notes")), ("due", _date_only(body.get("due"))), ("parent", parent)):
                    if v:
                        t[k] = v
                anchor = q.get("previous") or parent
                arr.insert(self._index(arr, anchor) + 1 if anchor else 0, t)
                self._reposition(arr)
                return 200, t
            t = next((x for x in arr if x["id"] == tid), None)
            if not t:
                return _err(404, "Not Found")
            if p[4:5] == ["move"] and method == "POST":
                dest = self.tasks.get(res(q["destinationTasklist"]) if q.get("destinationTasklist") else lid)
                if dest is None:
                    return _err(404, "Not Found")
                arr.remove(t)
                t.pop("parent", None)
                if q.get("parent"):
                    t["parent"] = q["parent"]
                dest.insert(self._index(dest, q["previous"]) + 1 if q.get("previous") else len(dest), t)
                self._reposition(arr)
                self._reposition(dest)
                return 200, t
            if method == "GET":
                return 200, t
            if method == "PATCH":
                if "title" in body:
                    t["title"] = body["title"]
                for k, v in (("notes", body.get("notes")), ("due", _date_only(body.get("due")))):
                    if k in body:
                        t.pop(k, None)
                        if v:
                            t[k] = v
                if "status" in body:
                    t["status"] = body["status"]
                    t.pop("completed", None)
                    if body["status"] == "completed":
                        t["completed"] = _now()
                t["updated"] = _now()
                return 200, t
            if method == "DELETE":
                doomed = {t["id"]} | {x["id"] for x in arr if x.get("parent") == t["id"]}
                arr[:] = [x for x in arr if x["id"] not in doomed]
                return 204, None
        return _err(404, f"no route {method} {u.path}")

    @staticmethod
    def _index(arr, task_id):
        return next((i for i, x in enumerate(arr) if x["id"] == task_id), -1)

    @staticmethod
    def _reposition(arr):
        for i, t in enumerate(arr):
            t["position"] = f"{i:020d}"
