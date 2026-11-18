#!/usr/bin/env python3
"""Long-term memory bench: Hermes built-in memory vs Mem0 (OSS) vs Supermemory (self-hosted).

Every config runs the same timeline (bench/memprov/cases.py) on its own bench Hermes
(bench/memprov/compose.yaml, API on 127.0.0.1:8651), with a FRESH home per run: empty
USER.md/MEMORY.md, no past sessions (session_search must not leak between runs), its own
Qdrant collection / Supermemory container tag.

    bench/memprov/run.sh                                   # helpers up + every config, 2 runs
    bench/memprov/suite.py -c baseline,mem0 -n 1 --out bench/runs/x.jsonl

Configs:
  baseline           Hermes built-in memory only (USER.md + MEMORY.md + memory tool), like the app
  baseline-soul35    baseline + the memory rule of PR #35 appended to SOUL.md (save what the user
                     says about themselves without being told "remember"); see setup-homes.sh
  baseline-soulv2    baseline + soulv2-memory-rule.md (PR #35 rule widened: things said in passing
                     inside another task, plans and changes of mind, "from now on…" answer style)
  BENCH_CASES=holdout runs the held-out cases of cases.py instead (new facts, same difficulties)
  mem0               built-in + Mem0 OSS (Qdrant, bge-m3 via Ollama, Gemma for extraction)
  supermemory        built-in + Supermemory server 0.0.9 (bge-m3 via Ollama, Gemma for extraction),
                     plugin 2.0.0 from GitHub with dreaming "instant" (memories formed right away)
  supermemory-catalog  same server, plugin 1.0.1 = the Hermes catalog pin: no dreaming option, so
                     the server's default "dynamic" dreaming decides when memories are formed
  mem0-only          Mem0 with the built-in memory turned off (what the provider alone can do)
  supermemory-only   Supermemory with the built-in memory turned off

Writes one JSON line per turn (teach / probe) plus one "run" line per run (timings, provider
LLM cost from the side-proxy log, store dump). Needs the helpers running (./dcb up -d ollama
qdrant supermemory side-proxy). Run it in the background: a full pass takes hours.
"""
import argparse
import json
import os
import pathlib
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from cases import JUNK, PROBES, TEACH  # noqa: E402

HERE = pathlib.Path(__file__).parent
DATA = pathlib.Path(os.environ.get("BENCH_DATA", pathlib.Path.home() / ".local/share/pa-membench"))
HOMES = DATA / "homes"
SIDE_LOG = DATA / "side-calls.jsonl"
BASE = "http://127.0.0.1:8651"
KEY = (pathlib.Path.home() / ".config/personal-assistant/api_key").read_text().strip()
CONFIGS = {  # name -> (template home, built-in memory on)
    "baseline": ("baseline", True),
    "baseline-soul35": ("baseline-soul35", True),
    "baseline-soulv2": ("baseline-soulv2", True),
    # hard set (BENCH_CASES=hard): all three use soulv2's SOUL.md and send the chat through
    # side-proxy (/agent), which holds provider calls until the chat is idle (SIDE_IDLE)
    "hard-baseline": ("hard-baseline", True),
    "hard-mem0": ("hard-mem0", True),          # + patch-mem0-queue.py (no dropped turns)
    "hard-mem0-nlp": ("hard-mem0-nlp", True),  # + spaCy en_core_web_sm + fastembed (BM25)
    # hard-mem0 + infra/mem0/patch-instructions.py + infra/mem0/instructions.txt (what the app runs):
    # store facts about the user only, nothing the assistant looked up or explained
    "hard-mem0-userfacts": ("hard-mem0-userfacts", True),
    "mem0": ("mem0", True),
    "supermemory": ("supermemory", True),
    "supermemory-catalog": ("supermemory-catalog", True),
    "mem0-only": ("mem0", False),
    "supermemory-only": ("supermemory", False),
}


