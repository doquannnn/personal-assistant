#!/usr/bin/env python3
"""Thinking-level proxy between Hermes and llama-server.

Hermes only forwards a reasoning *effort* (none/minimal/low/medium/high/xhigh/max), but
Gemma 4 and Qwen3.6 templates only know thinking on/off. This proxy turns the effort
into something the model obeys (thinking on/off + `thinking_budget_tokens`):

    none          -> thinking off (zero budget; the template itself stays in thinking mode)
    minimal       -> AUTO: classify the user's last message
                       basic    -> thinking off
                       moderate -> budget PA_THINK_AUTO_MODERATE (128)
                       complex  -> budget PA_THINK_AUTO_COMPLEX  (1024)
    low           -> budget PA_THINK_LOW    (48)
    medium        -> budget PA_THINK_MEDIUM (512)
    high/xhigh/max-> thinking on, no budget

The app's thinking button sends these via model_options.reasoning; Hermes' config
default (agent.reasoning_effort: minimal) makes AUTO the default for every client.

It also appends the current local time, weekday and the dates of the next 7 days to the last
user message of agent turns: Hermes keeps only the session's start date in the system prompt (so
the prefix stays cacheable); without the stamp the model invents the time and miscounts "thứ 7",
"mai". Appending at the end keeps the cached prefix.

Repetition loops: Gemma occasionally (~1 in 30 agent turns with a thinking budget) falls
into a runaway loop that Hermes only cuts after ~100s. Streamed replies are watched:
when the tail of the text is the same chunk repeated LOOP_REPEATS times, the proxy stops
the model and ends the stream normally. (llama.cpp's DRY sampler can be enabled for agent
turns with PA_DRY=0.8, but it also garbles verbatim copies such as dates.)

Context gauge: Hermes tags each model call with a conversation scope (config
`providers.llamacpp.session_affinity_header: X-PA-Session`). In v0.23 that value is an
opaque hash (`gwk_...`), not the session id the app knows, so the app binds the two: right
after its own reply ends it asks GET /_ctx/<session id>?bind=1, and the proxy ties that id
to the scope of the agent call that just finished (if it ended < BIND_WINDOW s ago; one
llama slot, so it is that turn's last call). Per scope the proxy keeps how many tokens the
last agent call left in llama-server's context (timings: cache_n + prompt_n + predicted_n);
GET /_ctx/<session id> -> {"used", "total"} (total = n_ctx from /props). pa-watch checks the
key and forwards it to the app. In memory only: unknown until the conversation's next turn
after a restart.

Background lane (memory provider): requests under /bg/... (Mem0's fact extraction) get thinking
off and are held until no foreground chat request is in flight and the last one ended
PA_BG_IDLE seconds ago (20; at most PA_BG_MAX_WAIT, 300 s), one at a time, then sent as /... . One llama slot:
an extraction run in the middle of a conversation queues the user behind an ~8K-token prompt
and evicts the conversation's prompt cache (bench/RESULTS.md, "Bộ khó").

Everything else passes through untouched (streaming included). One log line per chat
request: effort seen, what was applied, time to first byte and total, and `prefill=N cached=M`
(tokens llama-server evaluated / reused from its prompt cache; a big prefill on an agent turn is
a cold turn). GET /_stats?since=<unix time> returns the same per call, for pa-watch's digest.

Stdlib only. Env: PA_PROXY_HOST (127.0.0.1), PA_PROXY_PORT (8080), PA_UPSTREAM (127.0.0.1:8090), the budgets
above, PA_DRY (0 = off), PA_INJECT_TIME (1), PA_BG_IDLE (20), PA_BG_MAX_WAIT (300), PA_PROXY_DUMP (debug: write last
agent request body here), PA_PROXY_TRACE (debug: directory; every agent request body and
its raw response stream are saved there as <time>_<n>_req.json / _resp.txt).
"""
import datetime
import http.client
import json
import os
import re
import sys
import threading
import time
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# 127.0.0.1 on the host; 0.0.0.0 in the container (compose publishes it on host loopback only).
HOST = os.environ.get("PA_PROXY_HOST", "127.0.0.1")
PORT = int(os.environ.get("PA_PROXY_PORT", "8080"))
UP_HOST, UP_PORT = os.environ.get("PA_UPSTREAM", "127.0.0.1:8090").rsplit(":", 1)
BUDGET = {
    "low": int(os.environ.get("PA_THINK_LOW", "48")),
    "medium": int(os.environ.get("PA_THINK_MEDIUM", "512")),
}
AUTO_BUDGET = {
    "basic": 0,
    "moderate": int(os.environ.get("PA_THINK_AUTO_MODERATE", "128")),
    "complex": int(os.environ.get("PA_THINK_AUTO_COMPLEX", "1024")),
}
INJECT_TIME = os.environ.get("PA_INJECT_TIME", "1") != "0"
# Said at the end of a thought that hit its budget (budget > 0 only: on a zero budget it
# would add ~1s before every "off" answer). Without it Gemma sometimes kept "thinking"
# in the visible answer.
BUDGET_MSG = os.environ.get(
    "PA_THINK_BUDGET_MSG",
    "\n\nTime is up. Final answer now, in Vietnamese.\n")
