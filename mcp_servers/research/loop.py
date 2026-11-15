"""The research loop: search -> read -> extract facts -> still missing? search again.

Code owns the loop (budgets, stopping, dedup, grounding); the model only fills two JSON forms:
a plan (subjects x aspects + first queries) and, per round, the facts found in numbered passages.
Search, page fetching and the model are passed in, so the loop is testable offline (test_loop.py).

    search(query)            -> [{"url", "title"}]                     ranked
    fetch(url)               -> {"title", "text"} or None
    llm(system, user, schema)-> dict matching the JSON schema
"""
import re
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

import rank

MAX_ROUNDS, MAX_PAGES, MAX_SECONDS = 4, 16, 480
PAGES_PER_ROUND, PER_DOMAIN, PASSAGES, PER_PAGE = 5, 2, 14, 4
SAME_QUERY = 0.7
MAX_REPORT = 6000

# One fixed head for every call: llama-server keeps a single cache entry for the tool's prompts.
SYSTEM = (
    "You extract facts from web pages for a research tool. Use only the text you are given, never "
    "your own knowledge. Reply with JSON only."
)

PLAN_SCHEMA = {
    "type": "object", "required": ["subjects", "aspects", "keywords", "queries", "sites"],
    "properties": {
        "subjects": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 4},
        "aspects": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 8},
        "keywords": {"type": "array", "items": {"type": "string"}, "maxItems": 16},
        "queries": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 3},
        "sites": {"type": "array", "items": {"type": "string"}, "maxItems": 2},
    },
}


def facts_schema(cells):
    """At most ~2 facts per cell and short strings: at ~22 tokens/s a long list costs minutes."""
    return {
        "type": "object", "required": ["facts", "queries"],
        "properties": {
            "facts": {"type": "array", "maxItems": min(24, 2 * cells + 2), "items": {
                "type": "object", "required": ["subject", "aspect", "value", "source", "quote"],
                "properties": {"subject": {"type": "string", "maxLength": 60},
                               "aspect": {"type": "string", "maxLength": 60},
                               "value": {"type": "string", "maxLength": 160},
                               "source": {"type": "string", "maxLength": 4},
                               "quote": {"type": "string", "maxLength": 90}}}},
            "queries": {"type": "array", "items": {"type": "string", "maxLength": 90}, "maxItems": 3},
        },
    }


# Unfilled page templates ("$price.display.smart", "{{ price }}") are not values.
JUNK = re.compile(r"\$[a-z]+\.[a-z]|\{\{|\}\}|undefined|\bNaN\b")
# A question that only says "specs": the planner sometimes answers with that one word.
VAGUE = re.compile(r"^((technical |tech )?specs?|(technical )?specifications?|thong so( ky thuat)?|cau hinh|"
                   r"details?|thong tin|features?|tinh nang|so sanh|compar(e|ison)|vs|(su )?khac biet|differences?|"
                   r"overview|tong quan|answer)$")
SPEC_ASPECTS = ["màn hình", "chip", "camera", "pin", "sạc", "RAM / bộ nhớ", "hệ điều hành", "giá"]
SPEC_KEYWORDS = ["display", "screen", "chipset", "processor", "camera", "battery", "mAh", "charging",
                 "memory", "storage", "RAM", "OS", "price"]

PLAN_PROMPT = """Today is {today}. Plan a web lookup for this question:

{question}

- subjects: the things asked about, exact names (1 for a single product/topic; 2-4 when comparing).
- aspects: what must be answered for each subject, short labels in the question's language.
  Never a vague label like "specs": for the specs of a device list the concrete ones (display,
  chipset, camera, battery, charging, memory, OS, price). Only what the question asks for; 1 aspect
  for a simple question (a date, a price). A price quoted as buying and selling prices (gold,
  currency): two aspects, the buying price and the selling price.
- keywords: English and native words a page uses for those aspects (e.g. display, screen, battery,
  mAh, charging), for finding the right paragraphs.
- queries: up to 3 web search queries, mixing English and the question's language; add the year
  when the answer is recent.
- sites: domains the user asked to use as the source (e.g. "apple.com"), else []."""

