"""Minimal Gmail + Google Calendar REST client (stdlib only); tasks.py adds Google Tasks on top of `call`.

Auth: an OAuth refresh token (infra/google-auth.py writes it) is exchanged for an access token,
kept in memory until a minute before it expires. `http` is injectable so tests run without Google.
"""
import base64
import datetime as dt
import html
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from email.message import EmailMessage
from email.utils import getaddresses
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


class Google:
    def __init__(self, client_id, client_secret, refresh_token, tz="UTC", http=urllib_http):
        self.cid, self.secret, self.refresh = client_id, client_secret, refresh_token
        self.tz = ZoneInfo(tz)
        self.http = http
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

    def create_event(self, summary, start, end, description=None, location=None, calendar="primary"):
        ev = {"summary": summary, "start": self._when(start), "end": self._when(end)}
        if description:
            ev["description"] = description
        if location:
            ev["location"] = location
        e = self.call("POST", f"{CAL}/calendars/{urllib.parse.quote(calendar)}/events", payload=ev)
        return "Created: " + self._event_line(e)

    def update_event(self, event_id, summary=None, start=None, end=None, description=None, location=None,
                     calendar="primary"):
        patch = {k: v for k, v in (("summary", summary), ("description", description), ("location", location)) if v}
        if start:
            patch["start"] = self._when(start)
        if end:
            patch["end"] = self._when(end)
        e = self.call("PATCH", f"{CAL}/calendars/{urllib.parse.quote(calendar)}/events/{event_id}", payload=patch)
        return "Updated: " + self._event_line(e)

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
            out.append(f"id={mid} | {h.get('date', '')} | From: {h.get('from', '')} | "
                       f"Subject: {h.get('subject', '(no subject)')}\n  {html.unescape(m.get('snippet', ''))}")
        more = "\n(more results exist: narrow the query)" if d.get("nextPageToken") else ""
        return "\n".join(out) + more

    def read_mail(self, message_id):
        m = self.call("GET", f"{GMAIL}/messages/{message_id}", {"format": "full"})
        p = m.get("payload", {})
        h = {x["name"].lower(): x["value"] for x in p.get("headers", [])}
        text = body_text(p)
        cut = f"\n[cut: {len(text) - BODY_CHARS} more characters]" if len(text) > BODY_CHARS else ""
        return (f"From: {h.get('from', '')}\nTo: {h.get('to', '')}\nDate: {h.get('date', '')}\n"
                f"Subject: {h.get('subject', '')}\n\n{text[:BODY_CHARS]}{cut}")

    def _raw(self, to, subject, body, cc=None):
        msg = EmailMessage()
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

    def draft_mail(self, to, subject, body, cc=None):
        r = self.call("POST", f"{GMAIL}/drafts", payload={"message": {"raw": self._raw(to, subject, body, cc)}})
        return f"Draft saved for {', '.join(self._addr(to))} (draft id {r.get('id')}). The user sends it from Gmail."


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