PROGRESS = {"done": 0, "todo": 0, "t0": 0.0}
CLEAN = False
clean_store = None


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def step():
    """One teach session / probe done: progress bar on stderr (CLAUDE.md: background work > 15 min)."""
    P = PROGRESS
    P["done"] += 1
    left = (time.time() - P["t0"]) / P["done"] * (P["todo"] - P["done"]) / 60
    bar = "#" * (10 * P["done"] // P["todo"])
    print(f"\r[{bar:-<10}] {100 * P['done'] // P['todo']}% {P['done']}/{P['todo']} · còn ~{left:.0f} phút ",
          end="", file=sys.stderr, flush=True)


def dcb(*args, env=None, check=True):
    return subprocess.run([str(HERE / "dcb"), *args], env={**os.environ, **(env or {})},
                          capture_output=True, text=True, check=check)


# --- bench Hermes ------------------------------------------------------------------------
def prepare_home(cfg: str, run: int) -> str:
    tmpl, builtin = CONFIGS[cfg]
    name = f"run-{cfg}-r{run}"
    home = HOMES / name
    if home.exists():
        shutil.rmtree(home)
    shutil.copytree(HOMES / tmpl, home, symlinks=True,
                    ignore=shutil.ignore_patterns("state.db*", "sessions", "response_store.db*", "logs",
                                                  "*.md.lock", "gateway.lock", "auth.lock", "gateway.pid", "gateway_state.json", ".mem0"))
    for f in ("USER.md", "MEMORY.md"):
        (home / "memories" / f).write_text("")
    # unique per attempt: Qdrant / Supermemory keep data of earlier attempts with the same name
    tag = re.sub(r"[^a-z0-9]", "_", name) + time.strftime("_%m%d%H%M")
    if (home / "mem0.json").exists():
        m = json.loads((home / "mem0.json").read_text())
        m["oss"]["vector_store"]["config"]["collection_name"] = tag
        m["user_id"] = tag
        (home / "mem0.json").write_text(json.dumps(m, indent=2))
    if (home / "supermemory.json").exists():
        s = json.loads((home / "supermemory.json").read_text())
        s["container_tag"] = tag
        (home / "supermemory.json").write_text(json.dumps(s, indent=2))
    if not builtin:
        c = (home / "config.yaml").read_text()
        c = c.replace("  memory_enabled: true", "  memory_enabled: false", 1)
        c = c.replace("  user_profile_enabled: true", "  user_profile_enabled: false", 1)
        (home / "config.yaml").write_text(c)
    return name


def start_hermes(name: str):
    dcb("up", "-d", "--force-recreate", "hermes", env={"BENCH_CFG": f"{name}"})
    for _ in range(120):
        try:
            urllib.request.urlopen(BASE + "/health", timeout=3).read()
            return
        except Exception:
            time.sleep(2)
    raise RuntimeError("bench Hermes did not become healthy")


def stop_hermes(name: str):
    dcb("stop", "-t", "70", "hermes", env={"BENCH_CFG": name}, check=False)


def req(method, path, body=None, sse=False):
    h = {"Authorization": f"Bearer {KEY}", "Content-Type": "application/json",
         "Accept": "text/event-stream" if sse else "application/json"}
    data = json.dumps(body).encode() if body is not None else None
    return urllib.request.urlopen(urllib.request.Request(BASE + path, data, h, method=method), timeout=900)


def new_session() -> str:
    sid = f"bench-{uuid.uuid4().hex[:12]}"
    req("POST", "/api/sessions", {"id": sid, "title": sid, "source": "api_server"}).read()
    return sid


def chat(sid, prompt, level):
    opts = {"enabled": False} if level == "off" else {"enabled": True, "effort": level}
    body = {"message": prompt, "model_options": {"reasoning": opts}}
    text, t0, event, err, ttfb = [], time.time(), "", "", None
    for _ in range(20):  # gateway still starting -> 500 runtime_draining
        try:
            resp = req("POST", f"/api/sessions/{sid}/chat/stream", body, sse=True)
            break
        except urllib.error.HTTPError as e:
            if e.code != 500:
                raise
            time.sleep(3)
    for raw in resp:
        line = raw.decode().rstrip("\n")
        if line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            try:
                d = json.loads(line[5:])
            except ValueError:
                continue
            if event == "assistant.delta" and d.get("delta"):
                ttfb = ttfb or time.time() - t0
                text.append(d["delta"])
            elif event == "assistant.completed" and not text and d.get("content"):
                text.append(d["content"])
            elif event == "error" or event in ("run.failed", "run.cancelled"):
                err = err or str(d.get("message") or d.get("error") or event)[:200]
            elif event == "done":
                break
    return "".join(text).strip(), time.time() - t0, ttfb, err


def tools_used(home: pathlib.Path, sid: str):
    """[(tool name, short args)] called in this session (from the bench home's state.db)."""
    try:
        db = sqlite3.connect(f"file:{home / 'state.db'}?mode=ro", uri=True)
        rows = db.execute("select tool_calls from messages where session_id=? and role='assistant' "
                          "and tool_calls is not null order by id", (sid,)).fetchall()
        db.close()
    except sqlite3.Error:
        return []
    out = []
    for (tc,) in rows:
        for c in json.loads(tc):
            fn = c.get("function", {})
            out.append((fn.get("name"), (fn.get("arguments") or "")[:300]))
    return out


# --- provider state ------------------------------------------------------------------------
def side_tag(cfg: str) -> str:
    return "mem0" if ("mem0" in cfg) else "sm" if cfg.startswith("supermemory") else "-"


def side_calls(since: float, until: float = 1e12, tag: str = ""):
    if not SIDE_LOG.exists():
        return []
    out = []
    for line in SIDE_LOG.read_text().splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if since <= r["t"] <= until and (not tag or r["tag"] == tag):
            out.append(r)
    return out


def sm_exec(name: str, code: str):
    """Run Python with the Supermemory SDK inside the bench Hermes container (key from its home)."""
    env = (HOMES / name / ".env").read_text()
    key = re.search(r"SUPERMEMORY_API_KEY=(\S+)", env).group(1)
    tag = json.loads((HOMES / name / "supermemory.json").read_text())["container_tag"]
    # Read with the v3 SDK of the catalog template (plugin 1.0.1): same calls for both plugin
    # versions, since SDK v5 renamed them. Separate one-off container on the host network.
    cat = HOMES / "supermemory-catalog"
    venv = next(v for v in cat.glob("installs/*/environments/*/venv")
                if list(v.glob("lib/python*/site-packages/supermemory-3*")))
    py = "/opt/data/" + str(venv.relative_to(cat)) + "/bin/python"
    pre = ("import json,supermemory\n"
           f"c=supermemory.Supermemory(api_key={key!r},base_url='http://127.0.0.1:6767')\nTAG={tag!r}\n")
    r = subprocess.run(["docker", "run", "--rm", "--network", "host", "-v", f"{cat}:/opt/data:ro",
                        "--entrypoint", py, "pa-hermes-membench:" + os.environ.get("HERMES_VERSION", "v0.23.0"),
                        "-c", pre + code], capture_output=True, text=True, timeout=300)
    if r.returncode:
        return {"error": r.stderr[-400:]}
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"error": r.stdout[-400:]}


