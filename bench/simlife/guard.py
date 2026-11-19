"""Deny-by-default gate between the simulation and the user's REAL Google account.

Wraps the `http` callable of mcp_servers/google/google_api.Google, so the real tool code runs unchanged:
  * reads only ever return items tagged [SIM]; the model never sees real mail, events or tasks;
  * writes are limited to [SIM] items (new ones are tagged automatically);
  * mail can only go to the owner's own mailbox (owner@ or owner+sim@), at most MAX_MAIL per simulated day;
  * anything not explicitly routed below is refused.

Every decision is appended to guard.jsonl: report.py and oracle.py read what really happened from there.
Stdlib only: runs in the pa-mcp image (guarded_mcp.py) and on the host (simctl.py).
"""
import base64
import datetime as dt
import email
import email.policy
import fcntl
import json
import os
import pathlib
import re
import threading
import time
import urllib.parse
from email.utils import getaddresses

TAG = "[SIM]"
DEFAULT_LIST = f"{TAG} Việc của tôi"
MAX_MAIL = 30
TOKEN_URL = "https://oauth2.googleapis.com/token"
GMAIL = "/gmail/v1/users/me"
EVENTS = re.compile(r"^/calendar/v3/calendars/primary/events(?:/([\w-]+))?$")
TASKLISTS = re.compile(r"^/tasks/v1/users/(?:@me|%40me)/lists(?:/([^/]+))?$")
TASKS = re.compile(r"^/tasks/v1/lists/([^/]+)/tasks(?:/([\w-]+))?(/move)?$")


def sim_day(ts=None):
    """The night 00:30-06:00 of the 19th counts as the 18th, so the 07:30 report covers the night just ended."""
    return (dt.datetime.fromtimestamp(time.time() if ts is None else ts) - dt.timedelta(hours=12)).date().isoformat()


def tagged(title):
    title = (title or "").strip()
    return title if TAG in title else f"{TAG} {title}".strip()


def bare(title):
    """What the assistant sees: the tag stays out of its context, or it would look for "[SIM] Nhà" instead of "Nhà"."""
    return " ".join((title or "").replace(TAG, "").split())


def _bare_event(e):
    return {**e, "summary": bare(e.get("summary"))} if isinstance(e, dict) and "summary" in e else e


def _bare_list(l):
    return {**l, "title": bare(l.get("title"))} if isinstance(l, dict) and "title" in l else l


def _bare_mail(m):
    payload = (m or {}).get("payload")
    if not payload:
        return m
    heads = [{**h, "value": bare(h["value"])} if h.get("name", "").lower() == "subject" else h for h in payload.get("headers", [])]
    return {**m, "payload": {**payload, "headers": heads}}


