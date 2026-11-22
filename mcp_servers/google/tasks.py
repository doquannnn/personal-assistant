"""Google Tasks tools for the MCP server "gtasks" (lists + reminders), on top of google_api.Google.

Ported from the former Node server (mcp_servers/google-tasks, removed 2026-11-16). The tool names,
descriptions and input schemas the model sees are kept in tasks_tools.json (dumped from that
server's tools/list; only the unused "$schema" keys dropped since): SOUL.md and
bench/app_google_tasks_suite.py are tuned to them.
A "task list" is addressed by ID or exact title (case-insensitive); "@default" = the default list.
Google Tasks keeps only the DATE of `due`; time and recurrence go into notes.

`call(g, name, args)` runs one tool and returns plain data (the server turns it into JSON text);
ToolError / google_api.ApiError / AuthError carry the message the model gets.
"""
import datetime as dt
import json
import pathlib
import re
import unicodedata
import urllib.parse

from google_api import ApiError

API = "https://tasks.googleapis.com/tasks/v1"
SCOPE = "https://www.googleapis.com/auth/tasks"
TOOLS = json.loads(pathlib.Path(__file__).with_name("tasks_tools.json").read_text())
_SCHEMA = {t["name"]: t["inputSchema"] for t in TOOLS}
_DATE = re.compile(r"^(\d{4}-\d{2}-\d{2})")


class ToolError(Exception):
    pass


def _q(s):
    return urllib.parse.quote(str(s), safe="")


def to_due(date):
    """'2026-11-24' or full RFC 3339 -> RFC 3339 at UTC midnight (Google ignores the time part)."""
    m = _DATE.match(date or "")
    if not m:
        raise ToolError(f'Invalid date "{date}", expected YYYY-MM-DD')
    return f"{m.group(1)}T00:00:00.000Z"


def add_days(ymd, n):
    return (dt.date.fromisoformat(ymd) + dt.timedelta(days=n)).isoformat()


def slim(t, list_id=None):
    row = {"id": t.get("id"), "tasklistId": list_id, "title": t.get("title"), "status": t.get("status"),
           "due": (t.get("due") or "")[:10] or None, "notes": t.get("notes"), "parentId": t.get("parent"),
           "completed": t.get("completed")}
    return {k: v for k, v in row.items() if v is not None}


class Tasks:
    """Google Tasks API v1 calls through a google_api.Google client."""

    def __init__(self, g):
        self.g = g

    def _call(self, method, path, params=None, payload=None):
        params = {k: ("true" if v is True else "false" if v is False else v)
                  for k, v in (params or {}).items() if v is not None}
        return self.g.call(method, API + path, params or None, payload)

    def _pages(self, path, params):
        out, token = [], None
        while True:
            r = self._call("GET", path, {"maxResults": 100, "pageToken": token, **params})
            out.extend(r.get("items") or [])
            token = r.get("nextPageToken")
            if not token:
                return out

    def lists(self):
        return self._pages("/users/@me/lists", {})

    def insert_list(self, title):
        return self._call("POST", "/users/@me/lists", payload={"title": title})

    def patch_list(self, list_id, title):
        return self._call("PATCH", f"/users/@me/lists/{_q(list_id)}", payload={"title": title})

    def delete_list(self, list_id):
        self._call("DELETE", f"/users/@me/lists/{_q(list_id)}")

    def tasks(self, list_id, **query):
        # Order is not guaranteed by the API; `position` sorts correctly within each sibling group.
        return sorted(self._pages(f"/lists/{_q(list_id)}/tasks", query), key=lambda t: t.get("position") or "")

    def insert_task(self, list_id, task, parent=None, previous=None):
        task = {k: v for k, v in task.items() if v is not None}
        return self._call("POST", f"/lists/{_q(list_id)}/tasks", {"parent": parent, "previous": previous}, task)

    def patch_task(self, list_id, task_id, patch):
        return self._call("PATCH", f"/lists/{_q(list_id)}/tasks/{_q(task_id)}", payload=patch)

    def delete_task(self, list_id, task_id):
        self._call("DELETE", f"/lists/{_q(list_id)}/tasks/{_q(task_id)}")

    def move_task(self, list_id, task_id, parent=None, previous=None, destination=None):
        return self._call("POST", f"/lists/{_q(list_id)}/tasks/{_q(task_id)}/move",
                          {"parent": parent, "previous": previous, "destinationTasklist": destination})