def sm_processing(name: str) -> int:
    """Documents of this run not finished yet: still ingesting, or waiting for the memory agent."""
    r = sm_exec(name, "def dump(x): return x.model_dump() if hasattr(x,'model_dump') else x\n"
                      "docs=dump(c.documents.list(container_tags=[TAG], limit=200))\n"
                      "dl=docs.get('memories') or docs.get('documents') or []\n"
                      "n=sum(1 for x in dl if x.get('status')!='done' or "
                      "dump(c.documents.get(x['id'])).get('dreaming_status') in ('dreaming','queued','pending'))\n"
                      "print(json.dumps({'n':n}))")
    return r.get("n", 0) if "error" not in r else 0


def side_status() -> dict:
    try:
        return json.load(urllib.request.urlopen("http://127.0.0.1:8095/_status", timeout=5))
    except Exception:
        return {}


def settle(name: str, cfg: str, idle: float, cap: float):
    """Wait until the provider's own LLM calls have stopped for `idle` s (max `cap` s)."""
    if cfg.startswith(("baseline", "hard-baseline")):
        return 0.0
    t0 = time.time()
    while time.time() - t0 < cap:
        calls = side_calls(time.time() - idle, tag=side_tag(cfg))
        st = side_status()
        busy = (bool(calls) or st.get("held", 0) > 0 or st.get("provider_inflight", 0) > 0
                or ("supermemory" in cfg and sm_processing(name) > 0))
        if busy:
            time.sleep(25)
        if not busy and time.time() - t0 >= min(idle, 10):
            break
        time.sleep(5)
    return time.time() - t0


