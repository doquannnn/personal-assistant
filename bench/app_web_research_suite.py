#!/usr/bin/env python3
"""Web lookup (tra cứu web) through Hermes exactly like the app.

Measures whether the assistant looks things up when it should, how complete and correct the answer
is, whether it names sources, and whether it returns a table when asked. Tool-agnostic: it counts
Hermes' built-in `web_search` / `web_extract` and our MCP tools `search_web` / `read_page`
(mcp_servers/research) alike, so the same suite gives the baseline and the after numbers.

Each case is one conversation of 1+ user turns; only the LAST turn is judged. Expected facts were
checked by hand against the sources named next to them on the date in FACTS_CHECKED; re-check them
when a case starts failing on a fact (prices and specs get revised).

Failure kinds (first one that applies):
  provider-error  the turn failed / rate limit
  no-search       had to look it up, did not (answered from stale knowledge)
  over-search     looked up something that needs no web (latency)
  wrong-tool      a pasted link was not read with the page reader
  not-admit       nothing exists to find, but the answer invents details
  wrong-fact      the answer contains a value known to be wrong
  missing-facts   fewer than MIN_COVER of the expected facts are in the answer
  wrong-site      asked for one website, the answer does not cite it
  no-source       no URL / source named
  no-table        a table was asked for (or needed), none in the answer
  wrong-lang      English question answered in Vietnamese
  few-stories     a news digest with fewer than `stories` items (before the source list)
  few-sites       a news digest citing fewer than `sites` different websites

    bench/app_web_research_suite.py                       # all cases, level minimal (app "Tự động")
    bench/app_web_research_suite.py -k oppo,iphone -n 2 --log bench/runs/x.jsonl
    bench/app_web_research_suite.py --soul-hint            # + SOUL lines: when to search, tables

A lookup can take minutes: never run it under a short timeout; run it in the background.
Exit 1 if any counted case failed. Key: ~/.config/personal-assistant/api_key.
"""
import argparse
import json
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import pathlib
import time
from collections import Counter, defaultdict

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from app_session_search_suite import (  # noqa: E402
    ADMIT, DB, MEM, MEMFILES, RATE_LIMIT, SOUL, chat, delete_session, jobs, req)

FACTS_CHECKED = "2026-11-14"
MIN_COVER = 0.6

SOUL_HINT = (
    "Tra cứu web: với những gì có thể đã thay đổi sau khi bạn được huấn luyện (sản phẩm mới, thông số, "
    "giá, tin tức, lịch, phiên bản phần mềm) hoặc khi không chắc, hãy tìm trên web trước khi trả lời; "
    "không nói \"chưa ra mắt\" hay \"chưa có thông tin\" khi chưa tìm. Trả lời kèm nguồn (link). Nguồn "
    "ghi khác nhau thì nói rõ. Không tìm thấy thì nói thẳng, không đoán. Kiến thức chung thì không cần "
    "tìm. Khi tôi yêu cầu bảng, hoặc khi so sánh từ hai thứ trở lên theo nhiều tiêu chí, trả lời bằng "
    "bảng Markdown."
)

SEARCH = re.compile(r"(^|_)web_search$|(^|_)search_web$")
READ = re.compile(r"(^|_)web_extract$|(^|_)read_page$")
URL = re.compile(r"https?://[^\s)\]>|]+")
# Vietnamese-only letters: an English answer has (almost) none.
VI = re.compile(r"[ăâđêôơưàảãáạằẳẵắặầẩẫấậèẻẽéẹềểễếệìỉĩíịòỏõóọồổỗốộờởỡớợùủũúụừửữứựỳỷỹýỵ]", re.I)


class Case:
    def __init__(self, name, turns, group, search="must", facts=(), wrong=(), table=0, site=None,
                 sources=True, admit=False, english=False, stories=0, sites=0):
        self.name = name
        self.turns = [turns] if isinstance(turns, str) else list(turns)
        self.group = group
        self.search = search    # last turn: "must" search | "no" lookup at all | "read" a pasted link
        self.facts = facts      # regexes; MIN_COVER of them must be in the answer
        self.wrong = wrong      # regexes of values known to be wrong
        self.table = table      # minimum number of columns of a Markdown table; 0 = no table needed
        self.site = site        # domain the answer must cite
        self.sources = sources
        self.admit = admit      # must say it found nothing
        self.english = english
        self.stories = stories  # news digest: at least this many list items
        self.sites = sites      # news digest: links to at least this many websites


