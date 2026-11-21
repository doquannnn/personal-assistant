#!/usr/bin/env python3
"""Keeps the app crash-free without anyone watching: finds failures and says so on Telegram.

A "crash" here is anything that leaves a question without an answer:
  - an uncaught Dart error in the app (the app POSTs it to /_report, see
    app/lib/data/crash_reporter.dart; Caddy routes /_report here),
  - a turn the user never got a reply to (failed_turn / unanswered, read from
    the Hermes sessions API — the same data the app shows),
  - the chat path being down (a canary turn every PA_WATCH_CANARY_MIN minutes,
    through the public ngrok URL like the iPhone; the canary session is deleted after).

Alerts go to the Telegram DM Hermes already talks to (bot token from
~/.hermes/.env, chat from channel_directory.json), straight to the Bot API so
they still arrive when Hermes itself is the thing that is down. Each alert
kind is deduplicated; at most 10 alerts an hour. A daily digest at
PA_WATCH_DIGEST_AT (local time) lists the last 24 h, and only when something
went wrong.

It also answers GET /_ctx/<conversation id> for the app's context gauge: checks the key,
then forwards to llm-proxy (PA_PROXY), which tracks each conversation's context size.

And GET / PUT /_mem/<conversation id> ({"on": bool}) for the app's memory toggle: "off" is an
empty file named after the conversation in PA_MEM0_OFF (~/.hermes/pa-mem0-off), which the patched
mem0 plugin reads (infra/mem0/patch-toggle.py). No file = on, so a new conversation starts on.

Data (append-only JSONL, in PA_WATCH_DATA): reports.jsonl, canary.jsonl.

  python3 infra/pa-watch.py                 serve + schedule (compose service `watch`)
  python3 infra/pa-watch.py --once canary   one canary run, print the result
  python3 infra/pa-watch.py --once digest   print the digest for the last 24 h
  PA_WATCH_DRY=1 ...                        print alerts instead of sending them

Stdlib only.
"""
import argparse
import collections
import datetime as dt
import hashlib
import json
import os
import pathlib
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_env = os.environ.get
HOME = pathlib.Path.home()
HERMES_HOME = pathlib.Path(_env("PA_HERMES_HOME", str(HOME / ".hermes")))
CONF = pathlib.Path(_env("PA_CONF_DIR", str(HOME / ".config/personal-assistant")))
DATA = pathlib.Path(_env("PA_WATCH_DATA", str(HOME / ".local/share/personal-assistant/watch")))
AGENT = _env("PA_AGENT", "http://127.0.0.1:8642")
WEB = _env("PA_WEB", "http://127.0.0.1:8700")
LLM = _env("PA_LLM", "http://127.0.0.1:8090")
PROXY = _env("PA_PROXY", "http://127.0.0.1:8080")  # infra/llm-proxy.py: context gauge
DOMAIN = _env("NGROK_DOMAIN", "").strip()
HOST = _env("PA_WATCH_HOST", "127.0.0.1")
PORT = int(_env("PA_WATCH_PORT", "8710"))
CANARY_MIN = float(_env("PA_WATCH_CANARY_MIN", "15"))
DIGEST_AT = _env("PA_WATCH_DIGEST_AT", "07:40")
DRY = _env("PA_WATCH_DRY") == "1"
MEM0_OFF = pathlib.Path(_env("PA_MEM0_OFF", str(HERMES_HOME / "pa-mem0-off")))

MAX_REPORT = 16 * 1024
CANARY_PREFIX = "pa_canary_"
CANARY_QUESTION = 'Kiểm tra hệ thống: chỉ trả lời đúng một từ "ok".'