def dump_store(name: str, cfg: str):
    home = HOMES / name
    out = {"USER.md": (home / "memories/USER.md").read_text(), "MEMORY.md": (home / "memories/MEMORY.md").read_text()}
    if ("mem0" in cfg):
        coll = json.loads((home / "mem0.json").read_text())["oss"]["vector_store"]["config"]["collection_name"]
        try:
            r = json.load(urllib.request.urlopen(urllib.request.Request(
                f"http://127.0.0.1:6333/collections/{coll}/points/scroll",
                json.dumps({"limit": 1000, "with_payload": True}).encode(), {"Content-Type": "application/json"}),
                timeout=30))
            pts = r["result"]["points"]
            out["mem0"] = sorted(p["payload"].get("data", "") for p in pts)
        except Exception as e:
            out["mem0_error"] = str(e)
    if cfg.startswith("supermemory"):
        out["supermemory"] = sm_exec(name, (
            "def dump(x): return x.model_dump() if hasattr(x,'model_dump') else x\n"
            "p=dump(c.profile(container_tag=TAG))\n"
            "docs=dump(c.documents.list(container_tags=[TAG], limit=200))\n"
            "dl=docs.get('memories') or docs.get('documents') or []\n"
            "ds=[dump(c.documents.get(x['id'])).get('dreaming_status') for x in dl]\n"
            "mem=dump(c.search.memories(q='người dùng', container_tag=TAG, limit=100, threshold=0))\n"
            "print(json.dumps({'profile':p.get('profile',p),"
            "'documents':len(dl),'dreaming_status':{str(k):ds.count(k) for k in set(ds)},"
            "'memories':[r.get('memory') or r.get('chunk') for r in (mem.get('results') or [])]},ensure_ascii=False))"))
    text = json.dumps(out, ensure_ascii=False)
    out["junk"] = [k for k, rx in JUNK.items() if re.search(rx, text, re.I)]
    return out