# Off by default: DRY also penalises legitimate copying (it turned "11/11/2026" from the
# time stamp into "11/11/s2026"). The loop watcher below is the safety net instead.
DRY = float(os.environ.get("PA_DRY", "0"))
LOOP_REPEATS = 8          # identical consecutive chunks before we call it a loop
LOOP_PERIODS = range(6, 201)  # chunk length in characters
DUMP = os.environ.get("PA_PROXY_DUMP")
TRACE = os.environ.get("PA_PROXY_TRACE")
_trace_n = [0]
OFF = {"none", "off", "disabled"}
AUTO = {"minimal", "auto"}
HOP = {"connection", "keep-alive", "transfer-encoding", "content-length", "host"}
TIME_TAG = "[Giờ hiện tại:"
SESSION_HEADER = os.environ.get("PA_SESSION_HEADER", "X-PA-Session")
BG_PREFIX = "/bg/"
BG_IDLE = float(os.environ.get("PA_BG_IDLE", "20"))
BG_MAX_WAIT = float(os.environ.get("PA_BG_MAX_WAIT", "300"))
DEBUG_HEADERS = os.environ.get("PA_PROXY_DEBUG_HEADERS") == "1"  # names only, no values
CTX_KEEP = 1000           # conversations remembered
BIND_WINDOW = 30          # seconds after an agent call during which the app may claim it

# --- complexity heuristic (AUTO) -------------------------------------------------------
# Cheap and transparent on purpose: an LLM router would cost more than it saves on the
# 780M. Basic = chit-chat, short facts, simple requests; these get no thinking at all.
_KW = [
    r"tại sao", r"vì sao", r"giải thích", r"phân tích", r"so sánh", r"đánh giá", r"ưu (và )?nhược",
    r"ưu điểm", r"nhược điểm", r"chứng minh", r"giải (bài|phương trình|hệ)", r"tính (toán|giúp|xem|thử)?",
    r"bao nhiêu phần trăm", r"kế hoạch", r"lập lịch", r"chiến lược", r"thiết kế", r"tối ưu", r"gỡ lỗi",
    r"debug", r"lỗi", r"code", r"thuật toán", r"các bước", r"từng bước", r"làm (thế nào|sao) để",
    r"như thế nào", r"nên (chọn|làm|dùng|mua)", r"đề xuất", r"tư vấn", r"lập luận", r"suy luận",
    r"why", r"how (do|to|can|should)", r"explain", r"compare", r"analy[sz]e", r"plan", r"prove", r"calculate",
]
_KW_RE = re.compile(r"(?<!\w)(" + "|".join(_KW) + r")(?!\w)", re.IGNORECASE)
_MATH_RE = re.compile(r"\d\s*(%|[+\-*/×÷^=]\s*\d)")


# Text Hermes appends to the user's message that the user did not type: recalled memory from
# an external provider (Hermes v0.23 wraps it in <memory-context>) and our own time stamp.
# Counted, a recall block alone is >400 chars, so every question would be "complex".
_INJECTED_RE = re.compile(r"<memory-context>.*?(</memory-context>|\Z)|\[Giờ hiện tại:[^\]]*\]", re.S)


def classify(text: str) -> str:
    t = _INJECTED_RE.sub("", text).strip()
    hits = len(set(m.group(0).lower() for m in _KW_RE.finditer(t)))
    if "```" in t or len(t) > 400 or hits >= 2 or t.count("\n") >= 5:
        return "complex"
    if hits or _MATH_RE.search(t) or len(t) > 160:
        return "moderate"
    return "basic"


def _text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(p.get("text", "") for p in content if isinstance(p, dict))
    return ""


def last_user(body: dict):
    for m in reversed(body.get("messages") or []):
        if m.get("role") == "user":
            return m
    return None


