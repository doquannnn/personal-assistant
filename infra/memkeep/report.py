#!/usr/bin/env python3
"""Chấm job dọn ký ức từ nhật ký thật. Chỉ in số đếm, không in nội dung ký ức.

    python3 infra/memkeep/report.py [~/.hermes/pa-memory] [--since <số ngày>]

Tiêu chí: docs/danh-gia-don-ky-uc.md.
"""
import argparse
import collections
import json
import os
import pathlib
import sqlite3
import time


def read_journal(path, since):
    out = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict) and e.get("t", 0) >= since:
            out.append(e)
    return out


def summarize(events, pending):
    """Số liệu theo tiêu chí, từ các dòng journal."""
    scans = [e for e in events if e["event"] == "scan"]
    decisions = collections.defaultdict(collections.Counter)
    for e in events:
        if e["event"] == "decision":
            decisions[e.get("type") or "?"][e["decision"]] += 1
    restored = collections.Counter(e.get("proposal_type") for e in events
                                   if e["event"] == "restore" and e.get("proposal"))
    by_type = {}
    for kind in sorted(set(decisions) | set(pending) | set(restored)):
        d = decisions[kind]
        decided = d["approve"] + d["dismiss"]
        by_type[kind] = {"duyệt": d["approve"], "bỏ_qua": d["dismiss"], "đã_cũ": d["stale"],
                         "đang_chờ": pending.get(kind, 0), "khôi_phục_sau_duyệt": restored[kind],
                         "tỷ_lệ_duyệt": round(d["approve"] / decided, 3) if decided else None}
    calls = sum(s.get("llm_calls", 0) for s in scans)
    ms = sum(s.get("llm_ms", 0) for s in scans)
    return {
        "số_lần_quét": len(scans),
        "đề_xuất_mỗi_lần_quét": round(sum(sum(s.get("proposals", {}).values()) for s in scans) / len(scans), 2) if scans else None,
        "giây_mỗi_lần_quét": round(sum(s.get("seconds", 0) for s in scans) / len(scans), 1) if scans else None,
        "token_mỗi_lần_quét": round(sum(s.get("prompt_tokens", 0) + s.get("completion_tokens", 0) for s in scans) / len(scans)) if scans else None,
        "lượt_llm": calls,
        "ms_trung_bình_mỗi_lượt_llm": round(ms / calls) if calls else None,
        "ms_lâu_nhất_một_lượt_llm": max((s.get("llm_ms_max", 0) for s in scans), default=None),
        "lỗi_llm": sum(s.get("errors", 0) for s in scans),
        "theo_loại": by_type,
        "khôi_phục_sau_duyệt": sum(restored.values()),
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("dir", nargs="?", default=os.path.expanduser("~/.hermes/pa-memory"))
    ap.add_argument("--since", type=float, default=3650, help="số ngày gần đây (mặc định: tất cả)")
    a = ap.parse_args()
    d = pathlib.Path(a.dir)
    pending = {}
    if (d / "memkeep.db").exists():
        db = sqlite3.connect(f"file:{d / 'memkeep.db'}?mode=ro", uri=True)
        pending = dict(db.execute("SELECT type, COUNT(*) FROM proposals WHERE state='pending' GROUP BY type").fetchall())
    events = read_journal(d / "journal.jsonl", time.time() - a.since * 86400)
    print(json.dumps(summarize(events, pending), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