def resolve_list(api, ref, lists=None):
    if ref == "@default":
        return {"id": "@default", "title": "@default"}
    if lists is None:
        lists = api.lists()
    hit = (next((l for l in lists if l["id"] == ref), None)
           or next((l for l in lists if l["title"].lower() == ref.lower()), None))
    if not hit:
        # A slipped name ("Nh Nhà cửa", "nha cua"): take the one list whose folded title is the
        # folded ref, or the only one contained in it (SIM-026). Two candidates -> still an error.
        f = fold(ref)
        near = [l for l in lists if fold(l["title"]) == f] or [l for l in lists if fold(l["title"]) in f]
        hit = near[0] if len(near) == 1 else None
    if not hit:
        raise ToolError(f'Task list "{ref}" not found. Existing: {", ".join(l["title"] for l in lists)}')
    return hit


def _today(g):
    return dt.datetime.now(g.tz).date().isoformat()


# ---- the 12 tools: (api, args) -> data ----

def find_tasklists(api, a):
    s = (a.get("search") or "").lower()
    return [{k: l[k] for k in ("id", "title", "updated") if k in l}
            for l in api.lists() if not s or s in l["title"].lower()]


def add_tasklists(api, a):
    existing, out = api.lists(), []
    for title in a["titles"]:
        dup = next((l for l in existing if l["title"] == title), None)
        if dup and not a.get("allowDuplicates"):
            out.append({"id": dup["id"], "title": title, "status": "exists"})
        else:
            l = api.insert_list(title)
            existing.append(l)
            out.append({"id": l["id"], "title": l["title"], "status": "created"})
    return out


def update_tasklists(api, a):
    lists, out = api.lists(), []
    for item in a["lists"]:
        u = api.patch_list(resolve_list(api, item["tasklist"], lists)["id"], item["title"])
        out.append({"id": u["id"], "title": u["title"]})
    return out


def _scope(api, a):
    lists = api.lists()
    return [resolve_list(api, a["tasklist"], lists)] if a.get("tasklist") else lists


def fold(text):
    """Search the way a person reads: "dat ve" finds "Đặt vé" and the other way round."""
    text = unicodedata.normalize("NFD", str(text or "").casefold().replace("đ", "d"))
    return "".join(c for c in text if not unicodedata.combining(c))


def _find_in(api, lists, a):
    s, parent, done = fold(a.get("search")), a.get("parentId"), bool(a.get("includeCompleted"))
    out = []
    for l in lists:
        for t in api.tasks(l["id"], showCompleted=done, showHidden=done):
            if s and s not in fold(f"{t.get('title', '')} {t.get('notes') or ''}"):
                continue
            if parent and t.get("parent") != parent:
                continue
            out.append({**slim(t, l["id"]), "tasklist": l["title"]})
    return out


def find_tasks(api, a):
    out, extra = _find_in(api, _scope(api, a), a), {}
    if not out and a.get("search") and a.get("tasklist"):
        # The model often guesses "@default"; a task that exists in another list must still be found.
        out = _find_in(api, api.lists(), a)
        extra = {"searchedAllLists": True}
    if not out and a.get("search") and not a.get("includeCompleted"):
        # "Mở lại việc mua sữa": the task is completed, so the default search cannot see it.
        out = [t for t in _find_in(api, api.lists(), {**a, "includeCompleted": True}) if t.get("status") == "completed"]
        if out:
            extra = {"searchedAllLists": True, "onlyCompletedMatches": True}
    return {"count": len(out), **extra, "tasks": out[:a["limit"]] if a.get("limit") else out}