FACTS_PROMPT = """Question: {question}

Fill these cells (subject / aspect). Still empty: {open}

Passages:
{passages}

List the facts in the passages that fill the cells: the best one or two per cell, empty cells first.
- subject and aspect: copied exactly from the cells above.
- value: the concrete figure or name (e.g. "6.3-inch OLED, 120Hz", "A19 Pro", "$799"), numbers and
  units exactly as written in the passage, with the words that say what each number is (buy / sell,
  from / to, which region or version). Not a description such as "longer battery life" or
  "improved camera"; if the passage has no concrete value for a cell, leave that cell out.
- source: the passage label, e.g. S3. quote: a short exact span of that passage holding the value.
- A passage about a different model or version is not a fact for this subject. Do not guess.
Then queries: up to 3 new web search queries for the cells still empty after this (else [])."""


def domain(url):
    host = urlsplit(url).hostname or ""
    return host[4:] if host.startswith("www.") else host


def _match(name, options):
    """The option the model meant: exact after folding, else the one sharing most words."""
    key = rank.squash(name)
    for o in options:
        if rank.squash(o) == key:
            return o
    best = max(options, key=lambda o: rank.similar(o, name), default=None)
    return best if best and rank.similar(best, name) >= 0.5 else None


def _site(query):
    return re.findall(r"site:(\S+)", query)


def _bare(query):
    return re.sub(r"site:\S+", "", query)


