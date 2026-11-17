"""News digest: "tin tức / bản tin / headlines hôm nay" -> the 6-8 most-carried stories, one per event.

The fact loop (loop.py) fills subject x aspect cells and stops once a cell has a value, so a news
question became one cell and came back with 2 stories. Here code collects headlines from many news
sites (RSS feeds of Vietnamese outlets + SearXNG's news category), merges the ones about the same
event (TF-IDF over title word pairs) and ranks events by how many sites carry them (the stand-in for
"most read": no site publishes view counts). The model only picks and merges: it gets the numbered
candidate events and returns lists of numbers, so it cannot invent a story or a figure. A second
round searches the chosen single-source stories by title to find the other sites that carry them.

    news(query)  -> [{"url", "title", "desc", "published"}]    (web.news)
    feed(url)    -> same, from one RSS feed                    (web.feed)
    llm(system, user, schema) -> dict
"""
import datetime
import email.utils
import math
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import rank
from loop import SYSTEM, domain

# General Vietnamese news, (url, tag). Checked 2026-11-17: these answer with today's items; znews,
# baochinhphu, vov, the other sites' "xem nhiều" / "nổi bật" feeds (404), tienphong, laodong,
# vietnamplus, nhandan (empty), nld (stale) and 24h (403) do not.
# "popular" = the site's most-read list (it also holds years-old items: the date filter drops them),
# "featured" = the editors' front-page list.
FEEDS = [
    ("https://vnexpress.net/rss/tin-xem-nhieu.rss", "popular"),
    ("https://vnexpress.net/rss/tin-noi-bat.rss", "featured"),
    ("https://vnexpress.net/rss/tin-moi-nhat.rss", None),
    ("https://tuoitre.vn/rss/tin-moi-nhat.rss", None),
    ("https://thanhnien.vn/rss/home.rss", None),
    ("https://dantri.com.vn/rss/home.rss", None),
    ("https://vtv.vn/rss/home.rss", None),
    ("https://vietnamnet.vn/tin-tuc-24h.rss", None),
    ("https://soha.vn/rss/home.rss", None),
]
TAG_SCORE = {"popular": 3, "featured": 2}
# "(Dân trí) - ", "VTV.vn - ", "TPO - " at the start of a lead; zero-width characters.
BYLINE = re.compile(r"^\s*(\([^)]{2,25}\)|[\w.]{2,15}(\.vn|\.net|\.com)?)\s*[-–—:]\s+")
INVISIBLE = re.compile("[​-‏⁠﻿]")
MAX_AGE = 30 * 3600          # older items are yesterday's news
VN = datetime.timezone(datetime.timedelta(hours=7))
SAME_EVENT = 0.4             # cosine of word pairs above which two headlines are one event (0.3 merged
                             # "X giữ chức Bí thư Đảng ủy" with "Y giữ chức Bí thư Đảng ủy")
# The day in an article URL: dantri ...-20261117102246244.htm, tuoitre/vtv -100261117..., thanhnien
# -185261117... Feeds re-date old evergreen pieces; the URL keeps the real day.
SAME_GROUP = 0.45            # the same test between two groups (centroids)
NEAR = 0.4                   # two chosen stories this close are one happening: keep the bigger one
                             # (0.3 dropped every "Nhận định X vs Y hôm nay" of a football digest)
URL_DAY = re.compile(r"-(?:(20\d\d)|1\d\d(\d\d))(\d\d)(\d\d)\d{6,}\.html?$")
CANDIDATES, WANT, MIN_STORIES = 24, 8, 6
CHECK_QUERIES = 4            # round 2: searches for chosen stories only one site carries
PER_STORY_SOURCES = 2        # more only lengthens the answer the chat model writes out
MAX_REPORT = 6000

NEWS = re.compile(r"\b(tin tuc|ban tin|thoi su|tieu diem|tin nong|diem tin|diem bao|tin moi|tin chinh|"
                  r"tin hot|headlines?|news)\b"
                  # "tin bóng đá hôm nay", "tin công nghệ mới nhất" (not "thông tin ...")
                  r"|(?<!thong )\btin\b.{0,40}\b(hom nay|moi nhat|trong ngay|sang nay|toi nay|24h)\b")