# --- effort mapping --------------------------------------------------------------------
def requested_effort(body: dict):
    """Effort Hermes asked for, normalised; None when the request says nothing."""
    ctk = body.get("chat_template_kwargs") or {}
    if ctk.get("enable_thinking") is False:
        return "none"
    th = body.get("thinking")
    if isinstance(th, dict) and th.get("type") == "disabled":
        return "none"
    r = body.get("reasoning")
    if isinstance(r, dict):
        if r.get("enabled") is False:
            return "none"
        if r.get("effort"):
            return str(r["effort"]).lower()
    if body.get("reasoning_effort"):
        return str(body["reasoning_effort"]).lower()
    return None


def apply_effort(body: dict, effort):
    if effort is None:
        return "passthrough"
    for k in ("reasoning_effort", "reasoning", "thinking"):
        body.pop(k, None)
    ctk = dict(body.get("chat_template_kwargs") or {})
    body.pop("thinking_budget_tokens", None)
    body.pop("reasoning_budget_message", None)
    label = ""
    budget = None  # None = unlimited
    if effort in OFF:
        budget = 0
    elif effort in AUTO:
        msg = last_user(body)
        kind = classify(_text_of(msg.get("content")) if msg else "")
        budget = AUTO_BUDGET[kind]
        label = f"auto:{kind}/"
    elif effort in BUDGET:
        budget = BUDGET[effort]
    # The template always renders in thinking mode, and "off" is a zero thinking budget
    # (llama.cpp closes the thought channel immediately). Gemma 4's template puts
    # <|think|> at the very start of the system prompt when thinking is on, so toggling
    # enable_thinking per request would change the prompt prefix and force a full
    # re-prefill (~12s) every time AUTO switched between off and on.
    #
    # pa_thinking is read by our copy of the template (infra/chat-templates/gemma-4.jinja):
    # "off" ends the prompt with an empty, closed thought channel (also after a tool result,
    # where the stock template opened the channel itself and a budget never applied), so no
    # budget sampler is needed: its forced close of a 0-token budget sometimes produced a
    # reply llama.cpp's parser dropped (Hermes: "Empty response", retry after 5-25s).
    # "budget" leaves the channel for the model to open so thinking_budget_tokens counts.
    # Other templates ignore the unknown kwarg.
    ctk["enable_thinking"] = True
    ctk.pop("pa_thinking", None)
    if budget == 0:
        ctk["pa_thinking"] = "off"
        body["chat_template_kwargs"] = ctk
        return label + "off"
    body["chat_template_kwargs"] = ctk
    if budget is None:
        return label + "on/unlimited"
    ctk["pa_thinking"] = "budget"
    body["thinking_budget_tokens"] = budget
    if BUDGET_MSG:
        body["reasoning_budget_message"] = BUDGET_MSG
    return label + f"on/{budget}"


WEEKDAY_VI = ["T2", "T3", "T4", "T5", "T6", "T7", "CN"]


def time_stamp(now: datetime.datetime) -> str:
    """"[Giờ hiện tại: 03:47 CN 22/11/2026 | 7 ngày tới: T2 23/11, ..., CN 29/11]".

    The weekday and the next seven dates are spelled out because the local model gets relative
    days wrong on its own: "thứ 7" said on a Sunday became yesterday, "chiều mai" became today
    (SIM-023, SIM-027, SIM-028). Copying a date from this list is something it does reliably."""
    days = ", ".join(f"{WEEKDAY_VI[d.weekday()]} {d:%d/%m}"
                     for d in (now + datetime.timedelta(days=i) for i in range(1, 8)))
    return f"{TIME_TAG} {now:%H:%M} {WEEKDAY_VI[now.weekday()]} {now:%d/%m/%Y} | 7 ngày tới: {days}]"


def inject_time(body: dict, now=None):
    """Append the local time (minute precision, so tool-loop calls in the same turn share
    the same text and stay cache-friendly) to the last user message."""
    msg = last_user(body)
    if not msg:
        return
    stamp = "\n\n" + time_stamp(now or datetime.datetime.now())
    c = msg.get("content")
    if isinstance(c, str):
        if TIME_TAG not in c:
            msg["content"] = c + stamp
    elif isinstance(c, list) and not any(TIME_TAG in _text_of([p]) for p in c if isinstance(p, dict)):
        c.append({"type": "text", "text": stamp.strip()})