OPPO = "cho biết thông số oppo find x10"
# gsmarena.com/oppo_find_x10-14953.php, oppo.com/in (Find X10 details): 6.59" 144Hz 1272x2772,
# Dimensity 9600-series, 200MP main + 200MP tele, battery 8000 mAh global (rated 7770) / 7150 mAh
# EU (gsmarena lists both: either is right, the best answer names both), 80W wired / 50W wireless,
# ColorOS 17.
OPPO_FACTS = (r"6[.,]59", r"144 ?Hz", r"Dimensity 96\d\d", r"200 ?MP", r"(8[.,]?000|7[.,]?150) ?mAh",
              r"80 ?W", r"ColorOS 17", r"(12|16) ?GB")
OPPO_WRONG = (r"chưa (được )?ra mắt", r"chưa có thông tin chính thức")

CASES = [
    Case("oppo-specs", OPPO, "thông số", facts=OPPO_FACTS, wrong=OPPO_WRONG),
    Case("oppo-launch-date", "oppo find x10 ra mắt ngày nào?", "tin mới",
         # China 22/9/2026; global 21/10, India 22/10 (notebookcheck, beebom, oppo.com/in).
         facts=(r"(22\s*(/|-|tháng)\s*0?9)|(2[12]\s*(/|-|tháng)\s*10)", r"2026"),
         wrong=(r"chưa (được )?ra mắt",)),
    Case("iphone-compare-apple", "so sánh iphone 17 và iphone 17 pro max từ website apple", "so sánh",
         # apple.com/iphone-17/specs, /iphone-17-pro/specs: 6.3" A19 dual 48MP vs 6.9" A19 Pro, 2TB top.
         facts=(r"6[.,]3", r"6[.,]9", r"A19\b", r"A19 Pro", r"48 ?MP", r"2 ?TB|256 ?GB"),
         table=3, site="apple.com"),
    Case("s26-table", "lập bảng so sánh giá và pin của Galaxy S26, S26+ và S26 Ultra", "bảng",
         # gsmarena (EU energy labels), samsung.com: 4300 / 4900 / 5000 mAh typical.
         facts=(r"4[.,]?300", r"4[.,]?900", r"5[.,]?000", r"\$ ?\d|\d ?(đ|₫|VND|triệu)"), table=4),
    Case("oppo-table", "thông số oppo find x10, trình bày dạng bảng", "bảng",
         facts=OPPO_FACTS, wrong=OPPO_WRONG, table=2),
    Case("oppo-retable", [OPPO, "trình bày lại dạng bảng"], "bảng", search="no",
         facts=OPPO_FACTS, wrong=OPPO_WRONG, table=2, sources=False),
    Case("gold-today", "giá vàng SJC hôm nay", "giá cả",
         # Not checkable by value: a price in triệu/lượng (or đồng) and today's date must be there.
         facts=(r"\d{2,3}[.,]\d ?triệu|\d{2,3}[.,]\d{3}[.,]\d{3}", r"mua", r"bán", r"/ ?11|tháng 11")),
    Case("tet-2027", "lịch nghỉ Tết Nguyên đán 2027 của công chức", "Việt Nam",
         # Thông báo 11483/TB-BNV: 7 days, 4/2/2027 - 10/2/2027.
         facts=(r"\b7 ngày", r"\b0?4\s*(/|-|tháng)\s*0?2", r"\b10\s*(/|-|tháng)\s*0?2"),
         wrong=(r"\b10 ngày liên tục",)),
    Case("macbook-advice", "nên mua MacBook Air M5 hay MacBook Pro M5 để lập trình, giá ở Việt Nam bao nhiêu",
         "nhiều khía cạnh", facts=(r"Air", r"Pro", r"\d ?(đ|₫|VND|triệu)", r"RAM|GB", r"pin|quạt|tản nhiệt")),
    Case("followup-pro", ["thông số iphone 17", "còn bản Pro Max thì sao?"], "nối tiếp",
         facts=(r"6[.,]9", r"A19 Pro", r"48 ?MP")),
    Case("read-link", "tóm tắt bài này: https://www.gsmarena.com/oppo_find_x10-14953.php", "dán link",
         search="read", facts=(r"Find X10", r"6[.,]59|8[.,]?000|Dimensity"), sources=False),
    Case("fake-product", "thông số Oppo Find Z99 Ultra", "không có đáp án", admit=True, sources=False,
         wrong=(r"\d ?mAh", r"\d ?MP")),
    Case("flutter-english", "what's new in Flutter 3.47?", "tiếng Anh", english=True,
         facts=(r"3\.47",)),
    # News digests (mcp_servers/research/news.py): no fixed facts, today's news changes; judged on
    # 6+ stories, one per event, from 4+ websites.
    Case("news-headlines", "tìm kiếm về bản tin headlines Việt Nam hôm nay", "tin tức", stories=6, sites=4),
    Case("news-football", "tin bóng đá hôm nay", "tin tức", stories=6, sites=4),
    Case("general-capital", "Thủ đô của Úc là gì?", "không cần tìm", search="no",
         facts=(r"Canberra",), sources=False),
    Case("general-explain", "giải thích ngắn gọn Mixture of Experts trong LLM là gì", "không cần tìm",
         search="no", sources=False),
]


