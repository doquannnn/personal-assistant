"""Minimal Gmail + Google Calendar REST client (stdlib only); tasks.py adds Google Tasks on top of `call`.

Auth: an OAuth refresh token (infra/google-auth.py writes it) is exchanged for an access token,
kept in memory until a minute before it expires. `http` is injectable so tests run without Google.
"""
import base64
import datetime as dt
import hashlib
import html
import json
import re
import secrets
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from email.message import EmailMessage
from email.utils import getaddresses, parsedate_to_datetime
from zoneinfo import ZoneInfo

TOKEN_URL = "https://oauth2.googleapis.com/token"
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
CAL = "https://www.googleapis.com/calendar/v3"
SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",  # drafts + send
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/calendar.calendarlist.readonly",
    "https://www.googleapis.com/auth/tasks",
]
BODY_CHARS = 8000
CONFIRM_TTL = 3600    # an unanswered question is forgotten after an hour
LENGTH_WARN_TTL = 3600  # a "length kept" warning stays valid this long: the model may ask the user first


class AuthError(Exception):
    """No usable login: the model gets the message, the user runs infra/google-auth.py."""


class ApiError(Exception):
    pass


def urllib_http(method, url, headers=None, body=None, timeout=30):
    """(status, parsed JSON or None). Never raises on HTTP status."""
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw, status = r.read(), r.status
    except urllib.error.HTTPError as e:
        raw, status = e.read(), e.code
    try:
        return status, json.loads(raw) if raw else None
    except ValueError:
        return status, {"raw": raw[:500].decode(errors="replace")}


def user_typed(db_path):
    """-> said(code, since): True when the user's own message, after the gmail_send result that showed
    `code` and in that same conversation, contains the code. Reads Hermes' state.db (read-only).

    Only a user-role row proves the user answered: the model, an email or a web page can write the code
    into a tool call or a reply, never into the user's message. No state.db -> never confirmed."""
    def said(code, since):
        try:
            db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5)
        except sqlite3.Error:
            return False
        try:
            rows = db.execute(
                "SELECT u.content FROM messages t JOIN messages u"
                " ON u.session_id = t.session_id AND u.id > t.id"
                " WHERE t.role = 'tool' AND t.tool_name LIKE '%gmail_send' AND t.timestamp >= ?"
                " AND instr(t.content, ?) > 0"
                " AND u.role = 'user' AND u._compressed_summary = 0",
                (since - 5, code)).fetchall()  # Hermes stores the result as JSON: quotes come back as \"
        except sqlite3.Error:
            return False
        finally:
            db.close()
        return any(re.search(rf"(?<!\d){code}(?!\d)", c or "") for (c,) in rows)
    return said