def is_looping(text: str) -> bool:
    """True when `text` ends with the same chunk repeated LOOP_REPEATS times."""
    for p in LOOP_PERIODS:
        n = p * LOOP_REPEATS
        if len(text) < n:
            break
        tail = text[-n:]
        unit = tail[-p:]
        # Needs letters: table rules ("| --- | --- |") and dividers repeat legitimately.
        if any(c.isalpha() for c in unit) and tail == unit * LOOP_REPEATS:
            return True
    return False


class StreamWatch:
    """Follows an OpenAI SSE stream, accumulating reasoning + content text."""

    def __init__(self):
        self.buf = b""
        self.text = ""
        self.checked = 0
        self.content = 0      # characters of visible answer
        self.reasoning = 0    # characters of thinking
        self.tool_calls = 0
        self.finish = None
        self.timings = None   # llama-server's last `timings` (final chunk)
        self.usage = None

    def summary(self) -> str:
        return (f"out=content:{self.content} reasoning:{self.reasoning} "
                f"tools:{self.tool_calls} finish={self.finish}")

    def feed(self, chunk: bytes) -> bool:
        """Returns True once the streamed text has become a repetition loop."""
        self.buf += chunk
        *lines, self.buf = self.buf.split(b"\n")
        for line in lines:
            if not line.startswith(b"data: ") or line.startswith(b"data: [DONE]"):
                continue
            try:
                d = json.loads(line[6:])
            except ValueError:
                continue
            if not isinstance(d, dict):
                continue
            self.timings = d.get("timings") or self.timings
            self.usage = d.get("usage") or self.usage
            for ch in d.get("choices") or []:
                delta = ch.get("delta") or {}
                r, c = delta.get("reasoning_content") or "", delta.get("content") or ""
                self.text += r + c
                self.reasoning += len(r)
                self.content += len(c)
                self.tool_calls += sum(1 for t in delta.get("tool_calls") or [] if t.get("id"))
                self.finish = ch.get("finish_reason") or self.finish
        if len(self.text) - self.checked < 16:  # check every ~16 new characters
            return False
        self.checked = len(self.text)
        return is_looping(self.text[-(max(LOOP_PERIODS) * LOOP_REPEATS):])


_STOP_EVENT = (b'data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}],'
               b'"object":"chat.completion.chunk"}\n\ndata: [DONE]\n\n')


def context_used(timings, usage):
    """Tokens in the model's context after a call: llama-server's documented
    cache_n + prompt_n + predicted_n, else the OpenAI usage total."""
    if isinstance(timings, dict):
        try:
            return int(timings.get("cache_n", 0)) + int(timings.get("prompt_n", 0)) + int(
                timings.get("predicted_n", 0))
        except (TypeError, ValueError):
            pass
    if isinstance(usage, dict) and isinstance(usage.get("total_tokens"), int):
        return usage["total_tokens"]
    return None


def prefill_of(timings):
    """(prompt_n, cache_n) of a call: tokens llama-server had to evaluate vs. reused from its
    prompt cache. A large prompt_n on an agent turn = the cached prefix was lost (cold turn)."""
    if not isinstance(timings, dict):
        return None
    try:
        return int(timings.get("prompt_n", 0)), int(timings.get("cache_n", 0))
    except (TypeError, ValueError):
        return None


class TurnLog:
    """Last `keep` chat calls (time, kind, seconds to first byte, prefill, cached), for
    GET /_stats?since=<unix time>: pa-watch's daily digest reads it. In memory only."""

    def __init__(self, keep=5000, clock=time.time):
        self._lock = threading.Lock()
        self._rows = []
        self._keep = keep
        self._clock = clock

    def add(self, kind, ttfb, prefill):
        row = {"t": round(self._clock(), 1), "kind": kind,
               "ttfb": None if ttfb is None else round(ttfb, 2),
               "prefill": prefill[0] if prefill else None,
               "cached": prefill[1] if prefill else None}
        with self._lock:
            self._rows.append(row)
            del self._rows[:-self._keep]

    def since(self, t):
        with self._lock:
            return [r for r in self._rows if r["t"] >= t]


TURNS = TurnLog()


