#!/usr/bin/env python3
"""Markdown tables from a suite.py log.

    bench/memprov/report.py bench/runs/20261113-memprov.jsonl \
        bench/runs/20261113-memprov-night.log bench/runs/20261113-memprov-side-calls.jsonl

With the console log and the side-proxy log, the provider's own LLM calls are recounted per run
from the run's time window and the provider's tag (runs logged before t_start/t_end existed
counted every tag in the window).
"""
import json
import statistics as st
import sys
from collections import defaultdict

sys.path.insert(0, __import__("os").path.dirname(__file__))
from cases import HOLDOUT_PROBES, PROBES  # noqa: E402

if "holdout" in sys.argv[1]:
    PROBES = HOLDOUT_PROBES
elif "hard" in sys.argv[1]:
    from cases_hard import PROBES  # noqa: E402,F811

rows = [json.loads(line) for line in open(sys.argv[1])]
if len(sys.argv) > 3:
    import datetime
    import re as _re
    side = [json.loads(x) for x in open(sys.argv[3]) if x.strip()]
    starts = []  # (epoch, cfg, run) from "HH:MM:SS === cfg rN" lines; the night starts 2026-11-13
    day, last = datetime.date(2026, 11, 13), None
    for line in open(sys.argv[2]):
        m = _re.match(r"(\d\d):(\d\d):(\d\d) (===|---) (\S+) r(\d+)", line)
        if not m:
            continue
        t = datetime.time(*map(int, m.group(1, 2, 3)))
        if last and t < last:
            day += datetime.timedelta(days=1)
        last = t
        starts.append((datetime.datetime.combine(day, t).timestamp(), m.group(4), m.group(5), int(m.group(6))))
    win = {}
    for ep, kind, cfg, run in starts:
        win.setdefault((cfg, run), [None, None])[0 if kind == "===" else 1] = ep
    for r in rows:
        if r.get("phase") == "run":
            a, b = r.get("t_start"), r.get("t_end")
            if a is None:
                a, b = win.get((r["cfg"], r["run"]), (None, None))
            tag = "mem0" if ("mem0" in r["cfg"]) else "sm" if r["cfg"].startswith("supermemory") else "-"
            if a and b:
                cs = [c for c in side if a <= c["t"] <= b and c["tag"] == tag and c["kind"] == "chat"]
                r["side"] = {"chat_calls": len(cs),
                             "prompt_tokens": sum((c.get("prompt") or 0) + (c.get("cached") or 0) for c in cs),
                             "uncached_tokens": sum(c.get("prompt") or 0 for c in cs),
                             "predicted_tokens": sum(c.get("predicted") or 0 for c in cs),
                             "gpu_secs": round(sum(c["secs"] for c in cs), 1),
                             "errors": len([c for c in cs if c.get("status") != 200])}

# re-judge every stored answer with the current rules in cases.py
_probe = {p.name: p for p in PROBES}
for r in rows:
    if r.get("phase") == "probe" and r.get("answer") and r["probe"] in _probe:
        r["why"] = _probe[r["probe"]].judge(r["answer"])
        r["ok"] = not r["why"]
ORDER = ["hard-baseline", "hard-mem0", "hard-mem0-nlp", "baseline", "baseline-soul35", "baseline-soulv2", "mem0", "supermemory", "supermemory-catalog", "mem0-only", "supermemory-only"]
cfgs = [c for c in ORDER if any(r.get("cfg") == c for r in rows)]
cats = list(dict.fromkeys(p.cat for p in PROBES))


def by(cfg, phase):
    return [r for r in rows if r.get("cfg") == cfg and r.get("phase") == phase]


def mean(xs):
    return f"{st.mean(xs):.1f}" if xs else "-"