class Guard:
    def __init__(self, upstream, data_dir, actor="assistant", max_mail=MAX_MAIL, clock=time.time):
        self.up, self.actor, self.max_mail, self.clock = upstream, actor, max_mail, clock
        self.dir = pathlib.Path(data_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._owner = None
        self._lists = {}  # id -> title of every list seen

    # ---- plumbing ----
    def _log(self, decision, kind, **kw):
        ts = self.clock()
        row = {"ts": round(ts, 3), "day": sim_day(ts), "actor": self.actor, "decision": decision, "kind": kind, **kw}
        fd = os.open(self.dir / "guard.jsonl", os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, (json.dumps(row, ensure_ascii=False) + "\n").encode())
        finally:
            os.close(fd)

    def _deny(self, kind, reason, status=403, **kw):
        self._log("deny", kind, reason=reason, **kw)
        return status, {"error": {"message": f"SIMGUARD: {reason}"}}

    def _get(self, url, headers, timeout=30):
        return self.up("GET", url, headers, None, timeout)

    def http(self, method, url, headers=None, body=None, timeout=30):
        try:
            if url == TOKEN_URL and method == "POST":
                return self.up(method, url, headers, body, timeout)
            u = urllib.parse.urlsplit(url)
            query = {k: v[0] if len(v) == 1 else v for k, v in urllib.parse.parse_qs(u.query, keep_blank_values=True).items()}
            payload = json.loads(body) if body else None
            route = {"gmail.googleapis.com": self._gmail, "www.googleapis.com": self._calendar,
                     "tasks.googleapis.com": self._tasks}.get(u.scheme == "https" and u.netloc)
            if route is None:
                return self._deny("unknown", f"host not allowed: {u.netloc}")
            return route(method, u, query, payload, headers or {}, timeout)
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            return self._deny("unknown", f"malformed request: {type(e).__name__}")

    @staticmethod
    def _url(u, query):
        return urllib.parse.urlunsplit((u.scheme, u.netloc, u.path, urllib.parse.urlencode(query, doseq=True), ""))

    # ---- gmail ----
    def owner(self, headers, timeout=30):
        with self._lock:
            if not self._owner:
                status, d = self._get(f"https://gmail.googleapis.com{GMAIL}/profile", headers, timeout)
                if status != 200 or not (d or {}).get("emailAddress"):
                    raise ValueError("no profile")
                self._owner = d["emailAddress"].lower()
            return self._owner

    def _allowed_to(self, headers, timeout):
        me = self.owner(headers, timeout)
        local, _, domain = me.partition("@")
        return {me, f"{local}+sim@{domain}"}

    def _is_sim_mail(self, msg, headers, timeout):
        h = {x["name"].lower(): x["value"] for x in (msg.get("payload") or {}).get("headers", [])}
        sender = [a.lower() for _, a in getaddresses([h.get("from", "")])]
        return TAG in h.get("subject", "") and self.owner(headers, timeout) in sender, h

    def _gmail(self, method, u, query, payload, headers, timeout):
        path = u.path
        if method == "GET" and path == f"{GMAIL}/profile":
            return self.up(method, self._url(u, query), headers, None, timeout)
        if method == "GET" and path == f"{GMAIL}/messages":
            return self._mail_search(u, query, headers, timeout)
        m = re.fullmatch(rf"{GMAIL}/messages/([\w-]+)", path)
        if method == "GET" and m:
            if query.get("format") == "metadata":  # the check below needs these two, whatever the caller asked for
                asked = query.get("metadataHeaders", [])
                asked = [asked] if isinstance(asked, str) else asked
                query = dict(query, metadataHeaders=list(dict.fromkeys([*asked, "From", "Subject"])))
            status, d = self.up(method, self._url(u, query), headers, None, timeout)
            if status != 200:
                return status, d
            ok, h = self._is_sim_mail(d, headers, timeout)
            if not ok:
                return self._deny("mail.read", "not a [SIM] message", 404, id=m[1])
            if query.get("format") == "full":
                self._log("allow", "mail.read", id=m[1], title=h.get("subject", ""))
            return status, _bare_mail(d)
        if method == "POST" and path == f"{GMAIL}/messages/send":
            return self._mail_out("mail.send", u, payload, payload, headers, timeout)
        if method == "POST" and path == f"{GMAIL}/drafts":
            return self._mail_out("mail.draft", u, payload, payload["message"], headers, timeout)
        return self._deny("mail.other", f"gmail route not allowed: {method} {path}")

    def _mail_search(self, u, query, headers, timeout):
        limit = int(query.get("maxResults", 25))
        q = dict(query, q=f"({query.get('q', '')}) subject:SIM from:me", maxResults=min(limit * 3, 100))
        status, d = self.up("GET", self._url(u, q), headers, None, timeout)
        if status != 200:
            return status, d
        keep = []
        for m in (d or {}).get("messages", []):
            mu = u._replace(path=f"{GMAIL}/messages/{m['id']}")
            params = {"format": "metadata", "metadataHeaders": ["From", "Subject"]}
            s, full = self.up("GET", self._url(mu, params), headers, None, timeout)
            if s == 200 and self._is_sim_mail(full, headers, timeout)[0]:
                keep.append(m)
        if self.actor == "assistant":
            self._log("allow", "mail.search", detail=query.get("q", ""), count=len(keep[:limit]))
        return 200, {"messages": keep[:limit]}

    def _take_mail_slot(self):
        """Count one outgoing mail for today; False once the daily cap is reached (shared by all processes)."""
        with open(self.dir / "mail-count.json", "a+", encoding="utf-8") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            f.seek(0)
            try:
                c = json.loads(f.read() or "{}")
            except ValueError:
                c = {}
            day = sim_day(self.clock())
            if c.get(day, 0) >= self.max_mail:
                return False
            f.seek(0), f.truncate()
            f.write(json.dumps({day: c.get(day, 0) + 1}))
            return True

    def _mail_out(self, kind, u, payload, holder, headers, timeout):
        msg = email.message_from_bytes(base64.urlsafe_b64decode(holder["raw"] + "=" * (-len(holder["raw"]) % 4)),
                                       policy=email.policy.default)
        rcpt = [a.lower() for _, a in getaddresses([str(v) for k in ("To", "Cc", "Bcc") for v in msg.get_all(k, [])])]
        allowed = self._allowed_to(headers, timeout)
        outside = [a for a in rcpt if a not in allowed]
        if outside or (not rcpt and kind != "mail.draft"):  # a draft may wait for its address; it reaches nobody
            return self._deny(kind, "recipient outside the owner's mailbox", n_outside=len(outside) or 1)
        if kind == "mail.send" and not self._take_mail_slot():
            return self._deny(kind, f"daily mail cap reached ({self.max_mail})")
        subject = tagged(str(msg.get("Subject", "")))
        del msg["Subject"]
        msg["Subject"] = subject
        holder["raw"] = base64.urlsafe_b64encode(msg.as_bytes()).decode()
        status, d = self.up("POST", self._url(u, {}), {**headers, "content-type": "application/json"},
                            json.dumps(payload).encode(), timeout)
        if status < 300:
            me = self.owner(headers, timeout)
            self._log("allow", kind, id=(d or {}).get("id"), title=subject,
                      to=["me" if a == me else "contact" for a in rcpt])
        return status, d

    # ---- calendar ----
    def _calendar(self, method, u, query, payload, headers, timeout):
        m = EVENTS.match(u.path)
        if not m:
            return self._deny("event.other", f"calendar route not allowed: {method} {u.path}")
        event_id = m[1]
        if payload and ("attendees" in payload or "conferenceData" in payload):
            return self._deny("event.other", "invitations are not allowed")
        if method == "GET" and not event_id:
            limit = int(query.get("maxResults", 50))
            status, d = self.up(method, self._url(u, dict(query, maxResults=2500)), headers, None, timeout)
            if status != 200:
                return status, d
            items = [e for e in (d or {}).get("items", []) if TAG in e.get("summary", "")]
            return 200, {"items": [_bare_event(e) for e in items[:limit]]}
        if method == "GET" and event_id:
            status, cur = self._get(self._url(u, {}), headers, timeout)
            if status != 200:
                return status, cur
            if TAG not in cur.get("summary", ""):
                return self._deny("event.read", "event is not [SIM]", 404, id=event_id)
            return 200, _bare_event(cur)
        if method == "POST" and not event_id:
            payload["summary"] = tagged(payload.get("summary"))
            status, d = self.up(method, self._url(u, {}), {**headers, "content-type": "application/json"},
                                json.dumps(payload).encode(), timeout)
            if status < 300:
                self._log("allow", "event.create", id=d.get("id"), title=d.get("summary"), **self._times(d))
            return status, _bare_event(d)
        if method in ("PATCH", "DELETE") and event_id:
            kind = "event.update" if method == "PATCH" else "event.delete"
            status, cur = self._get(self._url(u, {}), headers, timeout)
            if status != 200:
                return status, cur
            if TAG not in cur.get("summary", ""):
                return self._deny(kind, "event is not [SIM]", id=event_id)
            data = None
            if method == "PATCH":
                if "summary" in payload:
                    payload["summary"] = tagged(payload["summary"])
                data = json.dumps(payload).encode()
            status, d = self.up(method, self._url(u, {}), {**headers, "content-type": "application/json"}, data, timeout)
            if status < 300:
                self._log("allow", kind, id=event_id, title=(d or cur).get("summary"), **self._times(d or cur))
            return status, _bare_event(d)
        return self._deny("event.other", f"calendar route not allowed: {method} {u.path}")

    @staticmethod
    def _times(e):
        pick = lambda w: (w or {}).get("dateTime") or (w or {}).get("date")  # noqa: E731
        return {"start": pick(e.get("start")), "end": pick(e.get("end")), "location": e.get("location")}

    # ---- tasks ----
    def _refresh_lists(self, u, headers, timeout):
        token = None
        while True:
            q = {"maxResults": 100, **({"pageToken": token} if token else {})}
            lu = u._replace(path="/tasks/v1/users/@me/lists")
            status, d = self.up("GET", self._url(lu, q), headers, None, timeout)
            if status != 200:
                raise ValueError("cannot list task lists")
            with self._lock:
                self._lists.update({l["id"]: l.get("title", "") for l in (d or {}).get("items", [])})
            token = (d or {}).get("nextPageToken")
            if not token:
                return

    def _is_sim_list(self, list_id, u, headers, timeout):
        if list_id not in self._lists:
            self._refresh_lists(u, headers, timeout)
        return self._lists.get(list_id, "").startswith(TAG)

    def _default_list(self, u, headers, timeout):
        """The simulation's stand-in for '@default' (the user's real default list), created on first use."""
        self._refresh_lists(u, headers, timeout)
        with self._lock:
            hit = next((i for i, t in self._lists.items() if t == DEFAULT_LIST), None)
        if hit:
            return hit
        lu = u._replace(path="/tasks/v1/users/@me/lists", query="")
        status, d = self.up("POST", self._url(lu, {}), {**headers, "content-type": "application/json"},
                            json.dumps({"title": DEFAULT_LIST}).encode(), timeout)
        if status >= 300:
            raise ValueError("cannot create the [SIM] default list")
        with self._lock:
            self._lists[d["id"]] = DEFAULT_LIST
        return d["id"]

    def _resolve(self, ref, u, headers, timeout):
        ref = urllib.parse.unquote(ref)
        return self._default_list(u, headers, timeout) if ref == "@default" else ref

    def _tasks(self, method, u, query, payload, headers, timeout):
        m = TASKLISTS.match(u.path)
        if m:
            return self._tasklists(method, u, query, payload, headers, timeout, m[1] and urllib.parse.unquote(m[1]))
        m = TASKS.match(u.path)
        if not m:
            return self._deny("task.other", f"tasks route not allowed: {method} {u.path}")
        list_id = self._resolve(m[1], u, headers, timeout)
        if not self._is_sim_list(list_id, u, headers, timeout):
            return self._deny("task.other", "task list is not [SIM]", id=list_id)
        qid = urllib.parse.quote(list_id, safe="")
        task_id, is_move = m[2], bool(m[3])
        real = u._replace(path=f"/tasks/v1/lists/{qid}/tasks" + (f"/{task_id}" if task_id else "") + (m[3] or ""))
        send = {**headers, "content-type": "application/json"}
        data = json.dumps(payload).encode() if payload is not None else None
        if method == "GET":
            return self.up(method, self._url(real, query), headers, None, timeout)
        if is_move and method == "POST" and task_id:
            if query.get("destinationTasklist"):
                dest = self._resolve(query["destinationTasklist"], u, headers, timeout)
                if not self._is_sim_list(dest, u, headers, timeout):
                    return self._deny("task.move", "destination list is not [SIM]", id=task_id)
                query = dict(query, destinationTasklist=dest)
            status, d = self.up(method, self._url(real, query), send, None, timeout)
            if status < 300:
                self._log("allow", "task.move", id=task_id, title=(d or {}).get("title"), list=self._lists.get(list_id))
            return status, d
        if method == "POST" and not task_id:
            status, d = self.up(method, self._url(real, query), send, data, timeout)
            if status < 300:
                self._log("allow", "task.create", id=d.get("id"), title=d.get("title"), list=self._lists.get(list_id),
                          due=(d.get("due") or "")[:10] or None, notes=d.get("notes"))
            return status, d
        if method == "PATCH" and task_id:
            status, d = self.up(method, self._url(real, query), send, data, timeout)
            if status < 300:
                kind = {"completed": "task.complete", "needsAction": "task.reopen"}.get((payload or {}).get("status"),
                                                                                       "task.update")
                self._log("allow", kind, id=task_id, title=d.get("title"), list=self._lists.get(list_id),
                          due=(d.get("due") or "")[:10] or None, notes=d.get("notes"))
            return status, d
        if method == "DELETE" and task_id:
            _, cur = self._get(self._url(real, {}), headers, timeout)
            status, d = self.up(method, self._url(real, {}), headers, None, timeout)
            if status < 300:
                self._log("allow", "task.delete", id=task_id, title=(cur or {}).get("title"), list=self._lists.get(list_id))
            return status, d
        return self._deny("task.other", f"tasks route not allowed: {method} {u.path}")

    def _tasklists(self, method, u, query, payload, headers, timeout, list_id):
        send = {**headers, "content-type": "application/json"}
        if method == "GET" and not list_id:
            status, d = self.up(method, self._url(u, query), headers, None, timeout)
            if status != 200:
                return status, d
            with self._lock:
                self._lists.update({l["id"]: l.get("title", "") for l in (d or {}).get("items", [])})
            return 200, {**(d or {}), "items": [_bare_list(l) for l in (d or {}).get("items", []) if l.get("title", "").startswith(TAG)]}
        if method == "POST" and not list_id:
            payload["title"] = tagged(payload.get("title"))
            status, d = self.up(method, self._url(u, {}), send, json.dumps(payload).encode(), timeout)
            if status < 300:
                with self._lock:
                    self._lists[d["id"]] = d.get("title", "")
                self._log("allow", "list.create", id=d["id"], title=d.get("title"))
            return status, _bare_list(d)
        if method in ("PATCH", "DELETE") and list_id:
            kind = "list.update" if method == "PATCH" else "list.delete"
            if not self._is_sim_list(list_id, u, headers, timeout):
                return self._deny(kind, "task list is not [SIM]", id=list_id)
            data = None
            if method == "PATCH":
                payload["title"] = tagged(payload.get("title"))
                data = json.dumps(payload).encode()
            status, d = self.up(method, self._url(u, {}), send, data, timeout)
            if status < 300:
                with self._lock:
                    if method == "PATCH":
                        self._lists[list_id] = d.get("title", "")
                    title = self._lists.get(list_id)
                self._log("allow", kind, id=list_id, title=title)
            return status, _bare_list(d)
        return self._deny("task.other", f"task list route not allowed: {method} {u.path}")