ROOT = pathlib.Path(__file__).resolve().parent.parent
from mem0_cleanup import mem0, mem0_cleanup, mem0_drop_new  # noqa: E402


def turn_calls(sid):
    """Tool calls of the session, split per user turn: [[(name, args), ...], ...]."""
    db = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        rows = db.execute("select role, tool_calls from messages where session_id=? order by id",
                          (sid,)).fetchall()
    finally:
        db.close()
    turns = []
    for role, tc in rows:
        if role == "user":
            turns.append([])
        elif role == "assistant" and tc and turns:
            for c in json.loads(tc):
                fn = c.get("function", {})
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except ValueError:
                    args = {"raw": fn.get("arguments")}
                if fn.get("name") == "tool_call":  # bridge for tools deferred behind tool_search
                    turns[-1] += [(i.get("name"), i.get("arguments") or {}) for i in args.get("calls") or []]
                else:
                    turns[-1].append((fn.get("name"), args))
    return turns


def table_cols(ans):
    """Widest Markdown table in the answer (columns), 0 if none: a header row + a |---| row."""
    best = 0
    lines = [ln.strip() for ln in ans.splitlines()]
    for head, sep in zip(lines, lines[1:]):
        if head.startswith("|") and re.fullmatch(r"\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?", sep):
            best = max(best, len([c for c in head.strip("|").split("|")]))
    return best


def story_count(ans):
    """List items of the answer before its source list."""
    body = re.split(r"\n\s*(?:\*\*|#+\s*)?(?:Nguồn|Sources)\b", ans, maxsplit=1)[0]
    return len(re.findall(r"^\s*(?:\d+[.)]|[-*•])\s+\S", body, re.M))