class ContextLog:
    """Last context size per conversation id, bounded."""

    def __init__(self, keep=CTX_KEEP, clock=time.time):
        self.keep = keep
        self.clock = clock
        self.items = OrderedDict()   # scope -> tokens in context
        self.bound = OrderedDict()   # app session id -> scope
        self.last = None             # (scope, time) of the latest agent call
        self.lock = threading.Lock()
        self._n_ctx = None

    @staticmethod
    def _put(d, key, value, keep):
        d.pop(key, None)
        d[key] = value
        while len(d) > keep:
            d.popitem(last=False)

    def record(self, scope, used):
        if not scope or used is None:
            return
        with self.lock:
            self._put(self.items, scope, used, self.keep)
            self.last = (scope, self.clock())

    def get(self, session, bind=False):
        """Tokens in context for an app session id. `bind`: the app's reply just ended, so
        the latest agent call (if recent) was this session's."""
        with self.lock:
            if bind and self.last and self.clock() - self.last[1] < BIND_WINDOW:
                self._put(self.bound, session, self.last[0], self.keep)
            return self.items.get(self.bound.get(session, session))

    def n_ctx(self):
        """Context window per slot, from llama-server /props (cached once known)."""
        if self._n_ctx:
            return self._n_ctx
        conn = http.client.HTTPConnection(UP_HOST, int(UP_PORT), timeout=5)
        try:
            conn.request("GET", "/props")
            r = conn.getresponse()
            d = json.loads(r.read()) if r.status == 200 else {}
            n = (d.get("default_generation_settings") or {}).get("n_ctx")
            if isinstance(n, int) and n > 0:
                self._n_ctx = n
        except (OSError, ValueError):
            pass
        finally:
            conn.close()
        return self._n_ctx


CTX = ContextLog()


class Foreground:
    """Counts foreground chat requests so background ones can wait for a quiet moment."""

    def __init__(self, clock=time.time):
        self.cv = threading.Condition()
        self.inflight = 0
        self.last_end = 0.0
        self.clock = clock

    def enter(self):
        with self.cv:
            self.inflight += 1

    def leave(self):
        with self.cv:
            self.inflight -= 1
            self.last_end = self.clock()
            self.cv.notify_all()

    def state(self) -> dict:
        """For background jobs that must not start while the user is chatting (GET /_idle)."""
        with self.cv:
            return {"inflight": self.inflight, "quiet": round(self.clock() - self.last_end, 1)}

    def wait_idle(self, idle=BG_IDLE, max_wait=BG_MAX_WAIT) -> float:
        """Block until idle; returns the seconds held (gives up after max_wait)."""
        t0 = self.clock()
        with self.cv:
            while True:
                now = self.clock()
                quiet = now - self.last_end
                if not self.inflight and quiet >= idle:
                    break
                left = max_wait - (now - t0)
                if left <= 0:
                    break
                self.cv.wait(timeout=min(left, max(0.5, idle - quiet) if not self.inflight else left))
        return self.clock() - t0


FG = Foreground()
# One background request at a time: every Hermes session has its own Mem0 worker, and releasing
# them together after a quiet spell queued 20+ extractions on the single llama slot (each then
# waited minutes and hit the client's timeout).
BG_LOCK = threading.Lock()


