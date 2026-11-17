#!/usr/bin/env python3
"""All MCP servers of the Personal Assistant in ONE process (compose service `mcp`):

    research  127.0.0.1:8720/mcp   web lookup loop            mcp_servers/research/server.py
    gtasks    127.0.0.1:8730/mcp   Google Tasks               mcp_servers/google/tasks_server.py
    google    127.0.0.1:8740/mcp   Gmail + Google Calendar    mcp_servers/google/server.py

Hermes still sees three servers on three ports (toolsets mcp-research / mcp-gtasks / mcp-google),
so nothing changes on its side; one container and one Python instead of three (two Python + Node).
Each server runs its own event loop in its own thread: a web lookup takes minutes and must not hold
up a Gmail or Tasks call. A server that stops takes the process down, so Docker restarts all three.

    python main.py                 all three
    python main.py research        only the named ones
"""
import importlib.util
import os
import pathlib
import sys
import threading

HERE = pathlib.Path(__file__).resolve().parent
SERVERS = {  # name -> file; the first one listed runs in the main thread
    "research": HERE / "research/server.py",
    "gtasks": HERE / "google/tasks_server.py",
    "google": HERE / "google/server.py",
}


def load(name):
    """Import a server file under its own module name (two of them are called server.py); their
    siblings (loop, web, google_api, tasks ...) are found through sys.path."""
    path = SERVERS[name]
    if str(path.parent) not in sys.path:
        sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location(f"pa_mcp_{name}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def guarded(name, serve):
    def run():
        try:
            serve()
            print(f"mcp: server {name} stopped", flush=True)
        except BaseException as e:  # noqa: BLE001 - whatever it is, do not keep running without this server
            print(f"mcp: server {name} failed: {e!r}", flush=True)
        os._exit(1)
    return run


def main():
    names = sys.argv[1:] or list(SERVERS)
    unknown = [n for n in names if n not in SERVERS]
    if unknown:
        sys.exit(f"unknown server {unknown}; have {list(SERVERS)}")
    mods = [(n, load(n)) for n in names]
    # The servers import these lazily inside main(); done from several threads at once that
    # deadlocks on Python's import locks (seen: _DeadlockError on mcp.server.lowlevel).
    import mcp.server.lowlevel, mcp.server.mcpserver, mcp_types, uvicorn  # noqa: E401,F401
    for n, m in mods[1:]:
        threading.Thread(target=guarded(n, m.main), name=n, daemon=True).start()
    guarded(*[(n, m.main) for n, m in mods[:1]][0])()


if __name__ == "__main__":
    main()
