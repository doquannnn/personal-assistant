#!/usr/bin/env python3
"""MCP server "gtasks": Google Tasks lists + reminders for Hermes (Streamable HTTP, 127.0.0.1:8730/mcp).

The tools live in tasks.py; their definitions (names, descriptions, input schemas) are served
verbatim from tasks_tools.json, so this uses the low-level MCP server instead of MCPServer (which
would derive different schemas from Python signatures). Same Google login as Gmail + Calendar
(google_client.py). Not signed in / Tasks permission missing: the server keeps running and every
tool answers with what the user has to do.

Env: PA_GTASKS_HOST (127.0.0.1), PA_GTASKS_PORT (8730), PA_GOOGLE_DIR, TZ,
PA_GTASKS_MOCK=1 (fake Google Tasks in memory: fake_tasks.py; restart = empty).
Runs inside the one MCP process (mcp_servers/main.py); alone: python tasks_server.py.
"""
import asyncio
import json
import os

import tasks
from google_api import ApiError, AuthError, Google
from google_client import TZ, client, log

HOST = os.environ.get("PA_GTASKS_HOST", "127.0.0.1")
PORT = int(os.environ.get("PA_GTASKS_PORT", "8730"))
MOCK = os.environ.get("PA_GTASKS_MOCK") == "1"
NO_SCOPE = ("Google Tasks permission is missing from the saved Google login. Tell the user to run on the "
            "server machine: python3 infra/google-auth.py (and tick every permission).")

_mock = None


def google():
    global _mock
    if MOCK:
        if _mock is None:
            from fake_tasks import FakeTasks
            _mock = Google("mock", "mock", "mock", TZ, http=FakeTasks())
        return _mock
    g = client()
    scopes = getattr(g, "scopes", None)
    if scopes and tasks.SCOPE not in scopes:
        raise AuthError(NO_SCOPE)
    return g


def run_tool(name, args):
    """(text, is_error) of one tool call."""
    log(f"{name} {json.dumps(args, ensure_ascii=False)[:300]}")
    try:
        return json.dumps(tasks.call(google(), name, args), ensure_ascii=False, indent=2), False
    except (tasks.ToolError, ApiError, AuthError, ValueError, KeyError) as e:
        msg = f"missing argument {e}" if isinstance(e, KeyError) else str(e)
        log(f"  ! {msg}")
        return msg, True


def build():
    import mcp_types as types
    from mcp.server.lowlevel import Server

    tools = [types.Tool.model_validate(t) for t in tasks.TOOLS]

    async def list_tools(ctx, params):
        return types.ListToolsResult(tools=tools)

    async def call_tool(ctx, params):
        text, is_error = await asyncio.to_thread(run_tool, params.name, params.arguments or {})
        return types.CallToolResult(content=[types.TextContent(type="text", text=text)], is_error=is_error)

    return Server("gtasks", version="1.0.0", on_list_tools=list_tools, on_call_tool=call_tool,
                  instructions="The user's own Google Tasks: task lists, reminders, shopping lists.")


def main():
    import uvicorn
    app = build().streamable_http_app(json_response=True, stateless_http=True, host=HOST)
    log(f"gtasks MCP on http://{HOST}:{PORT}/mcp"
        + (" — MOCK Google Tasks API (in memory, not your account)" if MOCK else ""))
    uvicorn.Server(uvicorn.Config(app, host=HOST, port=PORT, log_level="warning")).run()


if __name__ == "__main__":
    main()