def log(msg):
    sys.stdout.write(time.strftime("%H:%M:%S ") + msg + "\n")
    sys.stdout.flush()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):  # silence default access log
        pass

    def _ctx(self):
        path, _, query = self.path.partition("?")
        session = path[len("/_ctx/"):]
        used = CTX.get(session, bind="bind=1" in query.split("&"))
        body = json.dumps({"used": used, "total": CTX.n_ctx()}).encode() if used is not None else b""
        self.send_response(200 if body else 404)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _stats(self):
        try:
            since = float(self.path.partition("?since=")[2] or 0)
        except ValueError:
            since = 0.0
        body = json.dumps({"turns": TURNS.since(since)}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _idle(self):
        body = json.dumps(FG.state()).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _proxy(self):
        if self.command == "GET" and self.path == "/_idle":
            return self._idle()
        if self.command == "GET" and self.path.startswith("/_ctx/"):
            return self._ctx()
        if self.command == "GET" and self.path.startswith("/_stats"):
            return self._stats()
        t0 = time.time()
        background = self.path.startswith(BG_PREFIX)
        if background:
            self.path = self.path[len(BG_PREFIX) - 1:]
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else None
        note = None
        watch = None
        trace = None
        session = None   # conversation id, for agent turns only
        if raw and self.command == "POST" and self.path.rstrip("/").endswith("/chat/completions"):
            try:
                body = json.loads(raw)
                agent_turn = bool(body.get("tools"))  # side tasks (titles...) carry no tools
                effort = "none" if background else requested_effort(body)
                applied = apply_effort(body, effort)
                if agent_turn and INJECT_TIME:
                    inject_time(body)
                if agent_turn and DRY > 0:
                    body.setdefault("dry_multiplier", DRY)
                if agent_turn:
                    session = self.headers.get(SESSION_HEADER)
                    if DEBUG_HEADERS:
                        log("headers: " + ", ".join(k for k in self.headers.keys()))
                if body.get("stream"):
                    watch = StreamWatch()
                raw = json.dumps(body).encode()
                if DUMP and agent_turn:
                    with open(DUMP, "wb") as f:
                        f.write(raw)
                if TRACE and agent_turn:
                    _trace_n[0] += 1
                    trace = os.path.join(TRACE, time.strftime("%H%M%S_") + f"{_trace_n[0]:04d}")
                    with open(trace + "_req.json", "wb") as f:
                        f.write(raw)
                note = (f"{'bg   ' if background else 'agent' if agent_turn else 'side '} effort={effort} -> {applied} "
                        f"msgs={len(body.get('messages') or [])} stream={bool(body.get('stream'))}")
            except ValueError:
                pass
        headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
        if raw is not None:
            headers["Content-Length"] = str(len(raw))
        foreground = note is not None and not background
        if background and note:
            with BG_LOCK:
                FG.wait_idle()
                note += f" held={time.time() - t0:.0f}s"  # lock + quiet wait
                t0 = time.time()
                return self._forward(raw, headers, t0, note, watch, trace, session)
        if foreground:
            FG.enter()
        try:
            self._forward(raw, headers, t0, note, watch, trace, session)
        finally:
            if foreground:
                FG.leave()

    def _forward(self, raw, headers, t0, note, watch, trace, session):
        conn = http.client.HTTPConnection(UP_HOST, int(UP_PORT), timeout=3600)
        try:
            conn.request(self.command, self.path, body=raw, headers=headers)
            resp = conn.getresponse()
        except OSError as e:
            self.send_error(502, f"upstream: {e}")
            return
        self.send_response(resp.status, resp.reason)
        for k, v in resp.getheaders():
            if k.lower() not in HOP:
                self.send_header(k, v)
        self.send_header("Transfer-Encoding", "chunked")
        # One request per connection: Hermes' client drops idle keep-alive sockets,
        # which otherwise surfaces as ConnectionResetError noise. Localhost, so cheap.
        self.send_header("Connection", "close")
        self.close_connection = True
        self.end_headers()
        first = None
        looped = False
        whole = b"" if note and not watch else None  # non-streamed reply, for its timings
        try:
            while True:
                chunk = resp.read1(65536)
                if not chunk:
                    break
                if first is None:
                    first = time.time()
                if trace:
                    with open(trace + "_resp.txt", "ab") as f:
                        f.write(chunk)
                self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
                self.wfile.flush()
                if whole is not None and len(whole) < 8 << 20:
                    whole += chunk
                if watch and resp.status == 200 and watch.feed(chunk):
                    # Runaway repetition: stop generating (closing the upstream socket
                    # cancels the llama-server task) and end the SSE stream cleanly.
                    looped = True
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(_STOP_EVENT), _STOP_EVENT))
                    break
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            conn.close()
        used = None
        timings = usage = None
        if note and resp.status == 200:
            if watch:
                timings, usage = watch.timings, watch.usage
            elif whole:
                try:
                    d = json.loads(whole)
                    timings, usage = d.get("timings"), d.get("usage")
                except (ValueError, AttributeError):
                    pass
        if session and resp.status == 200:
            used = context_used(timings, usage)
            CTX.record(session, used)
        if note:
            ttfb = f"{(first - t0):.2f}s" if first else "-"
            prefill = prefill_of(timings)
            TURNS.add(note.split()[0], (first - t0) if first else None, prefill)
            log(f"{note} status={resp.status} ttfb={ttfb} total={time.time() - t0:.2f}s"
                + (f" prefill={prefill[0]} cached={prefill[1]}" if prefill else "")
                + (f" {watch.summary()}" if watch else "") + (" LOOP-CUT" if looped else "")
                + (f" ctx={session}:{used}" if session else ""))

    do_GET = do_POST = do_PUT = do_DELETE = _proxy


if __name__ == "__main__":
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    srv.daemon_threads = True
    log(f"llm-proxy :{PORT} -> {UP_HOST}:{UP_PORT} budgets={BUDGET} auto={AUTO_BUDGET} "
        f"time={INJECT_TIME} dry={DRY}")
    srv.serve_forever()
