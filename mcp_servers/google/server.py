#!/usr/bin/env python3
"""MCP server "google": Gmail + Google Calendar for Hermes (Streamable HTTP on 127.0.0.1:8740/mcp).

Calls the Gmail / Calendar REST APIs directly with the user's OAuth refresh token. Google's own
hosted MCP servers need a Workspace Developer Preview enrollment and cannot send mail.

Env: PA_GOOGLE_HOST (127.0.0.1), PA_GOOGLE_PORT (8740), PA_GOOGLE_DIR (/data: credentials.json +
token.json, written by infra/google-auth.py), TZ (IANA name, e.g. Asia/Ho_Chi_Minh).
Runs inside the one MCP process (mcp_servers/main.py) next to "research" and "gtasks"; alone:
python server.py.
"""
import asyncio
import os

from google_api import AuthError, ApiError, Google
from google_client import DIR, TZ, client, log

HOST = os.environ.get("PA_GOOGLE_HOST", "127.0.0.1")
PORT = int(os.environ.get("PA_GOOGLE_PORT", "8740"))


async def run(name, fn, *args, **kw):
    log(f"{name} {args} {kw}")
    try:
        return await asyncio.to_thread(lambda: fn(client(), *args, **kw))
    except (AuthError, ApiError, ValueError) as e:
        log(f"  ! {e}")
        return f"Error: {e}"


def main():
    from mcp.server.mcpserver import MCPServer
    server = MCPServer("google", instructions=(
        "The user's own Gmail and Google Calendar. Times are local "
        f"({TZ}) unless they carry an offset; today is in the system prompt."))

    TIME = "Local time 'YYYY-MM-DD HH:MM', or 'YYYY-MM-DD' for an all-day event / whole day."

    @server.tool(description=(
        "List events on the user's Google Calendar between two times (inclusive). Returns one line per "
        f"event with its id (needed to update or delete). {TIME} query: optional words to match."))
    async def calendar_list_events(start: str, end: str, query: str | None = None) -> str:
        return await run("calendar_list_events", Google.list_events, start, end, query)

    @server.tool(description=f"Add an event to the user's Google Calendar. {TIME} end must be after start "
                             "(an all-day event on one day: end = the next day).")
    async def calendar_create_event(summary: str, start: str, end: str, description: str | None = None,
                                    location: str | None = None) -> str:
        return await run("calendar_create_event", Google.create_event, summary, start, end, description, location)

    @server.tool(description=("Change an event (only the fields given). event_id from calendar_list_events. "
                              "To move an event pass start only: end follows and the length stays the same. "
                              f"Pass end with start only when the user states a new end or length. {TIME}"))
    async def calendar_update_event(event_id: str, summary: str | None = None, start: str | None = None,
                                    end: str | None = None, description: str | None = None,
                                    location: str | None = None) -> str:
        return await run("calendar_update_event", Google.update_event, event_id, summary, start, end,
                         description, location)

    @server.tool(description="Delete an event. event_id from calendar_list_events or calendar_create_event.")
    async def calendar_delete_event(event_id: str) -> str:
        return await run("calendar_delete_event", Google.delete_event, event_id)

    @server.tool(description=(
        "Search the user's Gmail. query uses Gmail search syntax, e.g. 'newer_than:7d', "
        "'from:bank newer_than:30d', 'is:unread', 'subject:invoice'. Returns id, date, sender, subject and "
        "a short snippet per message (newest first); use gmail_read for the full text. limit: max 50."))
    async def gmail_search(query: str, limit: int = 25) -> str:
        return await run("gmail_search", Google.search_mail, query, limit)

    @server.tool(description="Read one email in full (headers + plain text). message_id from gmail_search.")
    async def gmail_read(message_id: str) -> str:
        return await run("gmail_read", Google.read_mail, message_id)

    @server.tool(description=(
        "Send an email from the user's Gmail. to: list of addresses; use 'me' for the user's own address "
        "(you do not need to know it; mail to 'me' goes out right away). Mail to anyone else needs the user's "
        "own reply: the first call returns NOT SENT and a 6-digit code; show the mail, ask the user to reply with "
        "the code, end your turn, and only after their message contains it call again with the same arguments "
        "and confirm_code. body: plain text."))
    async def gmail_send(to: list[str], subject: str, body: str, cc: list[str] | None = None,
                         confirm_code: str | None = None) -> str:
        return await run("gmail_send", Google.send_confirmed, to, subject, body, cc, confirm_code)

    @server.tool(description=("Save an email as a Gmail draft (not sent). to: addresses or 'me'; if the user gave "
                              "only a name, pass the name: the draft is saved and the user fills in the address. body = what the user "
                              "asked to write, in their words; do not turn it into a reply to another mail."))
    async def gmail_draft(subject: str, body: str, to: list[str] | None = None, cc: list[str] | None = None) -> str:
        return await run("gmail_draft", Google.draft_mail, to, subject, body, cc)

    log(f"google MCP on http://{HOST}:{PORT}/mcp (data {DIR}, tz {TZ})")
    server.run("streamable-http", host=HOST, port=PORT, stateless_http=True, json_response=True)


if __name__ == "__main__":
    main()
