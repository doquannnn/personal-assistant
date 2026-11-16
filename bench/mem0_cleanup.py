"""Benches that chat with the LIVE stack leave their chats in the user's real mem0 (the plugin
extracts facts from every turn, in the background). These helpers let a bench delete what it created:

    before = mem0()                       # ids there before the bench (None: mem0 off / stack down)
    ... chats ...
    mem0_drop_new(before)                 # after a case: what has appeared so far (prints each text)
    mem0_cleanup(before)                  # in `finally`: wait for the last extractions, delete, report

Only ids that were not there in `before` are deleted. Chats the user has in the app while the bench
runs lose their new memories too. bench/memprov needs none of this: its bench Hermes has its own
Qdrant (127.0.0.1:6333, ~/.local/share/pa-membench), the live collection is never touched.
"""
import json
import pathlib
import subprocess
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent

_QDRANT = r"""
import json, sys, urllib.request
def q(path, body=None):
    r = urllib.request.Request("http://qdrant:6333" + path, json.dumps(body).encode() if body is not None else None,
                               {"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(r, timeout=60))
drop = json.load(sys.stdin)
if drop:
    pts = q("/collections/hermes/points", {"ids": drop, "with_payload": True})["result"]
    print(json.dumps([p["payload"].get("data", "") for p in pts], ensure_ascii=False))
    q("/collections/hermes/points/delete?wait=true", {"points": drop})
ids, off = [], None
while True:
    r = q("/collections/hermes/points/scroll", {"limit": 500, "with_payload": False, "offset": off})["result"]
    ids += [p["id"] for p in r["points"]]
    off = r.get("next_page_offset")
    if not off:
        break
print(json.dumps(ids))
"""


DROPPED = []  # text of every memory deleted so far: what mem0 extracted from the bench's chats


def mem0(drop=()):
    """Ids of the mem0 memories (qdrant collection `hermes`, only reachable inside the compose network),
    after deleting `drop`. None when mem0 is not there (provider off, stack down)."""
    try:
        out = subprocess.run([str(ROOT / "dc"), "exec", "-T", "agent", "python3", "-c", _QDRANT],
                             input=json.dumps(list(drop)), capture_output=True, text=True, timeout=120)
        lines = out.stdout.strip().splitlines()
        if drop:
            DROPPED.extend(json.loads(lines[-2]))
        return set(json.loads(lines[-1]))
    except Exception:  # noqa: BLE001
        return None


def mem0_drop_new(before, settle=0):
    """Delete what the bench's own chats put into mem0: a remembered answer makes the next case
    skip the search (and stays in the user's real memory). settle: also wait until no new memory
    has appeared for that many seconds (mem0 extracts in the background, after the reply).
    Chats the user has in the app while the bench runs lose their new memories too."""
    if before is None:
        return 0
    dropped, quiet_since, t0 = 0, time.time(), time.time()
    while True:
        new = (mem0() or before) - before
        if new:
            seen = len(DROPPED)
            mem0(new)
            for text in DROPPED[seen:]:
                print(f"   mem0 đã lưu (xoá): {text[:200]!r}", flush=True)
            dropped, quiet_since = dropped + len(new), time.time()
        if time.time() - quiet_since >= settle or time.time() - t0 > 600:
            return dropped
        time.sleep(15)


def mem0_cleanup(before, settle=90):
    """End of a bench: wait until mem0 has gone quiet, delete the bench's memories, say what is left."""
    if before is None:
        return
    print("cleanup: chờ mem0 tách xong các lượt cuối rồi xoá ký ức của bench…", flush=True)
    n = mem0_drop_new(before, settle=settle)
    print(f"cleanup: đã xoá {n} ký ức của bench; mem0 còn {len(mem0() or ())} (trước khi chạy: {len(before)})",
          flush=True)