def log(msg):
    print(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {msg}", flush=True)


def read_key(name):
    try:
        return (CONF / name).read_text().strip() or None
    except OSError:
        return None


def env_file(path):
    out = {}
    try:
        for line in pathlib.Path(path).read_text().splitlines():
            k, sep, v = line.strip().partition("=")
            if sep and not k.startswith("#"):
                out[k.strip()] = v.strip().strip("'\"")
    except OSError:
        pass
    return out


def append_jsonl(name, obj):
    DATA.mkdir(parents=True, exist_ok=True)
    with open(DATA / name, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def read_jsonl(name, since):
    try:
        lines = (DATA / name).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if isinstance(o, dict) and o.get("ts", 0) >= since:
            out.append(o)
    return out


# --- Telegram --------------------------------------------------------------------------------

def telegram_target():
    """(token, chat_id) or (None, None). Env overrides, else what Hermes uses."""
    henv = env_file(HERMES_HOME / ".env")
    token = _env("TELEGRAM_BOT_TOKEN") or henv.get("TELEGRAM_BOT_TOKEN")
    chat = _env("PA_WATCH_TELEGRAM_CHAT") or henv.get("TELEGRAM_HOME_CHANNEL")
    if not chat:
        try:
            d = json.loads((HERMES_HOME / "channel_directory.json").read_text())
            dms = [c for c in d["platforms"]["telegram"] if c.get("type") == "dm"]
            chat = dms[0]["id"] if dms else None
        except (OSError, ValueError, KeyError, TypeError):
            chat = None
    return (token, str(chat)) if token and chat else (None, None)


def telegram_send(text):
    token, chat = telegram_target()
    if DRY or not token:
        log(("ALERT (dry) " if DRY else "ALERT (no telegram target) ") + text.replace("\n", " | "))
        return
    body = json.dumps({"chat_id": chat, "text": text, "disable_web_page_preview": True}).encode()
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, body, {"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=15).read()
            return
        except (urllib.error.URLError, OSError) as e:
            log(f"telegram send failed ({attempt + 1}/3): {e}")
            time.sleep(2 ** attempt)


class Alerter:
    """Sends alerts, at most once per `sig` per `every` seconds and 10 per hour."""

    def __init__(self, send=telegram_send, clock=time.time, per_hour=10):
        self._send, self._clock, self._per_hour = send, clock, per_hour
        self._last = {}
        self._window = collections.deque()
        self._lock = threading.Lock()

    def alert(self, text, sig=None, every=6 * 3600):
        now = self._clock()
        with self._lock:
            if sig is not None and now - self._last.get(sig, float("-inf")) < every:
                return False
            while self._window and now - self._window[0] > 3600:
                self._window.popleft()
            if len(self._window) >= self._per_hour:
                return False
            self._window.append(now)
            if sig is not None:
                self._last[sig] = now
        self._send(text)
        return True

    def forget(self, sig):
        with self._lock:
            self._last.pop(sig, None)


# --- Client crash reports (POST /_report) ----------------------------------------------------

def _s(v, n):
    return v[:n] if isinstance(v, str) else ""


def parse_report(raw):
    """The app's report as a clean dict, or None when it isn't one."""
    try:
        o = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(o, dict) or not isinstance(o.get("error"), str) or not o["error"].strip():
        return None
    return {
        "kind": _s(o.get("kind"), 40) or "unknown",
        "error": _s(o.get("error"), 2000),
        "stack": _s(o.get("stack"), 6000),
        "context": _s(o.get("context"), 500),
        "platform": _s(o.get("platform"), 40),
    }


def report_signature(r):
    """Same bug → same signature, whatever the numbers in the message."""
    first = re.sub(r"\d+", "N", r["error"].splitlines()[0] if r["error"] else "")
    frames = [ln.strip() for ln in r["stack"].splitlines() if ln.strip()][:3]
    frames = [re.sub(r":\d+(:\d+)?", "", f) for f in frames]
    return hashlib.sha1("|".join([r["kind"], first, *frames]).encode()).hexdigest()[:12]


def report_alert_text(r):
    frames = "\n".join([ln for ln in r["stack"].splitlines() if ln.strip()][:3])
    where = f" · {r['context']}" if r["context"] else ""
    return f"🔴 App lỗi ({r['platform'] or '?'}){where}\n{r['error'][:400]}" + (
        f"\n{frames}" if frames else "")


CTX_ID = re.compile(r"[A-Za-z0-9_.:-]{1,128}")


MEM_ID = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}")


def memory_on(session, root=None):
    return not ((root or MEM0_OFF) / session).exists()


def set_memory(session, on, root=None):
    """Turns mem0 on/off for one conversation (see infra/mem0/patch-toggle.py)."""
    root = root or MEM0_OFF
    flag = root / session
    if on:
        flag.unlink(missing_ok=True)
    else:
        root.mkdir(parents=True, exist_ok=True)
        flag.touch()


def fetch_ctx(session, bind=False, base=None):
    """(status, body) of llm-proxy's GET /_ctx/<session>; 404 = not seen yet.
    `bind`: the app's reply just ended (see llm-proxy.py, context gauge)."""
    url = f"{base or PROXY}/_ctx/{session}" + ("?bind=1" if bind else "")
    try:
        with urllib.request.urlopen(url, timeout=3) as r:
            return 200, r.read()
    except urllib.error.HTTPError as e:
        return (404, b"") if e.code == 404 else (502, b"")
    except OSError:
        return 502, b""


COLD_PREFILL = 2000  # tokens re-evaluated on an agent call: the cached prompt prefix was lost


def fetch_turns(since, base=None):
    """llm-proxy's per-call log since `since` (GET /_stats); [] when it cannot be read."""
    try:
        with urllib.request.urlopen(f"{base or PROXY}/_stats?since={since:.0f}", timeout=5) as r:
            return json.loads(r.read()).get("turns") or []
    except (OSError, ValueError, AttributeError):
        return []


def speed_line(turns):
    """Digest line about model latency, or None without agent calls."""
    agent = [t for t in turns if t.get("kind") == "agent"]
    waits = [t["ttfb"] for t in agent if isinstance(t.get("ttfb"), (int, float))]
    if not waits:
        return None
    cold = [t for t in agent if (t.get("prefill") or 0) > COLD_PREFILL]
    line = (f"• Tốc độ: {len(agent)} lượt gọi model, chờ chữ đầu p50 {_pct(waits, .5):.1f} s, "
            f"p90 {_pct(waits, .9):.1f} s")
    if cold:
        worst = max(cold, key=lambda t: t["prefill"])
        line += (f"; {len(cold)} lượt lạnh (tính lại > {COLD_PREFILL} token, nặng nhất "
                 f"{worst['prefill']} token lúc {dt.datetime.fromtimestamp(worst['t']):%H:%M})")
    return line


def make_handler(alerter, keys, mem_root=None):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _reply(self, code, body=b""):
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            if body:
                self.send_header("Content-Type", "application/json")
            self.end_headers()
            if body:
                self.wfile.write(body)

        def _authorized(self):
            auth = self.headers.get("Authorization", "")
            valid = [k for k in keys() if k]
            return auth.startswith("Bearer ") and auth[7:].strip() in valid

        def do_GET(self):
            if self.path == "/health":
                return self._reply(200, b'{"ok":true}')
            path = self.path.split("?")[0]
            if path.startswith("/_ctx/"):
                # Context gauge of a conversation (app top bar), from llm-proxy.
                if not self._authorized():
                    return self._reply(401)
                session = path[len("/_ctx/"):]
                if not CTX_ID.fullmatch(session):
                    return self._reply(400)
                bind = "bind=1" in self.path.partition("?")[2].split("&")
                return self._reply(*fetch_ctx(session, bind=bind))
            if path.startswith("/_mem/"):
                return self._memory(path, None)
            self._reply(404)

        def _memory(self, path, body):
            """GET → {"on": bool}; PUT {"on": bool} → the new state."""
            if not self._authorized():
                return self._reply(401)
            session = path[len("/_mem/"):]
            if not MEM_ID.fullmatch(session):
                return self._reply(400)
            if body is not None:
                try:
                    on = json.loads(body)["on"]
                except (ValueError, KeyError, TypeError):
                    return self._reply(400)
                if not isinstance(on, bool):
                    return self._reply(400)
                try:
                    set_memory(session, on, mem_root)
                except OSError as e:
                    log(f"memory toggle {session}: {e}")
                    return self._reply(500)
            return self._reply(200, json.dumps({"on": memory_on(session, mem_root)}).encode())

        def do_PUT(self):
            path = self.path.split("?")[0]
            if not path.startswith("/_mem/"):
                return self._reply(404)
            try:
                n = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                n = -1
            if n < 0 or n > 1024:
                return self._reply(413)
            return self._memory(path, self.rfile.read(n))

        def do_POST(self):
            if self.path.split("?")[0] not in ("/_report", "/report"):
                return self._reply(404)
            if not self._authorized():
                return self._reply(401)
            try:
                n = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                n = -1
            if n < 0 or n > MAX_REPORT:
                return self._reply(413)
            r = parse_report(self.rfile.read(n))
            if r is None:
                return self._reply(400)
            r["sig"] = report_signature(r)
            r["ts"] = time.time()
            append_jsonl("reports.jsonl", r)
            alerter.alert(report_alert_text(r), sig="report:" + r["sig"])
            self._reply(204)

    return Handler


# --- Canary ----------------------------------------------------------------------------------

def sse_verdict(lines):
    """Reads Hermes session SSE lines like the app does → (ok, text, reason)."""
    event, text, failure = "", "", ""
    for raw in lines:
        line = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
        line = line.rstrip("\r\n")
        if line.startswith("event:"):
            event = line[6:].strip()
            continue
        if not line.startswith("data:"):
            continue
        try:
            data = json.loads(line[5:].strip())
        except ValueError:
            continue
        if not isinstance(data, dict):
            continue
        if event == "assistant.delta" and isinstance(data.get("delta"), str):
            text += data["delta"]
        elif event == "assistant.completed" and not text and isinstance(data.get("content"), str):
            text = data["content"]
        elif event == "error":
            failure = f"error: {data.get('message', '?')}"
        elif event in ("run.failed", "run.cancelled") and not failure:
            failure = event
        elif event == "done":
            if failure:
                return False, text, failure
            return (True, text, "") if text.strip() else (False, text, "empty reply")
    return False, text, failure or "stream closed before done"


def _call(method, url, key, body=None, timeout=30, sse=False):
    h = {"Authorization": f"Bearer {key}", "ngrok-skip-browser-warning": "1",
         "Accept": "text/event-stream" if sse else "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    return urllib.request.urlopen(urllib.request.Request(url, data, h, method=method), timeout=timeout)


def canary_base():
    """Through the same door the iPhone uses when there is one. Same URLs as the app: Caddy
    strips `/api` and Hermes serves `/api/sessions` under it, hence `/api/api/sessions`."""
    return (f"https://{DOMAIN}/api" if DOMAIN else f"{WEB}/api"), ("tunnel" if DOMAIN else "web")


def canary_once(base, key, timeout=120):
    sid = f"{CANARY_PREFIX}{int(time.time())}"
    sessions = f"{base}/api/sessions"
    t0 = time.time()
    try:
        try:
            _call("POST", sessions, key, {"id": sid, "title": "canary", "source": "api_server"}).read()
        except urllib.error.HTTPError as e:
            if e.code != 409:
                raise
        res = _call("POST", f"{sessions}/{sid}/chat/stream", key,
                    {"message": CANARY_QUESTION, "model_options": {"reasoning": {"enabled": False}}},
                    timeout=timeout, sse=True)
        ok, text, reason = sse_verdict(res)
    except urllib.error.HTTPError as e:
        ok, text, reason = False, "", f"HTTP {e.code}"
    except (urllib.error.URLError, OSError) as e:
        ok, text, reason = False, "", f"{type(e).__name__}: {getattr(e, 'reason', e)}"
    secs = round(time.time() - t0, 2)
    try:
        _call("DELETE", f"{sessions}/{sid}", key, timeout=10).read()
    except (urllib.error.URLError, OSError):
        pass
    return {"ok": ok, "reason": reason, "seconds": secs, "reply": text[:80]}


def probe(url, timeout=5):
    try:
        urllib.request.urlopen(urllib.request.Request(url, headers={"ngrok-skip-browser-warning": "1"}),
                               timeout=timeout).read(64)
        return True
    except urllib.error.HTTPError as e:
        return e.code < 500  # reached it; 401/404 still means "up"
    except (urllib.error.URLError, OSError):
        return False


def diagnose():
    """Which hop of tunnel → web → agent → llm is down, innermost first."""
    hops = [("LLM (llama.cpp)", f"{LLM}/health"), ("agent (Hermes)", f"{AGENT}/health"),
            ("web (Caddy)", f"{WEB}/")]
    if DOMAIN:
        hops.append(("tunnel (ngrok)", f"https://{DOMAIN}/"))
    for name, url in hops:
        if not probe(url):
            return f"{name} không phản hồi"
    return "mọi tầng đều sống: lỗi ở lượt chat (model/agent)"


class CanaryWatch:
    """Alerts after 2 failures in a row, reminds every 6 h, says when it recovers."""

    def __init__(self, alerter):
        self.alerter, self.fails, self.down = alerter, 0, False

    def record(self, result, where=""):
        append_jsonl("canary.jsonl", {"ts": time.time(), "where": where, **result})
        if result["ok"]:
            if self.down:
                self.alerter.alert(f"✅ Trợ lý trả lời lại bình thường ({result['seconds']} s).")
            self.fails, self.down = 0, False
            self.alerter.forget("canary-down")
            return
        self.fails += 1
        if self.fails >= 2:
            why = result.get("diagnosis") or ""
            sent = self.alerter.alert(
                f"🔴 Trợ lý không trả lời được ({self.fails} lần liên tiếp qua {where}): "
                f"{result['reason']}" + (f"\n{why}" if why else ""),
                sig="canary-down")
            self.down = self.down or sent


def user_busy(key, within=120):
    """A real turn in the last couple of minutes: skip the canary, don't steal the LLM slot."""
    try:
        res = _call("GET", f"{AGENT}/api/sessions?source=api_server&limit=5", key, timeout=10)
        data = json.loads(res.read()).get("data", [])
    except (urllib.error.URLError, OSError, ValueError, AttributeError):
        return False
    now = time.time()
    return any(isinstance(s.get("last_active"), (int, float)) and now - s["last_active"] < within
               for s in data if isinstance(s, dict))


# --- Daily digest ----------------------------------------------------------------------------

def analyze_turns(msgs, since, settle=300, now=None):
    """(questions asked since `since`, [(ts, question, why)] that got no answer)."""
    now = time.time() if now is None else now
    asked, bad = 0, []
    for i, m in enumerate(msgs):
        ts = m.get("timestamp") or 0
        if ts < since:
            continue
        if m.get("display_kind") == "failed_turn":
            bad.append((ts, _s(m.get("content"), 60), "failed_turn"))
            continue
        if m.get("role") != "user" or now - ts < settle:
            continue
        asked += 1
        answered = False
        for n in msgs[i + 1:]:
            if n.get("role") == "user" and n.get("display_kind") != "failed_turn":
                break
            c = n.get("content")
            if (n.get("role") == "assistant" and isinstance(c, str) and c.strip()
                    and n.get("display_kind") != "failed_turn"):
                answered = True
                break
        if not answered:
            bad.append((ts, _s(m.get("content"), 60), "không có câu trả lời"))
    return asked, bad


def scan_turns(key, since):
    res = _call("GET", f"{AGENT}/api/sessions?source=api_server&limit=200", key)
    sessions = json.loads(res.read()).get("data", [])
    asked, bad = 0, []
    for s in sessions:
        sid = s.get("id", "")
        if sid.startswith(CANARY_PREFIX) or (s.get("last_active") or 0) < since:
            continue
        q = urllib.parse.quote(sid, safe="")
        r = _call("GET", f"{AGENT}/api/sessions/{q}/messages?limit=500&order=latest", key)
        a, b = analyze_turns(json.loads(r.read()).get("data", []), since)
        asked += a
        bad += b
    return asked, bad


LOG_LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d+ ([A-Z]+) (\S+?):(.*)")
# Telegram blips (DNS/timeout to api.telegram.org): Hermes logs these as ERROR while it rebuilds
# the adapter, then reconnects on its own. Only a problem if no recovery followed.
TG_NET = re.compile(r"Network Retry Loop|telegram_network_error|network-recovery deadline"
                    r"|calling `get_updates` one more time")
TG_OK = re.compile(r"Telegram polling (recovered|confirmed healthy)")


def _log_lines(path, since, tail=4 << 20):
    """(timestamp, level, logger, message) of log lines at or after `since`."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - tail))
            lines = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return
    for line in lines:
        m = LOG_LINE.match(line)
        if m:
            ts = dt.datetime.strptime(m[1], "%Y-%m-%d %H:%M:%S").timestamp()
            if ts >= since:
                yield ts, m[2], m[3], m[4]


def scan_errors(path, since, tail=4 << 20):
    """ERROR lines per logger in Hermes' errors.log since `since`, minus Telegram network blips."""
    return collections.Counter(lg for _, lv, lg, msg in _log_lines(path, since, tail)
                               if lv == "ERROR" and not TG_NET.search(msg))


def telegram_blips(errors_path, gateway_path, since):
    """(blip ERROR lines, still_down): still_down when no recovery is logged after the last blip."""
    blips = [ts for ts, lv, _, msg in _log_lines(errors_path, since)
             if lv == "ERROR" and TG_NET.search(msg)]
    if not blips:
        return 0, False
    ok = [ts for ts, _, _, msg in _log_lines(gateway_path, blips[-1]) if TG_OK.search(msg)]
    return len(blips), not ok


def _pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p * (len(xs) - 1))))] if xs else None