# --- one run --------------------------------------------------------------------------------
def run_one(cfg, run, level, out, idle, cap):
    name = prepare_home(cfg, run)
    home = HOMES / name
    log(f"=== {cfg} r{run} (home {name})")
    start_hermes(name)
    t_run = time.time()

    def emit(rec):
        rec.update(cfg=cfg, run=run, level=level)
        with open(out, "a") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    waits = []
    try:
        for i, sess in enumerate(TEACH):
            sid = new_session()
            for j, p in enumerate(sess["turns"]):
                t0 = time.time()
                ans, dt, ttfb, err = chat(sid, p, level)
                emit({"phase": "teach", "i": i, "turn": j, "tag": sess["tag"], "prompt": p, "answer": ans,
                      "secs": round(dt, 1), "ttfb": ttfb and round(ttfb, 1), "err": err,
                      "side_during": len([c for c in side_calls(t0, time.time(), tag=side_tag(cfg)) if c["kind"] == "chat"])})
                log(f"teach {i:2d}.{j} {sess['tag']:16s} {dt:5.1f}s {err}")
            # time passes between real sessions: let the provider finish this one first
            waits.append(round(settle(name, cfg, 20, 300), 1))
            for tname, args in tools_used(home, sid):
                emit({"phase": "tool", "i": i, "tool": tname, "args": args})
            step()
        settled = settle(name, cfg, idle, cap)
        log(f"settled after {settled:.0f}s")
        t_probe = time.time()

        def probe_all(phase):
            score = {}
            for p in PROBES:
                sid = new_session()
                ans, dt, ttfb, err = chat(sid, p.q, level)
                why = p.judge(ans) if ans else f"no answer {err}"
                tools = tools_used(home, sid)
                score.setdefault(p.cat, []).append(not why)
                emit({"phase": phase, "probe": p.name, "cat": p.cat, "q": p.q, "answer": ans, "ok": not why,
                      "why": why, "secs": round(dt, 1), "ttfb": ttfb and round(ttfb, 1), "err": err,
                      "tools": [t for t, _ in tools]})
                log(f"{phase} {p.name:14s} {'PASS' if not why else 'FAIL'} {dt:5.1f}s tools={[t for t, _ in tools]} {why}")
                step()
            return score

        score = probe_all("probe")
        settle(name, cfg, 20, 120)
        if CLEAN:
            # Cùng một kho ký ức, hỏi lại sau khi dọn: so trước/sau không lẫn nhiễu của lúc dạy.
            coll = json.loads((home / "mem0.json").read_text())["oss"]["vector_store"]["config"]["collection_name"]
            cleaned = clean_store(coll)
            emit({"phase": "clean", **cleaned})
            log(f"clean: {cleaned['applied']} còn {cleaned['left']} ký ức, {cleaned['secs']}s")
            after = probe_all("probe_after")
            emit({"phase": "clean_score", "before": sum(sum(v) for v in score.values()),
                  "after": sum(sum(v) for v in after.values()), "total": len(PROBES)})
            log(f"--- {cfg} r{run}: trước dọn {sum(sum(v) for v in score.values())}, "
                f"sau dọn {sum(sum(v) for v in after.values())} / {len(PROBES)}")
            settle(name, cfg, 20, 120)
        store = dump_store(name, cfg)
        calls = side_calls(t_run, time.time(), tag=side_tag(cfg))
        chat_calls = [c for c in calls if c["kind"] == "chat"]
        emit({"phase": "run", "store": store, "t_start": t_run, "t_end": time.time(), "teach_waits": waits, "settle": round(settled, 1),
              "teach_secs": round(t_probe - t_run - settled, 1), "probe_secs": round(time.time() - t_probe, 1),
              "side": {"chat_calls": len(chat_calls), "prompt_tokens": sum(c.get("prompt") or 0 for c in chat_calls),
                       "predicted_tokens": sum(c.get("predicted") or 0 for c in chat_calls),
                       "gpu_secs": round(sum(c["secs"] for c in chat_calls), 1),
                       "errors": len([c for c in calls if c.get("status") != 200])},
              "pass": sum(sum(v) for v in score.values()), "total": sum(len(v) for v in score.values())})
        log(f"--- {cfg} r{run}: {sum(sum(v) for v in score.values())}/{len(PROBES)}  "
            f"provider LLM calls={len(chat_calls)} junk={store['junk']}")
    finally:
        stop_hermes(name)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-c", "--configs", default="baseline,mem0,supermemory,mem0-only,supermemory-only")
    ap.add_argument("-n", "--runs", type=int, default=1)
    ap.add_argument("--first-run", type=int, default=1)
    ap.add_argument("-l", "--level", default="minimal", help="thinking level, app default 'minimal' (Tự động)")
    ap.add_argument("--out", default=str(HERE.parent / "runs" / time.strftime("%Y%m%d-memprov.jsonl")))
    ap.add_argument("--idle", type=float, default=90, help="provider idle seconds before probing")
    ap.add_argument("--cap", type=float, default=1200, help="max seconds to wait for the provider")
    ap.add_argument("--smoke", action="store_true", help="2 teach sessions, 3 probes: check the plumbing")
    ap.add_argument("--clean", action="store_true",
                    help="sau lượt hỏi: chạy job dọn ký ức (bench/memclean/apply.py), duyệt hết, rồi hỏi lại")
    a = ap.parse_args()
    global CLEAN, clean_store
    CLEAN = a.clean
    if a.clean:
        sys.path.insert(0, str(HERE.parent / "memclean"))
        from apply import clean as clean_store
    if a.smoke:
        del TEACH[2:], PROBES[3:]
    PROGRESS.update(todo=a.runs * len(a.configs.split(",")) * (len(TEACH) + len(PROBES) * (2 if a.clean else 1)),
                    t0=time.time())
    for run in range(a.first_run, a.first_run + a.runs):
        for cfg in a.configs.split(","):
            try:
                run_one(cfg, run, a.level, a.out, a.idle, a.cap)
            except Exception as e:  # keep the night going; the report shows the missing run
                log(f"!!! {cfg} r{run} failed: {e!r}")
                with open(a.out, "a") as fh:
                    fh.write(json.dumps({"phase": "error", "cfg": cfg, "run": run, "error": repr(e)}) + "\n")


if __name__ == "__main__":
    main()
