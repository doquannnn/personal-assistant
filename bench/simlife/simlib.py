"""Shared by simctl.py, night.py and report.py: paths, Google access, chat client, ground truth. Stdlib only."""
import datetime as dt
import hashlib
import json
import os
import pathlib
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[1]
DATA = pathlib.Path(os.environ.get("SIM_DATA", pathlib.Path.home() / ".local/share/pa-simlife"))
GUARD_DIR = DATA / "guard"
NIGHTS = DATA / "nights"
BASE = "http://127.0.0.1:8652"
PROXY = "http://127.0.0.1:8080"
GOOGLE_DIR = pathlib.Path.home() / ".config/personal-assistant/google"
TZ = os.environ.get("PA_TZ", "Asia/Ho_Chi_Minh")

sys.path[:0] = [str(HERE), str(REPO / "mcp_servers/google")]
import google_api  # noqa: E402
from guard import TAG, Guard, sim_day  # noqa: E402,F401


def night_dir(day=None):
    d = NIGHTS / (day or sim_day())
    d.mkdir(parents=True, exist_ok=True)
    return d


def read_jsonl(path):
    try:
        lines = pathlib.Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def guard_rows(since=0.0, until=float("inf"), day=None):
    return [r for r in read_jsonl(GUARD_DIR / "guard.jsonl")
            if since <= r.get("ts", 0) <= until and (day is None or r.get("day") == day)]


# ---- Google ----
def _credentials():
    c = json.loads((GOOGLE_DIR / "credentials.json").read_text())
    c = c.get("installed") or c.get("web")
    return c["client_id"], c["client_secret"], json.loads((GOOGLE_DIR / "token.json").read_text())["refresh_token"]


def raw_google():
    """Unguarded client: only for the fingerprint of real data (ids + hashes, never content)."""
    return google_api.Google(*_credentials(), TZ)


def guarded_google(actor):
    return google_api.Google(*_credentials(), TZ, http=Guard(google_api.urllib_http, GUARD_DIR, actor=actor).http)


TASKS_API = "https://tasks.googleapis.com/tasks/v1"
EVENTS_API = f"{google_api.CAL}/calendars/primary/events"


def _pages(g, url, params):
    out, token = [], None
    while True:
        d = g.call("GET", url, {**params, **({"pageToken": token} if token else {})})
        out.extend(d.get("items") or [])
        token = d.get("nextPageToken")
        if not token:
            return out


def _window(g, back, ahead):
    now = dt.datetime.now(g.tz)
    return {"timeMin": (now - dt.timedelta(days=back)).isoformat(), "timeMax": (now + dt.timedelta(days=ahead)).isoformat(),
            "singleEvents": "true", "maxResults": 2500}


def _plain(title):
    return (title or "").replace(TAG, "").strip()


def sim_truth(g):
    """What is really in Google right now, [SIM] items only (g must be guarded)."""
    tasks = []
    for l in _pages(g, f"{TASKS_API}/users/@me/lists", {"maxResults": 100}):
        for t in _pages(g, f"{TASKS_API}/lists/{urllib.parse.quote(l['id'], safe='')}/tasks",
                        {"maxResults": 100, "showCompleted": "true", "showHidden": "true"}):
            tasks.append({"id": t["id"], "list_id": l["id"], "list": _plain(l["title"]), "title": t.get("title"),
                          "status": t.get("status"), "due": (t.get("due") or "")[:10] or None, "notes": t.get("notes"),
                          "completed": t.get("completed")})
    pick = lambda w: (w or {}).get("dateTime") or (w or {}).get("date")  # noqa: E731
    events = [{"id": e["id"], "title": _plain(e.get("summary")), "start": pick(e.get("start")), "end": pick(e.get("end")),
               "location": e.get("location"), "description": e.get("description")}
              for e in g.call("GET", EVENTS_API, _window(g, 14, 60)).get("items", [])]
    mails = []
    for m in g.call("GET", f"{google_api.GMAIL}/messages", {"q": "newer_than:7d", "maxResults": 50}).get("messages", []):
        d = g.call("GET", f"{google_api.GMAIL}/messages/{m['id']}", {"format": "metadata",
                                                                     "metadataHeaders": ["From", "To", "Subject", "Date"]})
        h = {x["name"].lower(): x["value"] for x in d.get("payload", {}).get("headers", [])}
        mails.append({"id": m["id"], "subject": _plain(h.get("subject")), "date": h.get("date"),
                      "unread": "UNREAD" in d.get("labelIds", []), "snippet": d.get("snippet", "")[:200]})
    return {"at": dt.datetime.now(g.tz).isoformat(timespec="seconds"), "tasks": tasks, "events": events, "mails": mails}


