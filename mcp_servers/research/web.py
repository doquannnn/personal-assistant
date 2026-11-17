"""The outside world for the research loop: SearXNG (+ Brave API), page fetching, the local model.

Everything a page says is untrusted data: fetch() refuses private addresses (a search result or a
redirect must not reach services inside the compose network), and the model calls here carry no
tools, so a page can at worst put wrong text into a fact, which loop.py then checks against the
passage it claims to come from.
"""
import html
import ipaddress
import json
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

SEARXNG = os.environ.get("PA_SEARXNG", "http://searxng:8080")
LLM = os.environ.get("PA_LLM", "http://127.0.0.1:8080")       # infra/llm-proxy.py
MODEL = os.environ.get("PA_LLM_MODEL", "local-model")
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
SEARCH_GAP = float(os.environ.get("PA_SEARCH_GAP", "1.5"))
BRAVE = "https://api.search.brave.com/res/v1/web/search"
BRAVE_KEY = os.environ.get("BRAVE_API_KEY", "")                # empty = SearXNG only
BRAVE_PAUSE = 600
MERGE = os.environ.get("PA_SEARCH", "fallback") == "merge"      # default: SearXNG only when Brave cannot answer
MAX_BYTES, FETCH_TIMEOUT, CACHE_TTL, CACHE_MAX = 3_000_000, 10, 86400, 200
_cache = {}  # url -> (time, page)
_parse_lock = threading.Lock()


class SearchUnavailable(Exception):
    """No results because the engines refused (rate limit, CAPTCHA), not because nothing exists."""


_search_lock, _last_search = threading.Lock(), [0.0]
_brave_off = [0.0]  # until when Brave is skipped (it answered 429 / quota used up)


def searxng(query, limit):
    url = f"{SEARXNG}/search?" + urllib.parse.urlencode({"q": query, "format": "json"})
    with urllib.request.urlopen(url, timeout=25) as r:
        data = json.load(r)
    results = [{"url": x["url"], "title": x.get("title") or x["url"]}
               for x in data.get("results", [])[:limit] if x.get("url")]
    down = data.get("unresponsive_engines") or []
    if down:
        print(f"searxng: {len(results)} results, unresponsive {down}", flush=True)
    if not results and down:
        raise SearchUnavailable("; ".join(f"{e[0]}: {e[1]}" for e in down))
    return results