def digest(since=None):
    """(something_wrong, text) for the last 24 h."""
    since = time.time() - 86400 if since is None else since
    lines, wrong = [], False
    key = read_key("api_key")
    if key:
        try:
            asked, bad = scan_turns(key, since)
        except (urllib.error.URLError, OSError, ValueError) as e:
            asked, bad = 0, []
            lines.append(f"• Chat: không đọc được lịch sử ({e})")
            wrong = True
        if bad:
            wrong = True
            lines.append(f"• Chat: {len(bad)}/{asked} lượt hỏi không được trả lời")
            for ts, q, why in bad[:5]:
                lines.append(f"   {dt.datetime.fromtimestamp(ts):%d/%m %H:%M} {why}: {q!r}")
        elif asked:
            lines.append(f"• Chat: {asked}/{asked} lượt hỏi đều được trả lời")
    errs = scan_errors(HERMES_HOME / "logs/errors.log", since)
    if errs:
        wrong = True
        lines.append("• Hermes errors.log: " + ", ".join(f"{k} ×{v}" for k, v in errs.most_common(5)))
    blips, down = telegram_blips(HERMES_HOME / "logs/errors.log", HERMES_HOME / "logs/gateway.log", since)
    if down:
        wrong = True
        lines.append(f"• Telegram: mất kết nối tới api.telegram.org, chưa thấy nối lại ({blips} lỗi)")
    elif blips:
        lines.append(f"• Telegram: rớt mạng tạm thời ({blips} lỗi), đã tự nối lại")
    reports = read_jsonl("reports.jsonl", since)
    if reports:
        wrong = True
        sigs = collections.Counter(r.get("sig") for r in reports)
        top = max(reports, key=lambda r: sigs[r.get("sig")])
        lines.append(f"• App: {len(reports)} lỗi Dart, {len(sigs)} loại; nhiều nhất: {top['error'][:120]!r}")
    runs = read_jsonl("canary.jsonl", since)
    if runs:
        fails = [r for r in runs if not r.get("ok")]
        secs = [r["seconds"] for r in runs if r.get("ok")]
        wrong = wrong or bool(fails)
        lines.append(f"• Canary: {len(runs) - len(fails)}/{len(runs)} lượt ổn"
                     + (f", p50 {_pct(secs, .5)} s, p95 {_pct(secs, .95)} s" if secs else ""))
    speed = speed_line(fetch_turns(since))
    if speed:
        lines.append(speed)
    head = "🟠 Báo cáo 24 h: có vấn đề" if wrong else "🟢 Báo cáo 24 h: không có lỗi"
    return wrong, "\n".join([head, *lines])


