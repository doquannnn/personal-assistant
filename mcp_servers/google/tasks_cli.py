#!/usr/bin/env python3
"""Print every Google Tasks list and open task as JSON, read THROUGH the running gtasks MCP server
(read-only tools), for bench/app_google_tasks_suite.py and for a look at what is there:

    ./dc exec -T mcp python /app/mcp_servers/google/tasks_cli.py            # everything
    ./dc exec -T mcp python /app/mcp_servers/google/tasks_cli.py --count    # {"lists": n, "tasks": n}

MCP_URL overrides http://127.0.0.1:$PA_GTASKS_PORT/mcp (8730). Stdlib only.
"""
import json
import os
import sys
import urllib.request

URL = os.environ.get("MCP_URL") or f"http://127.0.0.1:{os.environ.get('PA_GTASKS_PORT', '8730')}/mcp"


def call(name, **args):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}
    req = urllib.request.Request(URL, json.dumps(body).encode(), {
        "content-type": "application/json", "accept": "application/json, text/event-stream"})
    with urllib.request.urlopen(req, timeout=120) as r:
        res = json.loads(r.read())
    if "error" in res:
        sys.exit(f"{name}: {res['error']}")
    text = res["result"]["content"][0]["text"]
    if res["result"].get("isError"):
        sys.exit(f"{name}: {text}")
    return json.loads(text)


def main():
    out = []
    for l in call("find-tasklists"):
        tasks = call("find-tasks", tasklist=l["id"])["tasks"]
        out.append({"title": l["title"], "tasks": [
            {k: t[k] for k in ("id", "title", "due", "notes", "parentId") if k in t} for t in tasks]})
    if "--count" in sys.argv:
        print(json.dumps({"lists": len(out), "tasks": sum(len(l["tasks"]) for l in out)}))
    else:
        print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