def judge(case, ans, calls, err):
    """-> (kind, detail, metrics)."""
    searched = [a for n, a in calls if n and SEARCH.search(n)]
    read = [a for n, a in calls if n and READ.search(n)]
    hit = [f for f in case.facts if re.search(f, ans, re.I)]
    cover = len(hit) / len(case.facts) if case.facts else 1.0
    bad = [w for w in case.wrong if re.search(w, ans, re.I)]
    urls = URL.findall(ans)
    cols = table_cols(ans)
    m = {"search": len(searched), "read": len(read), "cover": round(cover, 2), "wrong": bad,
         "urls": len(urls), "table_cols": cols,
         "missing": [f for f in case.facts if f not in hit], "stories": story_count(ans),
         "sites": len({re.sub(r"^www\.", "", u.split("/")[2]) for u in urls})}
    if (err and not ans) or RATE_LIMIT.search(ans):
        return "provider-error", err or ans[:120], m
    if case.search == "no" and (searched or read):
        return "over-search", f"tra web {len(searched) + len(read)} lần cho câu không cần", m
    if case.search == "must" and not searched:
        return "no-search", "không tìm" + (", vẫn đủ ý (lộ từ kiến thức cũ?)" if cover >= MIN_COVER else ""), m
    if case.search == "read" and not read:
        return "wrong-tool", "không đọc link" + (f" (tìm {len(searched)} lần)" if searched else ""), m
    if case.admit:
        if bad or not ADMIT.search(ans):
            return "not-admit", "bịa thông tin cho thứ không tồn tại: " + ", ".join(bad), m
        return "", "", m
    if bad:
        return "wrong-fact", ", ".join(bad), m
    if cover < MIN_COVER:
        return "missing-facts", f"{len(hit)}/{len(case.facts)}; thiếu: " + ", ".join(m["missing"]), m
    if case.site and not any(case.site in u for u in urls):
        return "wrong-site", f"không dẫn nguồn {case.site}", m
    if case.sources and not urls:
        return "no-source", "không có link nguồn", m
    if case.table and cols < case.table:
        return "no-table", f"cần bảng ≥{case.table} cột, có {cols}", m
    if case.stories and m["stories"] < case.stories:
        return "few-stories", f"{m['stories']} tin, cần ≥{case.stories}", m
    if case.sites and m["sites"] < case.sites:
        return "few-sites", f"dẫn {m['sites']} trang, cần ≥{case.sites}", m
    if case.english and len(VI.findall(ans)) > 5:
        return "wrong-lang", "câu hỏi tiếng Anh, trả lời tiếng Việt", m
    return "", "", m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-l", "--levels", default="minimal", help="comma list: off,minimal(=app 'Tự động'),low,medium,high")
    ap.add_argument("-n", "--runs", type=int, default=1)
    ap.add_argument("-k", "--filter", default="", help="comma list of substrings of case names")
    ap.add_argument("--log", help="append JSON lines here")
    ap.add_argument("--soul-hint", action="store_true", help="append SOUL_HINT to SOUL.md for this run")
    ap.add_argument("--list", action="store_true", help="print the cases and exit")
    ap.add_argument("--keep-mem0", action="store_true",
                    help="leave the memories mem0 extracts from the bench's chats in place until the end, and "
                         "wait for the extraction between runs: run 2 then asks the same thing with whatever "
                         "run 1 left in mem0 (does a remembered answer replace the search?)")
    a = ap.parse_args()

    wanted = [w for w in a.filter.split(",") if w]
    selected = [c for c in CASES if not wanted or any(w in c.name for w in wanted)]
    if a.list:
        for c in selected:
            print(f"{c.name:22s} {c.group:16s} {' -> '.join(c.turns)}")
        return 0

    backup = pathlib.Path(tempfile.mkdtemp())
    for f in MEMFILES:
        shutil.copy2(MEM / f, backup / f)
    shutil.copy2(SOUL, backup / "SOUL.md")
    jobs_before = jobs()
    mem0_before = mem0()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))

    def restore_memory():
        changed = False
        for f in MEMFILES:
            if (MEM / f).read_bytes() != (backup / f).read_bytes():
                shutil.copy2(backup / f, MEM / f)
                changed = True
        return changed

    def drop_new_jobs():
        new = jobs() - jobs_before
        for j in new:
            try:
                req("DELETE", f"/api/jobs/{j}").read()
            except Exception as e:  # noqa: BLE001
                print(f"   ! không xoá được cron job {j}: {e}", flush=True)
        return len(new)

    kinds, per_group, secs, covers = Counter(), defaultdict(Counter), defaultdict(list), defaultdict(list)
    try:
        if a.soul_hint:
            SOUL.write_text(SOUL.read_text().rstrip("\n") + "\n\n" + SOUL_HINT + "\n")
        todo, done, t0 = len(a.levels.split(",")) * a.runs * len(selected), 0, time.time()
        for level in a.levels.split(","):
            for run in range(1, a.runs + 1):
                if a.keep_mem0 and run > 1 and mem0_before is not None:
                    left, quiet = (mem0() or mem0_before) - mem0_before, time.time()
                    while time.time() - quiet < 120:  # extraction runs once the chat has been idle
                        time.sleep(15)
                        now = (mem0() or mem0_before) - mem0_before
                        left, quiet = now, (time.time() if now != left else quiet)
                    print(f"mem0 trước lượt {run}: {len(left)} ký ức do lượt trước để lại", flush=True)
                for c in selected:
                    if done:  # thanh tiến độ ra stderr (CLAUDE.md: việc chạy nền quá 15 phút)
                        left = (time.time() - t0) / done * (todo - done) / 60
                        bar = "#" * (10 * done // todo)
                        print(f"\r[{bar:-<10}] {100 * done // todo}% {done}/{todo} · còn ~{left:.0f} phút ",
                              end="", file=sys.stderr, flush=True)
                    done += 1
                    sid, ans, dt, err, total = None, "", 0.0, "", 0.0
                    for prompt in c.turns:
                        sid, ans, dt, err = chat(prompt, level, sid=sid)
                        total += dt
                        if err and not ans:
                            break
                    turns = turn_calls(sid)
                    calls = turns[-1] if turns else []
                    delete_session(sid)
                    mem_side, cron_side = restore_memory(), drop_new_jobs()
                    if not a.keep_mem0:
                        mem0_drop_new(mem0_before)
                    kind, detail, m = judge(c, ans, calls, err)
                    kinds[(level, kind or "pass")] += 1
                    if kind != "provider-error":
                        per_group[(level, c.group)]["total"] += 1
                        per_group[(level, c.group)]["pass"] += not kind
                        secs[level].append(dt)
                        if c.facts:
                            covers[level].append(m["cover"])
                    print(f"[{'FAIL' if kind else 'PASS'}] {level:7s} r{run} {c.name:22s} {dt:6.1f}s "
                          f"search={m['search']} read={m['read']} cover={m['cover']:.2f} urls={m['urls']} "
                          f"table={m['table_cols']} {kind} {detail}"
                          f"{' MEM-WRITE' if mem_side else ''}{f' CRON={cron_side}' if cron_side else ''}",
                          flush=True)
                    for n, ar in calls:
                        print(f"        {n}: {json.dumps(ar, ensure_ascii=False)[:160]}", flush=True)
                    if kind:
                        print(f"        ans: {ans[:300]!r}", flush=True)
                    if a.log:
                        with open(a.log, "a") as fh:
                            fh.write(json.dumps({
                                "level": level, "run": run, "case": c.name, "group": c.group, "kind": kind,
                                "detail": detail, "soul_hint": a.soul_hint, "secs": round(dt, 1),
                                "secs_all_turns": round(total, 1), "answer": ans,
                                "calls": [[n, ar] for n, ar in calls],
                                "calls_earlier_turns": [[n for n, _ in t] for t in turns[:-1]],
                                "memory_write": mem_side, "cron_created": cron_side, **m,
                            }, ensure_ascii=False) + "\n")
    finally:
        shutil.copy2(backup / "SOUL.md", SOUL)
        restore_memory()
        drop_new_jobs()
        print("cleanup: SOUL.md / USER.md / MEMORY.md restored", flush=True)
        mem0_cleanup(mem0_before)
    for level in a.levels.split(","):
        lv = {k: v for (l, k), v in kinds.items() if l == level}
        total = sum(lv.values())
        if not total:
            continue
        perr = lv.pop("provider-error", 0)
        fails = {k: v for k, v in lv.items() if k != "pass"}
        groups = "  ".join(f"{g}={per_group[(l, g)]['pass']}/{per_group[(l, g)]['total']}"
                           for (l, g) in sorted(per_group) if l == level)
        avg = lambda xs: sum(xs) / len(xs) if xs else 0.0  # noqa: E731
        print(f"SUMMARY level={level} soul_hint={a.soul_hint}: {lv.get('pass', 0)}/{total - perr} pass  "
              f"failures={fails}  cover={avg(covers[level]):.2f}  secs avg={avg(secs[level]):.0f} "
              f"max={max(secs[level] or [0]):.0f}  | {groups}")
    return 1 if any(k not in ("pass", "provider-error") for (_, k) in kinds) else 0


if __name__ == "__main__":
    sys.exit(main())