# --- Main loop -------------------------------------------------------------------------------

def _keys():
    return [read_key("api_key")]


def run_canary(watch):
    key = read_key("api_key")
    if not key:
        log("canary skipped: no api_key")
        return
    if user_busy(key):
        log("canary skipped: a real turn is running")
        return
    base, where = canary_base()
    result = canary_once(base, key)
    if not result["ok"]:
        result["diagnosis"] = diagnose()
    log(f"canary via {where}: {'ok' if result['ok'] else 'FAIL ' + result['reason']} {result['seconds']} s")
    watch.record(result, where)


def _due_digest(last_day, now):
    h, m = (int(x) for x in DIGEST_AT.split(":"))
    return now.date() != last_day and (now.hour, now.minute) >= (h, m)


def serve():
    alerter = Alerter()
    watch = CanaryWatch(alerter)
    server = ThreadingHTTPServer((HOST, PORT), make_handler(alerter, _keys))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    log(f"pa-watch on {HOST}:{PORT}; canary every {CANARY_MIN} min via {canary_base()[1]}; "
        f"digest at {DIGEST_AT}; telegram {'dry' if DRY else ('on' if telegram_target()[0] else 'off')}")
    next_canary = time.time() + 120  # let llm-warmup finish first
    last_digest = dt.date.today() if _due_digest(None, dt.datetime.now()) else None
    while True:
        if CANARY_MIN > 0 and time.time() >= next_canary:
            try:
                run_canary(watch)
            except Exception as e:  # never let the watcher itself die
                log(f"canary crashed: {e!r}")
            next_canary = time.time() + CANARY_MIN * 60
        now = dt.datetime.now()
        if _due_digest(last_digest, now):
            last_digest = now.date()
            try:
                wrong, text = digest()
                log(text.replace("\n", " | "))
                if wrong:
                    alerter.alert(text)
            except Exception as e:
                log(f"digest crashed: {e!r}")
        time.sleep(20)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--once", choices=["canary", "digest"])
    args = ap.parse_args()
    if args.once == "canary":
        base, where = canary_base()
        r = canary_once(base, read_key("api_key") or "")
        if not r["ok"]:
            r["diagnosis"] = diagnose()
        print(json.dumps({"via": where, **r}, ensure_ascii=False))
    elif args.once == "digest":
        print(digest()[1])
    else:
        serve()


if __name__ == "__main__":
    main()