# Function words and news filler: sharing them does not make two headlines one happening.
STOP = set("""va voi cua la cho trong tai o tu den khi sau truoc nhu nhung cac mot hai ba bi duoc da dang
se van con chi cung rat nhieu it hon nhat moi cu nay do kia ay gi nao sao the thi ma neu vi nen nhung de
co khong chua phai lam ra vao len xuong di den ve lai nua roi luc ngay gio thang nam tuan sang chieu toi
dem ong ba anh chi em nguoi nha viec van su lan con vs voi theo qua giua ngoai dau cuoi gan xa tren duoi
gioi the moi""".split())
# Words that say "news, today, Vietnam" and nothing about a topic.
GENERIC = set("""tim kiem ve cho toi biet xem doc la gi co cac nhung mot tong hop cap nhat moi nhat
ban tin tuc thoi su tieu diem nong hot diem bao chinh noi bat headline headlines news latest top today
breaking the of in on about hom nay ngay sang trua chieu toi qua tuan viet nam vietnam vn trong nuoc
24h""".split())

# Daily service listings, not news: dropped unless the question asks for them ("tin xổ số hôm nay").
ROUTINE = re.compile(r"\b(xo so|xs(mb|mn|mt|kt)|ket qua xs|vietlott|tu vi|cung hoang dao|horoscope|lich am|"
                     r"lich cat dien|lich cup dien|du bao thoi tiet|thoi tiet (hom nay|ngay mai)|"
                     r"gia (ca phe|tieu|heo hoi|lua|thep|sau rieng) hom nay|"
                     # match listings, not a match: "Lịch thi đấu bóng đá hôm nay 17/11", "Kết quả bóng
                     # đá, tỷ số trực tuyến hôm nay"
                     r"lich thi dau bong da( moi nhat)? hom nay|ket qua bong da( ty so bong da truc tuyen)? hom nay|"
                     r"ty so (bong da )?truc tuyen|(lich thi dau va )?truc tiep bong da( viet nam)? hom nay|"
                     r"lich phat song)\b")
# Advertorial wording (brand stories, product launches): such a story only stays a candidate when
# 3+ sites carry it. "giải pháp" alone is not here: "giải pháp chống ngập" is news.
PROMO = re.compile(r"\b(uu dai|khuyen mai|giam gia|qua tang|dau an|hanh trinh phat trien|dong hanh cung|"
                   r"lan toa|nang tam|kien tao|but pha|toi uu|trai nghiem|nha ban hang|nha ban|"
                   r"khach hang|thuong hieu|ra mat san pham|san sang cho giai doan)\b")
# Capitalised words that are offices, not names: "Tổng Bí thư, Chủ tịch nước Tô Lâm" names only Tô Lâm.
ROLE = set("""tong bi thu chu tich nuoc thu tuong pho bo truong quoc hoi dang uy ban nhan dan thanh pho tinh
so giam doc cong an toa an vien kiem sat ngan hang nha nuoc chinh phu trung uong dai su tuyen doi clb fc
hlv tp""".split())

PICK_PROMPT = """Today is {today}. The user asked: {question}

Candidate news stories from {sites} news sites, numbered. "sites" = how many sites carry the story
(more sites = more read); "most-read" = on a site's most-read list; "featured" = on a front page's
featured list.

{candidates}

Choose the {want} stories the user most wants: the most important and most-read news for the
question, preferring stories carried by more sites, most-read and featured ones, with a mix of topics.
- ids: their numbers, most important first, each number once.
- Never two numbers about the same happening, also not from different angles (preview, schedule,
  live, result, reaction to one match or one meeting): take the one more sites carry.
- Skip ads, product promotions, recipes, horoscopes and celebrity gossip unless many sites carry it.
- Only stories that answer the question{topic}."""

DEDUPE_PROMPT = """These news headlines were chosen for a digest of "{question}". Find the ones about
the same happening: the same match, the same meeting, visit or trip, the same incident or
announcement, also when one is a preview, schedule, live report, result or reaction to it. Different
happenings that only share a person, a country or a topic are not the same.

{lines}

groups: lists of two or more numbers about one happening (a headline that matches no other is not
listed); [] when all are different."""