def find_tasks_by_date(api, a):
    today = _today(api.g)
    # Inclusive range [start, end] of YYYY-MM-DD strings.
    start = None if a.get("overdue") else (a.get("startDate") or today)
    end = add_days(today, -1) if a.get("overdue") else (a.get("endDate") or start)
    # The real API's dueMin/dueMax bounds are not reliably inclusive (dueMax=...T23:59:59 drops that
    # day): ask one day wider on each side and filter exactly on the date part here.
    due_min = to_due(add_days(start, -1)) if start else None
    out = []
    for l in _scope(api, a):
        for t in api.tasks(l["id"], showCompleted=False, dueMin=due_min, dueMax=to_due(add_days(end, 1))):
            d = (t.get("due") or "")[:10]
            if d and (not start or d >= start) and d <= end:
                out.append({**slim(t, l["id"]), "tasklist": l["title"]})
    out.sort(key=lambda t: t.get("due") or "")
    return {"count": len(out), "tasks": out}


def _new(t):
    return {"title": t["title"], "notes": t.get("notes"), "due": to_due(t["dueDate"]) if t.get("dueDate") else None}


def add_tasks(api, a):
    lists, out = api.lists(), []
    # Google puts a new task first among its siblings, so a batch would come out reversed. Unless
    # previousId is given, each task goes after the one this call created before it (same list + parent).
    last = {}
    for t in a["tasks"]:
        l = resolve_list(api, t["tasklist"], lists)
        key = (l["id"], t.get("parentId"))
        created = api.insert_task(l["id"], _new(t), t.get("parentId"), t.get("previousId") or last.get(key))
        last[key] = created["id"]
        row = slim(created, l["id"])
        if t.get("subtasks"):
            kids, previous = [], None
            for c in t["subtasks"]:
                k = api.insert_task(l["id"], _new(c), created["id"], previous)
                previous = k["id"]
                kids.append(slim(k, l["id"]))
            row["subtasks"] = kids
        out.append(row)
    return out


def update_tasks(api, a):
    lists, out = api.lists(), []
    for t in a["tasks"]:
        l = resolve_list(api, t["tasklist"], lists)
        patch = {}
        if "title" in t:
            patch["title"] = t["title"]
        if "notes" in t:
            patch["notes"] = t["notes"]            # None clears
        if "dueDate" in t:
            patch["due"] = None if t["dueDate"] is None else to_due(t["dueDate"])
        if not patch:
            # Nothing to change (an unknown key was sent): the old task coming back looked like success.
            raise ToolError("Nothing to update: pass title, notes or dueDate (YYYY-MM-DD).")
        out.append(slim(api.patch_task(l["id"], t["id"], patch), l["id"]))
    return out


def _set_status(status):
    def run(api, a):
        lists, out = api.lists(), []
        for t in a["tasks"]:
            l = resolve_list(api, t["tasklist"], lists)
            patch = {"status": status}
            if status == "needsAction":
                patch["completed"] = None
            out.append(slim(api.patch_task(l["id"], t["id"], patch), l["id"]))
        return out
    return run


def move_task(api, a):
    lists = api.lists()
    l = resolve_list(api, a["tasklist"], lists)
    dest = resolve_list(api, a["destinationTasklist"], lists) if a.get("destinationTasklist") else None
    t = api.move_task(l["id"], a["id"], a.get("parentId"), a.get("previousId"), dest and dest["id"])
    return slim(t, dest["id"] if dest else l["id"])


_TYPE_WORDS = {"tasklist", "task list", "list", "task"}


def delete_object(api, a):
    ref = a["tasklist"]
    if a["type"] == "tasklist" and ref.lower() in _TYPE_WORDS:
        # The model sometimes copies the value of `type` into `tasklist` and puts the real list in `id`.
        ref = a.get("id") or ref
    l = resolve_list(api, ref)
    if a["type"] == "tasklist":
        try:
            api.delete_list(l["id"])
        except ApiError as e:
            if "400" in str(e):
                raise ToolError(f'Cannot delete "{l["title"]}": it is the default list (Google does not allow it). '
                                "Skip it; do not retry.") from e
            raise
        return {"deleted": "tasklist", "id": l["id"], "title": l["title"]}
    if not a.get("id"):
        raise ToolError('id is required when type="task"')
    api.delete_task(l["id"], a["id"])
    return {"deleted": "task", "tasklistId": l["id"], "id": a["id"]}


