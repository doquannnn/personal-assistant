#!/usr/bin/env python3
"""MCP server "research": web lookup tools for Hermes (Streamable HTTP on 127.0.0.1:8720/mcp).

    search_web(question)  the whole search -> read -> extract -> search-again loop (loop.py), or for
                          news questions a digest of the most-carried stories (news.py);
                          returns checked facts with sources, as a table when it fits
    read_page(url)        the readable text of one page the user pasted

Env: PA_RESEARCH_HOST (127.0.0.1), PA_RESEARCH_PORT (8720), PA_SEARXNG, PA_LLM (see web.py).
Runs inside the one MCP process (mcp_servers/main.py) next to "google" and "gtasks".
Try the loop without MCP:  python server.py "thông số oppo find x10"
"""
import asyncio
import datetime
import os
import sys
import threading

import loop
import news
import web

HOST = os.environ.get("PA_RESEARCH_HOST", "127.0.0.1")
PORT = int(os.environ.get("PA_RESEARCH_PORT", "8720"))
PAGE_CHARS = 12000
_one_at_a_time = threading.Lock()  # one GPU, one llama slot: lookups queue up


def log(msg):
    print(f"{datetime.datetime.now():%H:%M:%S} {msg}", flush=True)


def lookup(question):
    today = f"{datetime.date.today():%Y-%m-%d}"
    with _one_at_a_time:
        log(f"search_web: {question!r}")
        if news.is_news(question):  # headlines: many sites, one entry per event (news.py)
            return news.Digest(question, web.news, web.feed, web.llm, today=today, log=log).run()
        return loop.Research(question, web.search, web.fetch, web.llm, today=today, log=log).run()


def page(url):
    log(f"read_page: {url}")
    try:
        got = web.fetch(url)
    except Exception as e:  # noqa: BLE001 - the model gets the reason, not a stack trace
        return f"Could not read {url}: {e}"
    if not got or not got["text"].strip():
        return f"Could not read {url}: no readable text (not an HTML page, or it needs JavaScript)."
    text = got["text"]
    more = f"\n[cut: {len(text) - PAGE_CHARS} more characters]" if len(text) > PAGE_CHARS else ""
    return f"{got['title']}\n{url}\n\n{text[:PAGE_CHARS]}{more}"


def main():
    from mcp.server.mcpserver import MCPServer
    server = MCPServer("research", instructions="Web lookup: search_web for questions, read_page for a link.")

    @server.tool(description=(
        "Look something up on the web. Use it for anything that may have changed after your training "
        "(new products, specs, prices, news, schedules, software versions) or that you are not sure "
        "about. It searches, reads the pages and returns checked facts with sources (a ready table "
        "for comparisons). It can take a few minutes. question: one complete question that stands on "
        "its own (name the product or topic in full; mention a website if the user asked for one). "
        "News: when the user asks for news, headlines or what happened today (tin tức, bản tin, tin "
        "bóng đá...), start question with \"tin tức\" plus the topic, e.g. \"tin tức bóng đá hôm nay\": "
        "it then returns a digest of the day's most-covered stories from many news sites."))
    async def search_web(question: str) -> str:
        return await asyncio.to_thread(lookup, question)

    @server.tool(description="Read one web page the user gave a link to. Returns its readable text. url: the full link.")
    async def read_page(url: str) -> str:
        return await asyncio.to_thread(page, url)

    log(f"research MCP on http://{HOST}:{PORT}/mcp (searxng {web.SEARXNG}, llm {web.LLM})")
    server.run("streamable-http", host=HOST, port=PORT, stateless_http=True, json_response=True)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        print(lookup(" ".join(sys.argv[1:])))
    else:
        main()