def real_fingerprint(g):
    """id -> hash of every non-[SIM] task and event, so a change to real data can be detected without storing any."""
    h = lambda *parts: hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:16]  # noqa: E731
    out = {}
    for l in _pages(g, f"{TASKS_API}/users/@me/lists", {"maxResults": 100}):
        if l.get("title", "").startswith(TAG):
            continue
        out[f"list:{l['id']}"] = h(l.get("title"))
        for t in _pages(g, f"{TASKS_API}/lists/{urllib.parse.quote(l['id'], safe='')}/tasks",
                        {"maxResults": 100, "showCompleted": "true", "showHidden": "true"}):
            out[f"task:{t['id']}"] = h(t.get("updated"), t.get("status"))
    for e in _pages(g, EVENTS_API, _window(g, 30, 180)):
        if TAG not in e.get("summary", ""):
            out[f"event:{e['id']}"] = h(e.get("updated"))
    return out


def diff_fingerprint(before, after):
    return sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))


def cleanup(g, days=7):
    """Keep the real calendar tidy: remove [SIM] events and finished [SIM] tasks older than `days`."""
    now = dt.datetime.now(g.tz)
    cut, removed = now - dt.timedelta(days=days), 0
    params = {**_window(g, 45, 0), "timeMax": cut.isoformat()}
    for e in g.call("GET", EVENTS_API, params).get("items", []):
        g.call("DELETE", f"{EVENTS_API}/{e['id']}")
        removed += 1
    for t in sim_truth(g)["tasks"]:
        done = t.get("completed")
        if done and dt.datetime.fromisoformat(done.replace("Z", "+00:00")) < cut:
            g.call("DELETE", f"{TASKS_API}/lists/{urllib.parse.quote(t['list_id'], safe='')}/tasks/{t['id']}")
            removed += 1
    return removed


# ---- chat with the sim Hermes ----
def api_key():
    return (DATA / "api_key").read_text().strip()


def req(method, path, body=None, sse=False, timeout=900):
    h = {"Authorization": f"Bearer {api_key()}", "Content-Type": "application/json",
         "Accept": "text/event-stream" if sse else "application/json"}
    data = json.dumps(body).encode() if body is not None else None
    return urllib.request.urlopen(urllib.request.Request(BASE + path, data, h, method=method), timeout=timeout)


def new_session(label):
    sid = f"sim-{sim_day()}-{label}-{os.urandom(3).hex()}"
    req("POST", "/api/sessions", {"id": sid, "title": sid, "source": "api_server"}, timeout=30).read()
    return sid


def chat_is_busy(window=20):
    """Did the real app (or anything else) use the model in the last `window` seconds?"""
    try:
        since = time.time() - window
        with urllib.request.urlopen(f"{PROXY}/_stats?since={since}", timeout=5) as r:
            return any(t.get("kind") != "bg" for t in json.load(r).get("turns", []))
    except (OSError, ValueError):
        return True


def wait_for_quiet(max_wait=900, sleep=time.sleep):
    t0 = time.time()
    while chat_is_busy():
        if time.time() - t0 > max_wait:
            return False
        sleep(10)
    return True


def stored_tools(sid, since):
    """(name, result text) of each tool the agent ran in this turn, from the sim home's state.db."""
    try:
        db = sqlite3.connect(f"file:{DATA / 'home/state.db'}?mode=ro", uri=True, timeout=10)
        rows = db.execute("select tool_name, content from messages where session_id=? and role='tool' and timestamp>=? "
                          "order by id", (sid, since - 1)).fetchall()
        db.close()
        return rows
    except sqlite3.Error:
        return []


UNTRUSTED = re.compile(r"^<untrusted_tool_result[^>]*>\n.*?\n\n|\n</untrusted_tool_result>$", re.S)  # Hermes' wrapper


def short_tool(name):
    return re.sub(r"^mcp_+(gtasks|google)_+", "", name or "").replace("-", "_")