def brave(query, limit):
    """Brave Search API (keyed, so not blocked by IP like the engines behind SearXNG)."""
    url = BRAVE + "?" + urllib.parse.urlencode({"q": query, "count": limit})
    req = urllib.request.Request(url, headers={"X-Subscription-Token": BRAVE_KEY, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        data = json.load(r)
    return [{"url": x["url"], "title": x.get("title") or x["url"]}
            for x in (data.get("web") or {}).get("results", [])[:limit] if x.get("url")]


def merge(first, second, limit):
    """Alternate the two lists (first, second, first...), one entry per url."""
    out, seen = [], set()
    for i in range(max(len(first), len(second))):
        for lst in (first, second):
            if i < len(lst) and lst[i]["url"] not in seen:
                seen.add(lst[i]["url"])
                out.append(lst[i])
    return out[:limit]


def search(query, limit=8):
    """Brave API when BRAVE_API_KEY is set; SearXNG when there is no key or Brave refuses (bad key,
    quota: then it is skipped for BRAVE_PAUSE seconds) or cannot be reached. PA_SEARCH=merge asks
    both every time and alternates the results, Brave first.
    One query at a time, SEARCH_GAP seconds apart: bursts get the engines to block SearXNG
    (and Brave's free plan allows one request a second). Raises SearchUnavailable only when
    every source refused."""
    with _search_lock:
        wait = SEARCH_GAP - (time.time() - _last_search[0])
        if wait > 0:
            time.sleep(wait)
        keyed, free, errors = [], [], []
        try:
            asked = bool(BRAVE_KEY) and time.time() >= _brave_off[0]
            if asked:
                try:
                    keyed = brave(query, limit)
                except urllib.error.HTTPError as e:
                    if e.code in (401, 403, 422, 429):  # bad key / quota: stop asking for a while
                        _brave_off[0] = time.time() + BRAVE_PAUSE
                    errors.append(f"brave: HTTP {e.code}")
                except (OSError, ValueError) as e:
                    errors.append(f"brave: {e}")
            if MERGE or not asked or errors:  # "fallback": SearXNG only when Brave could not answer
                try:
                    free = searxng(query, limit)
                except (SearchUnavailable, OSError, ValueError) as e:
                    errors.append(f"searxng: {e}")
        finally:
            _last_search[0] = time.time()
    if errors:
        print("search: " + " | ".join(errors), flush=True)
    results = merge(keyed, free, limit)
    if not results and errors:
        raise SearchUnavailable("; ".join(errors))
    return results


BRAVE_NEWS = "https://api.search.brave.com/res/v1/news/search"


def brave_news(query, limit):
    """Brave News API, last day only; page_age is UTC without a zone."""
    url = BRAVE_NEWS + "?" + urllib.parse.urlencode({"q": query, "count": limit, "freshness": "pd"})
    req = urllib.request.Request(url, headers={"X-Subscription-Token": BRAVE_KEY, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        data = json.load(r)
    return [{"url": x["url"], "title": html.unescape(x.get("title") or x["url"]),
             "desc": html.unescape(re.sub(r"<[^>]+>", "", x.get("description") or "")),
             "published": (x["page_age"] + "+00:00") if x.get("page_age") else None}
            for x in data.get("results", [])[:limit] if x.get("url", "").startswith("http")]


def searxng_news(query, limit):
    """SearXNG's news category (bing news, brave.news...), last day only."""
    params = {"q": query, "format": "json", "categories": "news", "time_range": "day"}
    with urllib.request.urlopen(f"{SEARXNG}/search?" + urllib.parse.urlencode(params), timeout=25) as r:
        data = json.load(r)
    results = [{"url": x["url"], "title": x.get("title") or x["url"], "desc": x.get("content") or "",
                "published": x.get("publishedDate")}
               for x in data.get("results", [])[:limit] if x.get("url", "").startswith("http")]
    down = data.get("unresponsive_engines") or []
    if not results and down:
        raise SearchUnavailable("; ".join(f"{e[0]}: {e[1]}" for e in down))
    return results


def news(query, limit=20):
    """Today's news articles: [{"url", "title", "desc", "published"}], published = date text or None.
    Brave News when BRAVE_API_KEY is set, SearXNG's news category when it is not or Brave refuses
    (same pause as search()). Paced like search(); raises SearchUnavailable when both refused."""
    with _search_lock:
        wait = SEARCH_GAP - (time.time() - _last_search[0])
        if wait > 0:
            time.sleep(wait)
        results, errors = [], []
        try:
            if BRAVE_KEY and time.time() >= _brave_off[0]:
                try:
                    results = brave_news(query, limit)
                except urllib.error.HTTPError as e:
                    if e.code in (401, 403, 422, 429):
                        _brave_off[0] = time.time() + BRAVE_PAUSE
                    errors.append(f"brave news: HTTP {e.code}")
                except (OSError, ValueError) as e:
                    errors.append(f"brave news: {e}")
            if not results:
                try:
                    results = searxng_news(query, limit)
                except (SearchUnavailable, OSError, ValueError) as e:
                    errors.append(f"searxng news: {e}")
        finally:
            _last_search[0] = time.time()
    if not results and errors:
        raise SearchUnavailable("; ".join(errors))
    return results


def feed(url):
    """An RSS feed -> [{"url", "title", "desc", "published"}], published = the pubDate text.
    Only for the fixed list of news sites in news.py (never a URL from a page or the user)."""
    import xml.etree.ElementTree as ET
    check_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/rss+xml,application/xml,*/*"})
    with _opener.open(req, timeout=FETCH_TIMEOUT) as r:
        raw = r.read(MAX_BYTES)
    items = []
    for it in ET.fromstring(raw).iter("item"):
        link = (it.findtext("link") or "").strip()
        title = " ".join(html.unescape(it.findtext("title") or "").split())
        if not link.startswith("http") or not title:
            continue
        desc = plain_text(html.unescape(it.findtext("description") or ""))
        items.append({"url": link, "title": title, "desc": " ".join(desc.split()),
                      "published": (it.findtext("pubDate") or "").strip() or None})
    return items


def public_host(host):
    """True only if every address the name resolves to is a public one."""
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global:
            return False
    return bool(infos)


def check_url(url):
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError(f"not an http(s) url: {url}")
    if not public_host(parts.hostname):
        raise ValueError(f"not a public address: {parts.hostname}")


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_Redirects)


def plain_text(markup):
    """Fallback when trafilatura finds no main content: drop scripts/styles/tags."""
    markup = re.sub(r"(?is)<(script|style|noscript|svg|head)\b.*?</\1>", " ", markup)
    markup = re.sub(r"(?i)<(br|/p|/div|/tr|/li|/h[1-6])\b[^>]*>", "\n", markup)
    text = html.unescape(re.sub(r"(?s)<[^>]+>", " ", markup))
    return "\n".join(" ".join(line.split()) for line in text.splitlines() if line.strip())


def fetch(url):
    """-> {"title", "text"} or None (not HTML, too little text). Raises on network / policy errors."""
    hit = _cache.get(url)
    if hit and time.time() - hit[0] < CACHE_TTL:
        return hit[1]
    check_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,*/*;q=0.5",
                                               "Accept-Language": "vi,en;q=0.8"})
    with _opener.open(req, timeout=FETCH_TIMEOUT) as r:
        ctype = r.headers.get("Content-Type", "")
        if "html" not in ctype and "text/plain" not in ctype:
            return None
        raw = r.read(MAX_BYTES)
        charset = r.headers.get_content_charset() or "utf-8"
    markup = raw.decode(charset, "replace")
    with _parse_lock:  # lxml under 8 fetch threads corrupts the heap and kills the process
        import trafilatura  # slow import (lxml): only when a page is really fetched
        text = trafilatura.extract(markup, url=url, include_tables=True, include_comments=False,
                                   favor_recall=True) or ""
    if len(text) < 400:  # spec sheets and JS-heavy pages: take what the raw HTML has
        text = max(text, plain_text(markup), key=len)
    m = re.search(r"(?is)<title[^>]*>(.*?)</title>", markup)
    page = {"title": " ".join(html.unescape(m.group(1)).split()) if m else url, "text": text}
    if len(_cache) >= CACHE_MAX:
        _cache.pop(min(_cache, key=lambda k: _cache[k][0]))
    _cache[url] = (time.time(), page)
    return page


def llm(system, user, schema, max_tokens=2000):
    """One constrained-JSON call, thinking off (reasoning_effort none = infra/llm-proxy.py)."""
    body = {"model": MODEL, "temperature": 0.1, "max_tokens": max_tokens, "reasoning_effort": "none",
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"type": "json_object", "schema": schema}}
    req = urllib.request.Request(f"{LLM}/v1/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        content = json.load(r)["choices"][0]["message"].get("content") or ""
    try:
        return json.loads(content)
    except ValueError:  # cut at max_tokens: keep the facts that were complete
        facts = []
        for m in re.finditer(r"\{[^{}]*\}", content):
            try:
                facts.append(json.loads(m.group(0)))
            except ValueError:
                pass
        print(f"llm: JSON cut at {len(content)} chars, salvaged {len(facts)} objects", flush=True)
        return {"facts": [f for f in facts if "value" in f], "queries": []}