DEDUPE_SCHEMA = {
    "type": "object", "required": ["groups"],
    "properties": {"groups": {"type": "array", "maxItems": 4, "items": {
        "type": "array", "items": {"type": "integer"}, "minItems": 2, "maxItems": WANT}}},
}

PICK_SCHEMA = {
    "type": "object", "required": ["ids"],
    "properties": {"ids": {"type": "array", "items": {"type": "integer"}, "minItems": 1, "maxItems": WANT}},
}


def is_news(question):
    return bool(NEWS.search(rank.fold(question)))


def topic_words(question):
    """What the news should be about, beyond "news today in Vietnam", as written (with diacritics,
    for the search queries): [] = general news."""
    out = []
    for word in re.findall(r"[^\W_]+", question):
        key = rank.squash(word)
        if key and key not in GENERIC and not key.isdigit():
            out.append(word)
    return out


def parse_date(text):
    """Feed / SearXNG date text -> epoch seconds, or None. Handles RFC 822 (also 2-digit years and
    '+07'), ISO 8601 and tuoitre's '11/17/2026 11:13:00 AM' (Vietnam time)."""
    if not text:
        return None
    text = " ".join(str(text).replace(" ", " ").split())
    try:
        return email.utils.parsedate_to_datetime(re.sub(r"([+-]\d\d)$", r"\g<1>00", text)).timestamp()
    except (TypeError, ValueError, IndexError):
        pass
    try:
        d = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
        return (d if d.tzinfo else d.replace(tzinfo=datetime.timezone.utc)).timestamp()
    except ValueError:
        pass
    try:
        d = datetime.datetime.strptime(text, "%m/%d/%Y %I:%M:%S %p")
        return d.replace(tzinfo=VN).timestamp()
    except ValueError:
        return None


def url_day(url):
    m = URL_DAY.search(url)
    if not m:
        return None
    try:
        return datetime.date(int(m.group(1) or "20" + m.group(2)), int(m.group(3)), int(m.group(4)))
    except ValueError:
        return None


SITE_TAIL = re.compile(r"\s+([|\-–—])\s+([^|\-–—]{2,40})$")


def clean_title(title, dom):
    """Drop the site name search results append: "... | Znews.vn", "... - Việt Giải Trí"."""
    title = INVISIBLE.sub("", title).strip()
    site = dom.replace(".", "")
    for _ in range(2):
        m = SITE_TAIL.search(title)
        tail = "".join(rank.tokens(m.group(2))) if m else ""
        if not m or not (m.group(1) == "|" or (len(tail) >= 4 and tail in site)):
            break
        title = title[:m.start()].rstrip()
    return title


def first_sentence(text, limit=220):
    text = " ".join(text.split())
    m = re.match(r"(.{40,}?[.!?…])(\s|$)", text)
    text = m.group(1) if m else text
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def pairs(text):
    """Word pairs of a headline: Vietnamese words are syllables, pairs are closer to real words."""
    # No numbers: "17/11" and "2026" are in every headline of the day.
    t = [w for w in rank.tokens(text) if w not in {"va", "cua", "la", "voi", "cho", "trong", "tai", "o"}
         and not w.isdigit()]
    return [f"{a} {b}" for a, b in zip(t, t[1:])] or t


def names(title):
    """Proper names in a headline (folded): capitalised words that are not the first word of a clause
    and not an office ("Tổng Bí thư", "Chủ tịch nước")."""
    out = set()
    for clause in re.split(r"[:.;!?\-–—|\"“”'‘’]", title):
        words = re.findall(r"[^\W\d_]+", clause)
        for w in words[1:]:
            key = rank.fold(w)
            if w[0].isupper() and key not in ROLE and len(key) > 1:
                out.add(key)
    return out


def clash(a, b):
    """Two headlines about different happenings of one person: each names someone or somewhere the
    other never mentions ("đón Tổng thống Chile" vs "gặp Tập Cận Bình tại Thâm Quyến", both "Tô Lâm").
    A match preview and its result do not clash: the preview's names are all in the result."""
    ta = set(rank.tokens(a["title"] + " " + a.get("desc", "")))
    tb = set(rank.tokens(b["title"] + " " + b.get("desc", "")))
    return bool(names(a["title"]) - tb) and bool(names(b["title"]) - ta)