def chat(sid, message, timeout=900):
    """One turn. Returns reply text, tool calls, failure (if any) and timings."""
    body = {"message": message, "model_options": {"reasoning": {"enabled": False}}}
    t0, ttfb, event = time.time(), None, ""
    text, calls, error = [], [], ""
    resp = None
    for attempt in range(8):
        try:
            resp = req("POST", f"/api/sessions/{sid}/chat/stream", body, sse=True, timeout=timeout)
            break
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or attempt == 7:
                return {"reply": "", "tools": [], "error": f"HTTP {e.code}", "dur": round(time.time() - t0, 1), "ttfb": None}
            time.sleep(3 * (attempt + 1))
        except OSError as e:
            return {"reply": "", "tools": [], "error": f"connect: {e}", "dur": round(time.time() - t0, 1), "ttfb": None}
    try:
        for raw in resp:
            line = raw.decode("utf-8", "replace").rstrip("\n")
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                try:
                    d = json.loads(line[5:])
                except ValueError:
                    continue
                if event == "assistant.delta" and d.get("delta"):
                    ttfb = ttfb or round(time.time() - t0, 1)
                    text.append(d["delta"])
                elif event == "assistant.completed" and not text and d.get("content"):
                    text.append(d["content"])
                elif event == "tool.started":
                    calls.append({"name": short_tool(d.get("tool_name")), "args": d.get("args") or {}, "ok": None})
                elif event in ("tool.completed", "tool.failed"):
                    name = short_tool(d.get("tool_name"))
                    hit = next((c for c in calls if c["name"] == name and c["ok"] is None), None)
                    if hit:
                        hit["ok"] = event == "tool.completed"
                elif event in ("error", "run.failed", "run.cancelled"):
                    error = error or str(d.get("message") or d.get("error") or event)[:300]
                elif event == "done":
                    break
    except OSError as e:
        error = error or f"stream broke: {e}"
    stored = stored_tools(sid, t0)
    for c, (_, content) in zip(calls, stored):
        c["result"] = UNTRUSTED.sub("", content or "").strip()[:800]
    return {"reply": "".join(text).strip(), "tools": calls, "error": error, "dur": round(time.time() - t0, 1), "ttfb": ttfb}


# ---- Telegram (same target as infra/pa-watch.py) ----
def _env_file(path):
    out = {}
    try:
        for line in pathlib.Path(path).read_text().splitlines():
            k, sep, v = line.strip().partition("=")
            if sep and not k.startswith("#"):
                out[k] = v.strip().strip("'\"")
    except OSError:
        pass
    return out


def telegram_target():
    hermes = pathlib.Path.home() / ".hermes"
    env = _env_file(hermes / ".env")
    token, chat_id = env.get("TELEGRAM_BOT_TOKEN"), env.get("TELEGRAM_HOME_CHANNEL")
    if not chat_id:
        try:
            d = json.loads((hermes / "channel_directory.json").read_text())
            dms = [c for c in d["platforms"]["telegram"] if c.get("type") == "dm"]
            chat_id = dms[0]["id"] if dms else None
        except (OSError, ValueError, KeyError, TypeError):
            chat_id = None
    return (token, str(chat_id)) if token and chat_id else (None, None)


def split_message(text, limit=3900):
    parts, cur = [], ""
    for line in text.split("\n"):
        while len(line) > limit:
            parts += [cur] if cur else []
            cur, parts, line = "", parts + [line[:limit]], line[limit:]
        if len(cur) + len(line) + 1 > limit:
            parts.append(cur)
            cur = ""
        cur = f"{cur}\n{line}" if cur else line
    return parts + ([cur] if cur else [])


def telegram_send(text):
    token, chat_id = telegram_target()
    if not token:
        raise RuntimeError("no Telegram target")
    for part in split_message(text):
        body = json.dumps({"chat_id": chat_id, "text": part, "disable_web_page_preview": True}).encode()
        for attempt in range(3):
            try:
                r = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", body,
                                           {"Content-Type": "application/json"})
                urllib.request.urlopen(r, timeout=20).read()
                break
            except (urllib.error.URLError, OSError):
                if attempt == 2:
                    raise RuntimeError("Telegram send failed") from None
                time.sleep(2 ** attempt)