print("### Điểm theo nhóm (đạt / số lượt hỏi, cộng mọi lần chạy)\n")
print("| Nhóm | " + " | ".join(cfgs) + " |")
print("|---|" + "---:|" * len(cfgs))
for cat in cats:
    cells = []
    for c in cfgs:
        ps = [r for r in by(c, "probe") if r["cat"] == cat]
        cells.append(f"{sum(r['ok'] for r in ps)}/{len(ps)}" if ps else "-")
    print(f"| {cat} | " + " | ".join(cells) + " |")
tot = []
for c in cfgs:
    ps = by(c, "probe")
    tot.append(f"**{sum(r['ok'] for r in ps)}/{len(ps)}**")
print("| **Tổng** | " + " | ".join(tot) + " |")

print("\n### Chi phí\n")
print("| | " + " | ".join(cfgs) + " |")
print("|---|" + "---:|" * len(cfgs))
lines = defaultdict(list)
for c in cfgs:
    runs = by(c, "run")
    teach = by(c, "teach")
    probe = by(c, "probe")
    lines["Số lần chạy"].append(str(len(runs)))
    lines["TB một lượt dạy (s)"].append(mean([r["secs"] for r in teach]))
    lines["TB một câu hỏi (s)"].append(mean([r["secs"] for r in probe]))
    lines["Gọi LLM riêng của provider / lần chạy"].append(mean([r["side"]["chat_calls"] for r in runs]))
    lines["Token prompt của provider / lần chạy (gồm phần cache)"].append(mean([r["side"]["prompt_tokens"] for r in runs]).replace(".0", ""))
    lines["… trong đó phải tính lại (không trúng cache)"].append(mean([r["side"].get("uncached_tokens", r["side"]["prompt_tokens"]) for r in runs]).replace(".0", ""))
    lines["Token sinh ra của provider / lần chạy"].append(mean([r["side"]["predicted_tokens"] for r in runs]).replace(".0", ""))
    lines["Thời gian các lần gọi đó, gồm chờ hàng đợi GPU (s)"].append(mean([r["side"]["gpu_secs"] for r in runs]))
    lines["Chờ provider xong sau phần dạy (s)"].append(mean([r["settle"] for r in runs]))
    lines["Gọi tool memory trong câu hỏi"].append(
        str(sum(1 for r in probe for t in r.get("tools", []) if "memory" in t or t.startswith(("mem0", "supermemory")))))
for k, v in lines.items():
    print(f"| {k} | " + " | ".join(v) + " |")

print("\n### Từng câu hỏi (✓ đạt, ✗ trượt; mỗi ký tự là một lần chạy)\n")
print("| Câu hỏi | Nhóm | " + " | ".join(cfgs) + " |")
print("|---|---|" + "---|" * len(cfgs))
for p in PROBES:
    cells = []
    for c in cfgs:
        rs = [r for r in by(c, "probe") if r["probe"] == p.name]
        cells.append("".join("✓" if r["ok"] else "✗" for r in rs) or "-")
    print(f"| {p.name} | {p.cat} | " + " | ".join(cells) + " |")

print("\n### Kho nhớ sau mỗi lần chạy\n")
for c in cfgs:
    for r in by(c, "run"):
        s = r["store"]
        parts = [f"USER.md {len(s['USER.md'])} ký tự", f"MEMORY.md {len(s['MEMORY.md'])} ký tự"]
        if "mem0" in s:
            parts.append(f"mem0 {len(s['mem0'])} mục")
        if isinstance(s.get("supermemory"), dict) and "memories" in s["supermemory"]:
            sm = s["supermemory"]
            parts.append(f"supermemory {len(sm['memories'])} memory / {sm.get('documents')} document, "
                         f"dreaming {sm.get('dreaming_status')}")
        print(f"- {c} r{r['run']}: " + ", ".join(parts) + f"; rác: {', '.join(s['junk']) or 'không'}")
errs = [r for r in rows if r.get("phase") == "error"]
if errs:
    print("\nLỗi chạy: " + "; ".join(f"{r['cfg']} r{r['run']}: {r['error'][:120]}" for r in errs))