def get_overview(api, a):
    """Due-today and overdue tasks by name (SIM-025: with counts only, the model read "dueToday": 5
    and still answered "nothing due today"), then per-list counts."""
    today, lists, due_today, overdue = _today(api.g), [], [], []
    for l in api.lists():
        tasks = api.tasks(l["id"], showCompleted=False)
        n_over = n_today = 0
        for t in tasks:
            d = (t.get("due") or "")[:10]
            if not d or d > today:
                continue
            row = {"id": t.get("id"), "title": t.get("title"), "due": d, "tasklist": l["title"]}
            (due_today if d == today else overdue).append(row)
            n_today, n_over = n_today + (d == today), n_over + (d < today)
        lists.append({"id": l["id"], "title": l["title"], "open": len(tasks), "overdue": n_over, "dueToday": n_today})
    overdue.sort(key=lambda t: t["due"])
    return {"today": today, "dueTodayTasks": due_today, "overdueTasks": overdue, "lists": lists}


HANDLERS = {
    "find-tasklists": find_tasklists, "add-tasklists": add_tasklists, "update-tasklists": update_tasklists,
    "find-tasks": find_tasks, "find-tasks-by-date": find_tasks_by_date, "add-tasks": add_tasks,
    "update-tasks": update_tasks, "complete-tasks": _set_status("completed"),
    "uncomplete-tasks": _set_status("needsAction"), "move-task": move_task, "delete-object": delete_object,
    "get-overview": get_overview,
}
assert set(HANDLERS) == set(_SCHEMA), "tasks_tools.json and HANDLERS list different tools"


def check_args(name, args):
    """Reject arguments that do not fit the tool's schema, with the path of the first problem
    (the Node server did this with zod). Needs the jsonschema package (comes with `mcp`)."""
    try:
        import jsonschema
    except ImportError:  # host unit tests: handlers are exercised with valid arguments
        return
    schema = {k: v for k, v in _SCHEMA[name].items() if k != "$schema"}
    err = next(iter(sorted(jsonschema.Draft7Validator(schema).iter_errors(args), key=lambda e: list(e.path))), None)
    if err:
        where = ".".join(str(p) for p in err.path) or "arguments"
        raise ToolError(f"Invalid arguments for {name}: {where}: {err.message}")


_RELATIVE_DAYS = {"today": 0, "hôm nay": 0, "tomorrow": 1, "ngày mai": 1, "mai": 1, "yesterday": -1, "hôm qua": -1}


def _absolute_dates(g, args):
    """The model sometimes writes startDate="today": turn such words into the date the schema asks for."""
    out = dict(args)
    for key in ("startDate", "endDate"):
        days = _RELATIVE_DAYS.get(str(out.get(key)).strip().casefold())
        if days is not None:
            out[key] = add_days(_today(g), days)
    return out


_DUE_ALIASES = ("due", "due_date", "date")


def _due_key(args):
    """The model sometimes writes `due` instead of `dueDate` (SIM-018): the schema allows extra keys, so
    the new date was silently dropped. Rename it, and keep only the date part of a full timestamp."""
    out = dict(args)
    items = []
    for t in out.get("tasks") or []:
        t = dict(t) if isinstance(t, dict) else t
        if isinstance(t, dict):
            for k in _DUE_ALIASES:
                if k in t and "dueDate" not in t:
                    t["dueDate"] = t.pop(k)
            if isinstance(t.get("dueDate"), str):
                m = _DATE.match(t["dueDate"].strip())
                t["dueDate"] = m.group(1) if m else t["dueDate"]
        items.append(t)
    if "tasks" in out:
        out["tasks"] = items
    return out


def call(g, name, args):
    if name not in HANDLERS:
        raise ToolError(f"Unknown tool: {name}")
    args = args or {}
    if name == "find-tasks-by-date":
        args = _absolute_dates(g, args)
    if name in ("add-tasks", "update-tasks"):
        args = _due_key(args)
    check_args(name, args)
    return HANDLERS[name](Tasks(g), args)