def promo(event):
    return any(PROMO.search(rank.fold(i["title"] + " " + first_sentence(i.get("desc") or "", 160)))
               for i in event)


class Digest:
    def __init__(self, question, news, feed, llm, today="", now=time.time, clock=time.monotonic, log=print,
                 feeds=FEEDS):
        self.q, self.news, self.feed, self.llm = question, news, feed, llm
        self.today, self.now, self.clock, self.log, self.feeds = today, now, clock, log, feeds
        self.topic = topic_words(question)
        self.wants_routine = bool(ROUTINE.search(rank.squash(question)) or re.search(
            r"\b(xo so|tu vi|thoi tiet|gia vang|gia xang)\b", rank.fold(question)))
        self.items = []          # [{"url", "title", "desc", "published", "domain", "tag", "via"}]
        self.blocked = 0
        self.stopped = ""

    # ---- collect --------------------------------------------------------------------------
    def queries(self):
        day = ""
        if self.today:
            y, m, d = self.today.split("-")
            day = f"{int(d)}/{int(m)}"
        if self.topic:
            topic = " ".join(self.topic)
            return [self.q, f"{topic} {day}".strip(), f"tin {topic} mới nhất"]
        return [self.q, f"tin tức nổi bật hôm nay {day}".strip(), f"thời sự {day}".strip()]

    def _news(self, query):
        try:
            return [{**r, "via": "search", "tag": None} for r in self.news(query)]
        except Exception as e:  # noqa: BLE001 - one refused query must not end the digest
            self.blocked += 1
            self.log(f"news search failed: {query!r}: {e}")
            return []

    def _feed(self, src):
        url, tag = src
        try:
            return [{**r, "via": "feed", "tag": tag} for r in self.feed(url)]
        except Exception as e:  # noqa: BLE001
            self.log(f"feed failed: {url}: {e}")
            return []

    def relevant(self, item):
        """Topic news: a feed item needs every topic word in its title or lead (the search already
        matched the topic; general news: everything)."""
        if not self.topic or item.get("via") != "feed":
            return True
        return self.on_topic(item)

    def on_topic(self, item):
        have = set(rank.tokens(item["title"] + " " + item["desc"]))
        return all(rank.squash(w) in have for w in self.topic)

    def add(self, found):
        seen = {i["url"] for i in self.items}
        now = self.now()
        for r in found:
            url = r["url"].split("#")[0]
            when, day = parse_date(r.get("published")), url_day(url)
            if url in seen or (when is not None and not (now - MAX_AGE <= when <= now + 3600)):
                continue
            if day and day < datetime.datetime.fromtimestamp(now - MAX_AGE, VN).date():
                continue  # an old piece the feed lists again
            if not self.relevant(r) or (ROUTINE.search(rank.squash(r["title"])) and not self.wants_routine):
                continue
            seen.add(url)
            self.items.append({**r, "url": url, "domain": domain(url), "published": when,
                               "title": clean_title(r["title"], domain(url)),
                               "desc": BYLINE.sub("", INVISIBLE.sub("", r.get("desc") or "")).strip()})

    def collect(self):
        with ThreadPoolExecutor(8) as pool:
            got = list(pool.map(self._feed, self.feeds))
            got += list(pool.map(self._news, self.queries()))  # web.news paces itself
        for g in got:
            self.add(g)

    # ---- group ----------------------------------------------------------------------------
    def group(self):
        """Headlines -> events. Greedy: each headline joins the most similar event (cosine of
        TF-IDF word pairs over title + first sentence of the lead) or starts a new one."""
        docs = [Counter(pairs(i["title"]) + pairs(first_sentence(i["desc"], 160))) for i in self.items]
        df = Counter(p for d in docs for p in d)
        n = len(docs)
        vecs = []
        for d in docs:
            v = {p: c * math.log(1 + n / df[p]) for p, c in d.items()}
            norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
            vecs.append({p: x / norm for p, x in v.items()})
        order = sorted(range(n), key=lambda i: (-TAG_SCORE.get(self.items[i]["tag"], 0), self.items[i]["via"] != "feed"))
        events = []  # [{"members": [i], "vec": centroid}]
        for i in order:
            best, score = None, SAME_EVENT
            for e in events:
                s = sum(x * e["vec"].get(p, 0.0) for p, x in vecs[i].items())
                if s >= score and not clash(self.items[i], self.items[e["members"][0]]):
                    best, score = e, s
            if best is None:
                events.append({"members": [i], "vec": dict(vecs[i])})
            else:
                best["members"].append(i)
                for p, x in vecs[i].items():
                    best["vec"][p] = best["vec"].get(p, 0.0) + x
                norm = math.sqrt(sum(x * x for x in best["vec"].values())) or 1.0
                best["vec"] = {p: x / norm for p, x in best["vec"].items()}
        # Pass 2: the greedy pass depends on order and splits big stories ("APEC" in 3 groups of 2):
        # merge groups whose centroids are as similar as two headlines of one event.
        merged = True
        while merged:
            merged = False
            for a in range(len(events)):
                for b in range(a + 1, len(events)):
                    ea, eb = events[a], events[b]
                    if (sum(x * eb["vec"].get(p, 0.0) for p, x in ea["vec"].items()) >= SAME_GROUP
                            and not clash(self.items[ea["members"][0]], self.items[eb["members"][0]])):
                        ea["members"] += eb["members"]
                        v = {p: ea["vec"].get(p, 0.0) + eb["vec"].get(p, 0.0) for p in ea["vec"].keys() | eb["vec"].keys()}
                        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
                        ea["vec"] = {p: x / norm for p, x in v.items()}
                        del events[b]
                        merged = True
                        break
                if merged:
                    break
        out = [[self.items[i] for i in e["members"]] for e in events]
        self.vecs = {id(lst): e["vec"] for lst, e in zip(out, events)}
        return out

    def words(self, event):
        """Words that can tie two headlines to one happening: names, places, objects (not the
        question's topic, numbers or function words). Not "the corpus' most frequent words": in a
        football digest that dropped "Kyrgyzstan", the very word that ties a match's stories."""
        top = self.lead(event)
        skip = (GENERIC - {"vietnam"}) | STOP | {rank.squash(w) for w in self.topic}
        text = rank.squash(top["title"] + " " + first_sentence(top["desc"], 160)).replace("viet nam", "vietnam")
        return {w for w in text.split() if len(w) > 1 and not w.isdigit() and w not in skip}

    def related(self, a, b):
        return len(self.words(a) & self.words(b)) >= 2 and not clash(self.lead(a), self.lead(b))

    def near(self, a, b):
        va, vb = self.vecs.get(id(a), {}), self.vecs.get(id(b), {})
        return sum(x * vb.get(p, 0.0) for p, x in va.items()) >= NEAR and not clash(self.lead(a), self.lead(b))

    @staticmethod
    def sites(event):
        return len({i["domain"] for i in event})

    def score(self, event):
        newest = max((i["published"] or 0 for i in event), default=0)
        return (3 * self.sites(event) + max(TAG_SCORE.get(i["tag"], 0) for i in event)
                + any(i["via"] == "search" for i in event) + (newest > self.now() - 12 * 3600))

    @staticmethod
    def lead(event):
        """The headline to show: from the story that absorbed its twins ("core"), then a most-read /
        featured one, then one with a lead, then the shortest."""
        return min(event, key=lambda i: (not i.get("core", True), -TAG_SCORE.get(i["tag"], 0), not i["desc"],
                                         len(i["title"])))

    def line(self, n, e):
        top = self.lead(e)
        tags = {i["tag"] for i in e}
        flag = ", most-read" if "popular" in tags else ", featured" if "featured" in tags else ""
        k = self.sites(e)
        return (f"[{n}] ({k} site{'s' if k > 1 else ''}{flag}) {top['title'][:140]}"
                + (f" — {first_sentence(top['desc'], 160)}" if top["desc"] else ""))

    def dedupe(self, chosen):
        """Ask which chosen stories are one happening seen from different angles (a match's preview,
        schedule and result share few words, so the word test in group() misses them); each group
        becomes its biggest story, with the others' sites added."""
        if len(chosen) < 2:
            return chosen
        lines = "\n".join(self.line(n, e) for n, e in enumerate(chosen, 1))
        try:
            out = self.llm(SYSTEM, DEDUPE_PROMPT.format(question=self.q, lines=lines), DEDUPE_SCHEMA)
        except Exception as e:  # noqa: BLE001 - keep the stories as they are
            self.log(f"dedupe failed: {e}")
            return chosen
        groups = out.get("groups", []) if isinstance(out, dict) else []
        self.log(f"dedupe: {groups}")
        result, gone = list(chosen), set()
        for g in groups:
            idx = sorted({i - 1 for i in g if isinstance(i, int) and 1 <= i <= len(chosen)} - gone)
            if len(idx) < 2:
                continue
            keep = max(idx, key=lambda k: (self.sites(chosen[k]), -k))
            idx = [k for k in idx if k == keep or self.related(chosen[keep], chosen[k])]
            if len(idx) < 2:
                continue  # the model grouped stories that share no name or place: not one happening
            merged = []
            for k in [keep] + [k for k in idx if k != keep]:
                for item in chosen[k]:
                    item["core"] = k == keep
                    merged.append(item)
            vec = {}
            for k in idx:
                for p, x in self.vecs.get(id(chosen[k]), {}).items():
                    vec[p] = vec.get(p, 0.0) + x
            self.vecs[id(merged)] = vec
            result[idx[0]] = merged          # in the place of the first (most important) one
            gone.update(k for k in idx if k != idx[0])
        return [e for k, e in enumerate(result) if k not in gone]

    # ---- choose ---------------------------------------------------------------------------
    def choose(self, events):
        ads = [e for e in events if self.sites(e) < 3 and promo(e)]
        if ads:
            self.log(f"skip {len(ads)} advertorial-looking stories: {[self.lead(e)['title'][:60] for e in ads]}")
        skip = {id(e) for e in ads}
        cands = sorted((e for e in events if id(e) not in skip), key=lambda e: -self.score(e))[:CANDIDATES]
        lines = [self.line(n, e) for n, e in enumerate(cands, 1)]
        topic = f" (about: {' '.join(self.topic)})" if self.topic else ""
        all_sites = len({i["domain"] for i in self.items})
        try:
            out = self.llm(SYSTEM, PICK_PROMPT.format(today=self.today, question=self.q, sites=all_sites,
                                                      candidates="\n".join(lines), want=WANT, topic=topic),
                           PICK_SCHEMA)
        except Exception as e:  # noqa: BLE001 - the ranking alone still gives a digest
            self.log(f"pick failed: {e}")
            out = {}
        ids = out.get("ids", []) if isinstance(out, dict) else []
        self.log(f"pick: {ids}")
        chosen, twins = [], 0

        def take(e):
            nonlocal twins
            twin = next((k for k, c in enumerate(chosen) if c is e or self.near(c, e)), None)
            if twin is None:
                chosen.append(e)
            elif chosen[twin] is not e:
                twins += 1
                if self.sites(e) > self.sites(chosen[twin]):
                    chosen[twin] = e
        for i in ids:
            if isinstance(i, int) and 1 <= i <= len(cands) and len(chosen) < WANT:
                take(cands[i - 1])
        picked_by_model = len(chosen)
        absorbed = {id(i) for e in chosen for i in e}
        for rnd, check in enumerate((True, True, False)):  # dedupe, top up to 8, dedupe the new ones,
            if check:                                         # last top-up (to 6) unchecked
                chosen = self.dedupe(chosen)
                absorbed = {id(i) for e in chosen for i in e}
            if len(chosen) >= (WANT if rnd == 0 else MIN_STORIES):
                break
            for e in cands:  # too few: top up with the best-ranked ones left
                if len(chosen) >= (WANT if check else MIN_STORIES):
                    break
                if check and self.topic and not any(self.on_topic(i) for i in e):
                    continue  # the model skipped it, and nothing says it is about the topic; the last
                    # top-up (still under 6) takes it anyway: the topic search found it ("Đức vùi dập
                    # Hà Lan" never says "bóng đá")
                if not any(id(i) in absorbed for i in e):
                    take(e)
        self.log(f"choose: {len(cands)} candidates, model picked {picked_by_model}, {twins} near twins "
                 f"dropped, kept {len(chosen)}")
        return chosen[:WANT]

    def confirm(self, chosen):
        """Round 2: a story only one site carries -> search its title; results about the same
        event (same similarity test as group()) join it as more sites."""
        lonely = [e for e in chosen if self.sites(e) < 2][:CHECK_QUERIES]
        if not lonely:
            return 0
        found = 0
        for e in lonely:
            top = self.lead(e)
            results = self._news(top["title"][:120])
            known = {i["url"] for i in self.items}
            want = Counter(pairs(top["title"]))
            for r in results:
                url = r["url"].split("#")[0]
                if url in known or domain(url) in {i["domain"] for i in e}:
                    continue
                got = Counter(pairs(r["title"]))
                shared = sum((want & got).values())
                if shared / math.sqrt(sum(want.values()) * sum(got.values()) or 1) >= 0.4:
                    item = {**r, "url": url, "domain": domain(url), "published": parse_date(r.get("published")),
                            "title": clean_title(r["title"], domain(url)),
                            "desc": BYLINE.sub("", INVISIBLE.sub("", r.get("desc") or "")).strip()}
                    self.items.append(item)
                    e.append(item)
                    found += 1
        return found

    # ---- run ------------------------------------------------------------------------------
    def run(self):
        t0 = self.clock()
        self.collect()
        events = self.group()
        self.log(f"round 1: {len(self.items)} headlines from {len({i['domain'] for i in self.items})} sites "
                 f"-> {len(events)} events")
        if not events:
            self.stopped = "nothing found"
            return self.report([])
        chosen = self.choose(events)
        extra = self.confirm(chosen)
        self.log(f"round 2: +{extra} sites for single-source stories")
        chosen.sort(key=lambda e: -self.sites(e))  # stable: the model's order among equals
        self.stopped = "digest ready"
        self.log(f"stop: {len(chosen)} stories, {self.clock() - t0:.0f}s")
        return self.report(chosen)

    def report(self, chosen):
        head = f"News digest for: {self.q}"
        if self.today:
            y, m, d = self.today.split("-")
            head += f"\nLooked up on {d}/{m}/{y}"
        n_sites = len({i["domain"] for i in self.items})
        head += f" ({len(self.items)} headlines from {n_sites} news sites)"
        if not chosen:
            if self.blocked and not self.items:
                return (head + "\n\nSEARCH UNAVAILABLE. The news search refused the queries just now. Tell the "
                        "user the lookup failed and to try again in a few minutes; do not answer from memory.")
            return head + "\n\nNOTHING FOUND. No news from today matched. Say so; do not answer from memory."
        sources, out = [], [head, ""]
        for n, e in enumerate(chosen, 1):
            top = self.lead(e)
            refs, doms = [], set()
            for i in [top] + [x for x in e if x is not top]:
                if i["domain"] in doms or len(refs) >= PER_STORY_SOURCES:
                    continue
                doms.add(i["domain"])
                sources.append(i)
                refs.append(len(sources))
            lead = first_sentence(top["desc"]) if top["desc"] else ""
            out.append(f"{n}. {top['title']}" + (f" — {lead}" if lead else "")
                       + " " + "".join(f"[{r}]" for r in refs)
                       + f" ({self.sites(e)} site{'s' if self.sites(e) > 1 else ''})")
        out += ["", "Sources:"] + [f"[{k}] {s['domain']}: {s['title'][:80]} - {s['url']}"
                                   for k, s in enumerate(sources, 1)]
        out += ["", f"Answer with all {len(chosen)} stories as a numbered list in the user's language, in "
                "this order (most sites first), one line or two each; keep the [n] marks and end with the "
                "sources, each with its link. Do not leave out a story and do not add stories or details "
                "that are not here."]
        text = "\n".join(out)
        return text if len(text) <= MAX_REPORT else text[:MAX_REPORT] + "\n[cut]"