class Research:
    def __init__(self, question, search, fetch, llm, today="", clock=time.monotonic, log=print):
        self.q, self.search, self.fetch, self.llm = question, search, fetch, llm
        self.today, self.clock, self.log = today, clock, log
        self.subjects, self.aspects, self.sites, self.keywords = [question], ["answer"], [], []
        self.sources = []        # [{"url", "title", "domain"}] in order of first use -> [n]
        self.facts = []          # [{"subject", "aspect", "value", "src", "domain"}]
        self.asked, self.seen_urls, self.requeried = [], set(), set()
        self.pages = self.rounds = self.blocked = 0   # blocked: queries the search engines refused
        self.stopped = ""

    # ---- state ---------------------------------------------------------------------------
    def cells(self):
        return [(s, a) for s in self.subjects for a in self.aspects]

    def cell_facts(self, cell):
        return [f for f in self.facts if (f["subject"], f["aspect"]) == cell]

    def preferred(self, dom):
        return any(dom == s or dom.endswith("." + s) for s in self.sites)

    def status(self, cell):
        """'empty' | 'ok' | 'confirmed' (2+ domains agree, or the site the user asked for) |
        'conflict' (domains give different numbers)."""
        fs = self.cell_facts(cell)
        if not fs:
            return "empty"
        if any(self.preferred(f["domain"]) for f in fs):
            return "confirmed"
        by_dom = {}
        for f in fs:
            by_dom[f["domain"]] = by_dom.get(f["domain"], "") + " ; " + f["value"]
        vals = list(by_dom.values())
        pairs = [(a, b) for i, a in enumerate(vals) for b in vals[i + 1:]]
        if any(rank.numbers(a) & rank.numbers(b) for a, b in pairs):
            return "confirmed"
        return "conflict" if any(rank.disagree(a, b) for a, b in pairs) else "ok"

    def open_cells(self):
        return [c for c in self.cells() if self.status(c) == "empty"
                or (self.status(c) == "conflict" and c not in self.requeried)]

    # ---- steps ---------------------------------------------------------------------------
    def plan(self):
        p = self.llm(SYSTEM, PLAN_PROMPT.format(today=self.today, question=self.q), PLAN_SCHEMA)
        self.subjects = [s.strip() for s in p.get("subjects", []) if s.strip()][:4] or [self.q]
        self.aspects = [a.strip() for a in p.get("aspects", []) if a.strip()][:8] or ["answer"]
        self.keywords = [k for k in p.get("keywords", []) if isinstance(k, str)]
        named = [a for a in self.aspects if not VAGUE.match(rank.squash(a))]
        if len(named) < len(self.aspects):  # "specifications" is not a cell anyone can fill or check
            self.aspects = (SPEC_ASPECTS + [a for a in named if not _match(a, SPEC_ASPECTS)])[:10]
            self.keywords = self.keywords + SPEC_KEYWORDS
        self.sites = [domain("//" + s.strip().lower().split("//")[-1]) for s in p.get("sites", []) if s.strip()]
        queries = [q for q in p.get("queries", []) if q.strip()] or [self.q]
        if self.sites:  # the user named the source: look there first, once per subject
            queries = [f"{s} site:{self.sites[0]}" for s in self.subjects[:2]] + queries[:1]
        return queries

    def fresh(self, queries):
        out = []
        for q in queries:
            q = " ".join(q.split())
            if q and all(_site(q) != _site(old) or rank.similar(_bare(q), _bare(old)) < SAME_QUERY
                         for old in self.asked + out):
                out.append(q)
        return out[:3]

    def pick(self, result_lists):
        """Round-robin over the queries' result lists; the user's site first; cap per domain."""
        merged = [r for i in range(max(map(len, result_lists), default=0))
                  for lst in result_lists if i < len(lst) for r in [lst[i]]]
        merged.sort(key=lambda r: not self.preferred(domain(r["url"])))  # stable
        picked, per = [], {}
        for r in merged:
            url, dom = r["url"].split("#")[0], domain(r["url"])
            if url in self.seen_urls or per.get(dom, 0) >= PER_DOMAIN or not dom:
                continue
            self.seen_urls.add(url)
            per[dom] = per.get(dom, 0) + 1
            picked.append({**r, "url": url})
            if len(picked) >= min(PAGES_PER_ROUND, MAX_PAGES - self.pages):
                break
        return picked

    def select(self, docs):
        """Best passages over all pages for the open cells: every page gets its best one in."""
        want = " ".join([self.q, *self.keywords, *(f"{s} {a}" for s, a in self.open_cells())])
        pool = [(d, p) for d in docs for p in rank.passages(d["text"])]
        scores = rank.bm25(want, [p for _, p in pool])
        order = sorted(range(len(pool)), key=lambda i: -scores[i])
        chosen, per = [], {}
        for i in order:  # first pass: one per page
            url = pool[i][0]["url"]
            if url not in per and scores[i] > 0:
                per[url] = 1
                chosen.append(i)
        for i in order:
            if len(chosen) >= PASSAGES:
                break
            url = pool[i][0]["url"]
            if i not in chosen and per.get(url, 0) < PER_PAGE and scores[i] > 0:
                per[url] = per.get(url, 0) + 1
                chosen.append(i)
        return [pool[i] for i in sorted(chosen[:PASSAGES])]

    def extract(self, chosen):
        labels = {f"S{n}": dp for n, dp in enumerate(chosen, 1)}
        text = "\n\n".join(f"[{lab}] {d['title'][:80]} ({d['domain']})\n{p}" for lab, (d, p) in labels.items())
        open_ = "; ".join(f"{s} / {a}" for s, a in self.open_cells())
        cells = "; ".join(f"{s} / {a}" for s, a in self.cells())
        out = self.llm(SYSTEM, FACTS_PROMPT.format(question=f"{self.q}\nCells: {cells}", open=open_ or "none",
                                                   passages=text), facts_schema(len(self.cells())))
        kept = dropped = 0
        for f in out.get("facts", []):
            lab = re.sub(r"[^S0-9]", "", str(f.get("source", "")).upper())
            subject, aspect = _match(f.get("subject", ""), self.subjects), _match(f.get("aspect", ""), self.aspects)
            value = " ".join(str(f.get("value", "")).split())[:200]
            if lab not in labels or not subject or not aspect or not value or JUNK.search(value) \
                    or not rank.grounded(value, f.get("quote", ""), labels[lab][1]):
                dropped += 1
                continue
            doc = labels[lab][0]
            if not rank.names(subject, doc["title"] + "\n" + doc["text"]):
                dropped += 1  # the page never names this model: its figures belong to another one
                continue
            if any(x["subject"] == subject and x["aspect"] == aspect and x["domain"] == doc["domain"]
                   and rank.numbers(x["value"]) == rank.numbers(value) for x in self.facts):
                continue  # same site already said this
            src = next((i for i, s in enumerate(self.sources) if s["url"] == doc["url"]), None)
            if src is None:
                self.sources.append({"url": doc["url"], "title": doc["title"], "domain": doc["domain"]})
                src = len(self.sources) - 1
            self.facts.append({"subject": subject, "aspect": aspect, "value": value, "src": src,
                               "domain": doc["domain"]})
            kept += 1
        return kept, dropped, [q for q in out.get("queries", []) if isinstance(q, str)]

    def next_queries(self, suggested):
        """The model's suggestions, then code-made ones for conflicts and empty cells."""
        extra = []
        for cell in self.open_cells():
            if self.status(cell) == "conflict":
                self.requeried.add(cell)
                extra.insert(0, f"{cell[0]} {cell[1]} official")
            else:
                extra.append(f"{cell[0]} {cell[1]}")
        site = [f"{q} site:{self.sites[0]}" for q in extra[:2]] if self.sites else []
        return self.fresh(site + suggested + extra)

    # ---- the loop ------------------------------------------------------------------------
    def run(self):
        t0 = self.clock()
        queries = self.fresh(self.plan())
        self.log(f"plan: subjects={self.subjects} aspects={self.aspects} sites={self.sites}")
        idle = 0
        while True:
            if not queries:
                self.stopped = "no new queries"
                break
            if self.rounds >= MAX_ROUNDS or self.pages >= MAX_PAGES:
                self.stopped = "budget (rounds/pages)"
                break
            if self.clock() - t0 > MAX_SECONDS:
                self.stopped = "budget (time)"
                break
            self.rounds += 1
            self.asked += queries
            with ThreadPoolExecutor(8) as pool:
                results = list(pool.map(self._search, queries))
                picked = self.pick(results)
                docs = [d for d in pool.map(self._fetch, picked) if d]
            self.pages += len(picked)
            chosen = self.select(docs) if docs else []
            kept, dropped, suggested = self.extract(chosen) if chosen else (0, 0, [])
            self.log(f"round {self.rounds}: queries={queries} pages={len(docs)}/{len(picked)} "
                     f"passages={len(chosen)} facts +{kept} (dropped {dropped}) open={len(self.open_cells())}")
            if not self.open_cells():
                self.stopped = "all cells filled"
                break
            idle = 0 if kept else idle + 1
            if idle >= 2 or (idle and self.facts):
                self.stopped = "nothing new"
                break
            queries = self.next_queries(suggested)
        self.log(f"stop: {self.stopped} after {self.rounds} rounds, {self.pages} pages, "
                 f"{len(self.facts)} facts, {self.clock() - t0:.0f}s")
        return self.report()

    def _search(self, query):
        try:
            return [r for r in self.search(query) if r.get("url", "").startswith("http")]
        except Exception as e:  # noqa: BLE001 - one failed query must not end the lookup
            self.blocked += 1
            self.log(f"search failed: {query!r}: {e}")
            return []

    def _fetch(self, r):
        try:
            page = self.fetch(r["url"])
        except Exception as e:  # noqa: BLE001
            self.log(f"fetch failed: {r['url']}: {e}")
            return None
        if not page or len(page.get("text", "")) < 200:
            return None
        return {"url": r["url"], "domain": domain(r["url"]), "text": page["text"],
                "title": page.get("title") or r.get("title") or r["url"]}

    # ---- output --------------------------------------------------------------------------
    def best(self, cell):
        """(text for the cell, status): the user's site first, then values 2 sites agree on."""
        fs, st = self.cell_facts(cell), self.status(cell)
        if not fs:
            return "", st
        fs = sorted(fs, key=lambda f: (not self.preferred(f["domain"]), not rank.numbers(f["value"]),
                                       -sum(bool(rank.numbers(f["value"]) & rank.numbers(o["value"]))
                                            for o in fs if o["domain"] != f["domain"])))
        if st == "conflict":
            seen, parts = set(), []
            for f in fs:
                if f["domain"] not in seen and len(parts) < 3:
                    seen.add(f["domain"])
                    parts.append(f"{f['value']} [{f['src'] + 1}]")
            return " ≠ ".join(parts), st
        refs = sorted({f["src"] + 1 for f in fs if rank.numbers(f["value"]) & rank.numbers(fs[0]["value"])
                       or f is fs[0]})[:3]
        text = f"{fs[0]['value']} " + "".join(f"[{n}]" for n in refs)
        # One more value from another site when it adds figures the first one lacks (resolution next to size).
        extra = next((f for f in fs[1:] if f["domain"] != fs[0]["domain"]
                      and rank.numbers(f["value"]) - rank.numbers(fs[0]["value"])
                      and not rank.disagree(f["value"], fs[0]["value"])), None)
        return (f"{text}; {extra['value']} [{extra['src'] + 1}]" if extra else text), st

    def report(self):
        cells = {c: self.best(c) for c in self.cells()}
        out = [f"Web lookup for: {self.q}",
               f"({self.rounds} rounds, {self.pages} pages read; stopped: {self.stopped})", ""]
        if self.today:  # for "today" questions the answer should say which day the figures are from
            y, m, d = self.today.split("-")
            out[1] = f"Looked up on {d}/{m}/{y} " + out[1]
        if not self.facts and not self.pages and self.blocked:
            out += ["SEARCH UNAVAILABLE. The search engines refused the queries just now (rate limit), so "
                    "nothing could be looked up. Tell the user the web lookup failed and to try again in a "
                    "few minutes. Do not say the thing does not exist and do not answer from memory."]
            return "\n".join(out)
        if not self.facts:
            out += ["NOTHING FOUND. No page read gave a checkable answer. Tell the user it was not "
                    "found; do not answer from memory.",
                    "Queries tried: " + "; ".join(self.asked)]
            return "\n".join(out)
        esc = lambda s: s.replace("|", "/").replace("\n", " ")  # noqa: E731
        table = len(self.subjects) > 1 or len(self.aspects) > 1
        if table:
            head = ["Tiêu chí"] + self.subjects if len(self.subjects) > 1 else ["Tiêu chí", self.subjects[0]]
            out += ["| " + " | ".join(esc(h) for h in head) + " |", "|" + "---|" * len(head)]
            for a in self.aspects:
                row = [esc(cells[(s, a)][0]) or "chưa tìm thấy" for s in self.subjects]
                out.append("| " + " | ".join([esc(a)] + row) + " |")
        else:
            out.append(f"{self.subjects[0]}: {cells[self.cells()[0]][0]}")
        conflicts = [f"{s} / {a}: {txt}" for (s, a), (txt, st) in cells.items() if st == "conflict"]
        missing = [f"{s} / {a}" for (s, a), (_, st) in cells.items() if st == "empty"]
        single = [f"{s} / {a}" for (s, a), (_, st) in cells.items() if st == "ok"]
        if conflicts:
            out += ["", "SOURCES DISAGREE (say so, give both values):"] + [f"- {c}" for c in conflicts]
        if missing:
            out += ["", "NOT FOUND (say it was not found, do not fill in from memory): " + "; ".join(missing)]
        if single and len(single) < len(cells):
            out += ["", "Only one source for: " + "; ".join(single)]
        if self.sites and not any(self.preferred(s["domain"]) for s in self.sources):
            out += ["", f"Nothing usable was found on {', '.join(self.sites)}; other sites were used."]
        out += ["", "Sources:"] + [f"[{i}] {s['title'][:90]} - {s['url']}" for i, s in enumerate(self.sources, 1)]
        out += ["", ("The table above is ready to copy into the answer. " if table else "")
                + "Keep the [n] marks and end the answer with the list of sources you used, each with its link."]
        text = "\n".join(out)
        return text if len(text) <= MAX_REPORT else text[:MAX_REPORT] + "\n[cut]"