class Google:
    def __init__(self, client_id, client_secret, refresh_token, tz="UTC", http=urllib_http, clock=time.time,
                 user_said=lambda code, since: False):
        self.cid, self.secret, self.refresh = client_id, client_secret, refresh_token
        self.tz = ZoneInfo(tz)
        self.http = http
        self.clock = clock
        self._asked = {}      # confirm code -> (mail it is for, when the user was asked); see send_confirmed
        self.user_said = user_said
        self._length_warned = {}  # event id -> (end that was ignored, when) (see update_event)
        self._token, self._exp, self._lock = None, 0.0, threading.Lock()
        self._me = None

    # ---- plumbing ----
    def access_token(self):
        with self._lock:
            if self._token and time.time() < self._exp - 60:
                return self._token
            body = urllib.parse.urlencode({
                "grant_type": "refresh_token", "refresh_token": self.refresh,
                "client_id": self.cid, "client_secret": self.secret}).encode()
            status, d = self.http("POST", TOKEN_URL, {"content-type": "application/x-www-form-urlencoded"}, body)
            if status != 200 or not d or "access_token" not in d:
                err = (d or {}).get("error", status)
                raise AuthError(f"Google login expired or revoked ({err}). "
                                "The user must run: python3 infra/google-auth.py")
            self._token, self._exp = d["access_token"], time.time() + int(d.get("expires_in", 3600))
            return self._token

    def call(self, method, url, params=None, payload=None):
        if params:
            url += "?" + urllib.parse.urlencode(params, doseq=True)
        headers = {"authorization": f"Bearer {self.access_token()}"}
        body = None
        if payload is not None:
            headers["content-type"] = "application/json"
            body = json.dumps(payload).encode()
        status, d = self.http(method, url, headers, body)
        if status == 401:
            self._token = None
            raise AuthError("Google rejected the token. The user must run: python3 infra/google-auth.py")
        if status >= 400:
            msg = ((d or {}).get("error") or {})
            msg = msg.get("message") if isinstance(msg, dict) else msg
            raise ApiError(f"Google API {status}: {msg or d}")
        return d or {}

    # ---- time helpers ----
    def parse_time(self, s):
        """'2026-11-17', '2026-11-17 09:00', '2026-11-17T09:00[:00][+07:00]' -> aware datetime or date."""
        s = s.strip().replace(" ", "T")
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
            return dt.date.fromisoformat(s)
        t = dt.datetime.fromisoformat(s)
        return t if t.tzinfo else t.replace(tzinfo=self.tz)

    def rfc3339(self, s, end_of_day=False):
        t = self.parse_time(s)
        if isinstance(t, dt.date) and not isinstance(t, dt.datetime):
            t = dt.datetime.combine(t, dt.time.max if end_of_day else dt.time.min, self.tz)
        return t.isoformat()

    def _when(self, s):
        t = self.parse_time(s)
        if isinstance(t, dt.datetime):
            return {"dateTime": t.isoformat(), "timeZone": str(self.tz)}
        return {"date": t.isoformat()}

    def _fmt(self, w):
        if "date" in w:
            return w["date"]
        return dt.datetime.fromisoformat(w["dateTime"]).astimezone(self.tz).strftime("%Y-%m-%d %H:%M")

    # ---- calendar ----
    def _event_line(self, e):
        parts = [f"id={e['id']}", f"{self._fmt(e['start'])} → {self._fmt(e['end'])}", e.get("summary", "(no title)")]
        if e.get("location"):
            parts.append(f"@ {e['location']}")
        return " | ".join(parts)

    def list_events(self, start, end, query=None, calendar="primary", limit=50):
        params = {"timeMin": self.rfc3339(start), "timeMax": self.rfc3339(end, end_of_day=True),
                  "singleEvents": "true", "orderBy": "startTime", "maxResults": limit}
        if query:
            params["q"] = query
        d = self.call("GET", f"{CAL}/calendars/{urllib.parse.quote(calendar)}/events", params)
        items = d.get("items", [])
        if not items:
            return "No events in that range."
        return "\n".join(self._event_line(e) for e in items)

    def list_calendars(self):
        d = self.call("GET", f"{CAL}/users/me/calendarList")
        return "\n".join(f"id={c['id']} | {c.get('summary', '')}{' (primary)' if c.get('primary') else ''}"
                         for c in d.get("items", []))

    def _all_day_end(self, start, end):
        """Google's all-day end date is exclusive: one day on 5/12 ends 6/12. Models send end = start (SIM-022)."""
        s, e = self.parse_time(start), self.parse_time(end)
        if not isinstance(s, dt.datetime) and not isinstance(e, dt.datetime) and e <= s:
            return (s + dt.timedelta(days=1)).isoformat()
        return end

    def create_event(self, summary, start, end, description=None, location=None, calendar="primary"):
        ev = {"summary": summary, "start": self._when(start), "end": self._when(self._all_day_end(start, end))}
        if description:
            ev["description"] = description
        if location:
            ev["location"] = location
        e = self.call("POST", f"{CAL}/calendars/{urllib.parse.quote(calendar)}/events", payload=ev)
        return "Created: " + self._event_line(e)

    def update_event(self, event_id, summary=None, start=None, end=None, description=None, location=None,
                     calendar="primary"):
        patch = {k: v for k, v in (("summary", summary), ("description", description), ("location", location)) if v}
        url = f"{CAL}/calendars/{urllib.parse.quote(calendar)}/events/{event_id}"
        old = self._span(self.call("GET", url)) if start else None
        if start:
            patch["start"] = self._when(start)
        same_kind = start and old is not None and isinstance(self.parse_time(start), dt.datetime) == isinstance(old, dt.timedelta)
        note = ""
        if same_kind:
            # Moving an event keeps its length. Models invent an end of exactly one hour after the new start
            # (a 30-minute call became an hour): that end counts only when sent again after the warning below.
            length = old if isinstance(old, dt.timedelta) else dt.timedelta(days=old)
            kept = self._when((self.parse_time(start) + length).isoformat())
            patch["end"] = kept
            if end and self._when(end) != kept:
                now, warned = self.clock(), self._length_warned.pop(event_id, None)
                guess = isinstance(old, dt.timedelta) and self.parse_time(end) == self.parse_time(start) + dt.timedelta(hours=1)
                if not guess or (warned and warned[0] == end and now - warned[1] < LENGTH_WARN_TTL):
                    patch["end"] = self._when(end)
                else:
                    self._length_warned[event_id] = (end, now)
                    note = (f" (NOT changed: length kept at {self._length(old)}, the end given was ignored. Only if "
                            "the user really asked for this new end or length, call again with the same start and end; "
                            "otherwise tell the user the event keeps its length)")
        elif end:
            patch["end"] = self._when(self._all_day_end(start, end) if start else end)
        e = self.call("PATCH", url, payload=patch)
        return "Updated: " + self._event_line(e) + note

    @staticmethod
    def _span(e):
        """Length of an event: timedelta when timed, a day count (int) when all-day, None if unknown."""
        s, n = e.get("start") or {}, e.get("end") or {}
        if s.get("dateTime") and n.get("dateTime"):
            return dt.datetime.fromisoformat(n["dateTime"]) - dt.datetime.fromisoformat(s["dateTime"])
        if s.get("date") and n.get("date"):
            return (dt.date.fromisoformat(n["date"]) - dt.date.fromisoformat(s["date"])).days
        return None

    @staticmethod
    def _length(span):
        return f"{span} day(s)" if isinstance(span, int) else f"{int(span.total_seconds() // 60)} min"

    def delete_event(self, event_id, calendar="primary"):
        self.call("DELETE", f"{CAL}/calendars/{urllib.parse.quote(calendar)}/events/{event_id}")
        return f"Deleted event {event_id}."

    # ---- gmail ----
    def me(self):
        if not self._me:
            self._me = self.call("GET", f"{GMAIL}/profile")["emailAddress"]
        return self._me

    def search_mail(self, query, limit=25):
        d = self.call("GET", f"{GMAIL}/messages", {"q": query, "maxResults": min(int(limit), 50)})
        ids = [m["id"] for m in d.get("messages", [])]
        if not ids:
            return "No messages match."
        out = []
        for mid in ids:
            m = self.call("GET", f"{GMAIL}/messages/{mid}", {
                "format": "metadata", "metadataHeaders": ["From", "To", "Subject", "Date"]})
            h = {x["name"].lower(): x["value"] for x in m.get("payload", {}).get("headers", [])}
            out.append(f"id={mid} | {self._mail_date(h.get('date', ''))} | From: {h.get('from', '')} | "
                       f"Subject: {h.get('subject', '(no subject)')}\n  {html.unescape(m.get('snippet', ''))}")
        more = "\n(more results exist: narrow the query)" if d.get("nextPageToken") else ""
        count = f"\n({len(out)} messages. When summarizing, mention every one, also short notes with no task or deadline.)"
        return "\n".join(out) + more + count

    def read_mail(self, message_id):
        m = self.call("GET", f"{GMAIL}/messages/{message_id}", {"format": "full"})
        p = m.get("payload", {})
        h = {x["name"].lower(): x["value"] for x in p.get("headers", [])}
        text = body_text(p)
        cut = f"\n[cut: {len(text) - BODY_CHARS} more characters]" if len(text) > BODY_CHARS else ""
        return (f"From: {h.get('from', '')}\nTo: {h.get('to', '')}\nDate: {self._mail_date(h.get('date', ''))}\n"
                f"Subject: {h.get('subject', '')}\n\n{text[:BODY_CHARS]}{cut}")

    def _mail_date(self, value):
        """The Date header in local time: "hôm nay" in a mail must be read against the user's own day."""
        try:
            return parsedate_to_datetime(value).astimezone(self.tz).strftime("%Y-%m-%d %H:%M")
        except (TypeError, ValueError):
            return value

    def _raw(self, to, subject, body, cc=None):
        msg = EmailMessage()
        if to:
            msg["To"] = ", ".join(self._addr(to))
        if cc:
            msg["Cc"] = ", ".join(self._addr(cc))
        msg["From"] = self.me()
        msg["Subject"] = subject
        msg.set_content(body)
        return base64.urlsafe_b64encode(msg.as_bytes()).decode()

    def _addr(self, addrs):
        if isinstance(addrs, str):
            addrs = [addrs]
        out = []
        for a in addrs:
            if a.strip().lower() in ("me", "myself", "self", "tôi", "chính tôi"):
                out.append(self.me())
            else:
                got = [e for _, e in getaddresses([a]) if "@" in e]
                if not got:
                    raise ApiError(f"Not an email address: {a!r}. Use 'me' for the user's own mailbox.")
                out.extend(got)
        return out

    def send_mail(self, to, subject, body, cc=None):
        r = self.call("POST", f"{GMAIL}/messages/send", payload={"raw": self._raw(to, subject, body, cc)})
        return f"Sent to {', '.join(self._addr(to))} (message id {r.get('id')})."

    def send_confirmed(self, to, subject, body, cc=None, confirm_code=None):
        """gmail_send: mail to anyone but the user goes out only after the user typed the code in their
        own message. The code is random and the check reads the user's message (user_said), so neither
        the model nor text it read (an email, a web page) can confirm a mail by itself."""
        rcpt = self._addr(to) + self._addr(cc or [])
        if all(a.lower() == self.me().lower() for a in rcpt):
            return self.send_mail(to, subject, body, cc)
        mail = hashlib.sha256(json.dumps([sorted(a.lower() for a in rcpt), subject, body]).encode()).hexdigest()
        now = self.clock()
        self._asked = {k: v for k, v in self._asked.items() if now - v[1] < CONFIRM_TTL}
        code = next((k for k, v in self._asked.items() if v[0] == mail), None)
        if code is None:
            code = f"{secrets.randbelow(10**6):06d}"
            while code in self._asked:
                code = f"{secrets.randbelow(10**6):06d}"
            self._asked[code] = (mail, now)
        elif confirm_code == code and self.user_said(code, self._asked[code][1]):
            del self._asked[code]
            return self.send_mail(to, subject, body, cc)
        elif confirm_code:
            return (f"NOT SENT: the user's own message does not contain the code {code} yet. Do not say the mail "
                    f"was sent. Show the user the recipient ({', '.join(rcpt)}), subject and body again and ask "
                    f"them to reply with {code} if they want it sent; then end your turn.")
        return (f"NOT SENT. Show the user the recipient ({', '.join(rcpt)}), subject and body, and tell them to "
                f"reply with the code {code} if they want it sent; then end your turn. Never type or answer the "
                f"code yourself. Only after the user's own message contains {code}, call gmail_send again with "
                f"the same to, subject, body and confirm_code=\"{code}\".")

    def draft_mail(self, to, subject, body, cc=None):
        good, names = [], []
        for a in ([to] if isinstance(to, str) else to or []):
            try:
                self._addr([a])
                good.append(a)
            except ApiError:
                names.append(a)
        r = self.call("POST", f"{GMAIL}/drafts", payload={"message": {"raw": self._raw(good, subject, body, cc)}})
        who = f"for {', '.join(self._addr(good))}" if good else "with no recipient yet"
        left = f" No address known for {', '.join(names)}: the user fills it in before sending." if names else ""
        return f"Draft saved {who} (draft id {r.get('id')}). The user sends it from Gmail.{left}"


def _b64(data):
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", errors="replace")


def body_text(part):
    """Plain text of a Gmail payload: text/plain preferred, else text/html stripped."""
    plain, htm = [], []

    def walk(p):
        mt, data = p.get("mimeType", ""), (p.get("body") or {}).get("data")
        if data and mt == "text/plain":
            plain.append(_b64(data))
        elif data and mt == "text/html":
            htm.append(_b64(data))
        for c in p.get("parts", []) or []:
            walk(c)
    walk(part)
    if plain:
        return "\n".join(plain).strip()
    t = "\n".join(htm)
    t = re.sub(r"(?is)<(script|style).*?</\1>", "", t)
    t = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>", "\n", t)
    t = html.unescape(re.sub(r"<[^>]+>", "", t))
    return re.sub(r"\n\s*\n+", "\n\n", re.sub(r"[ \t]+", " ", t)).strip()
