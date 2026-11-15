"""Text helpers for the research loop: tokens, passages, BM25, quote/number checks. Stdlib only."""
import math
import re
import unicodedata
from collections import Counter

_WORD = re.compile(r"[a-z0-9]+")
_NUM = re.compile(r"\d+(?:[.,]\d+)*")


def fold(text):
    """Lowercase, no diacritics (đ -> d): 'Màn hình' and 'man hinh' compare equal."""
    text = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    return "".join(ch for ch in text if unicodedata.category(ch) != "Mn")


def tokens(text):
    return _WORD.findall(fold(text))


def squash(text):
    """For 'is this quote in that passage': folded, every run of non-alphanumerics -> one space."""
    return " ".join(tokens(text))


def numbers(text):
    """Digit strings without separators: '8,000 mAh, 6.59"' -> {'8000', '659'}."""
    return {re.sub(r"[.,]", "", n) for n in _NUM.findall(text)}


_MEASURE = re.compile(r"(\d+(?:[.,]\d+)*)\s*([a-zμ%\"″']+)")
_UNITS = {"inches": "inch", '"': "inch", "″": "inch", "in": "inch", "w": "w", "watt": "w", "watts": "w"}


def measures(text):
    """{unit: {numbers}}: '6.59 inch, 144Hz' -> {'inch': {'659'}, 'hz': {'144'}}."""
    out = {}
    for num, unit in _MEASURE.findall(fold(text)):
        out.setdefault(_UNITS.get(unit, unit), set()).add(re.sub(r"[.,]", "", num))
    return out


def disagree(a, b):
    """Two values contradict only when they give different numbers for the same unit
    ('8000 mAh' vs '7150 mAh'); '6.59 inch' vs '2768 x 1272' just complement each other."""
    ma, mb = measures(a), measures(b)
    shared = [u for u in ma if u in mb]
    return bool(shared) and all(not (ma[u] & mb[u]) for u in shared)


def similar(a, b):
    """Jaccard overlap of two queries' word sets."""
    a, b = set(tokens(a)), set(tokens(b))
    return len(a & b) / len(a | b) if a and b else 0.0


def passages(text, size=800):
    """Cut on line boundaries into pieces of about `size` chars (a spec table row stays whole)."""
    out, cur, n = [], [], 0
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        while len(line) > size * 2:  # one huge line (no newlines in the page)
            cut = line.rfind(" ", 0, size) if " " in line[:size] else size
            out.append(line[:cut])
            line = line[cut:].strip()
        if n + len(line) > size and cur:
            out.append("\n".join(cur))
            cur, n = [], 0
        cur.append(line)
        n += len(line) + 1
    if cur:
        out.append("\n".join(cur))
    return out


def bm25(query, docs, k1=1.5, b=0.75):
    """Score each doc (a string) against the query; plain Okapi BM25."""
    toks = [tokens(d) for d in docs]
    if not toks:
        return []
    avg = sum(len(t) for t in toks) / len(toks) or 1.0
    df = Counter(w for t in toks for w in set(t))
    q = set(tokens(query))
    scores = []
    for t in toks:
        tf = Counter(t)
        s = 0.0
        for w in q:
            if w in tf:
                idf = math.log(1 + (len(toks) - df[w] + 0.5) / (df[w] + 0.5))
                s += idf * tf[w] * (k1 + 1) / (tf[w] + k1 * (1 - b + b * len(t) / avg))
        scores.append(s)
    return scores


def grounded(value, quote, passage):
    """A fact is kept only if its quote is really in the passage and every number of the value
    is a number of the passage (the model may rephrase words, never invent figures)."""
    q, p = squash(quote), squash(passage)
    if len(q) < 4 or q not in p:
        return False
    return numbers(value) <= numbers(passage)


def names(subject, text):
    """Is this text about that subject? Every part of the name that carries a digit (the model
    number: 'Z99', '17', 'S26') must be in the text; a page about the Find X9 Ultra says nothing
    about a 'Find Z99 Ultra'. Names without digits are not checked."""
    words = tokens(text)
    have, glued = set(words), "".join(words)
    name = tokens(subject)
    for i, w in enumerate(name):
        if not any(c.isdigit() for c in w) or w in have:
            continue
        if w.isdigit():  # 'iPhone 17' written as 'iPhone17'
            if not (i and name[i - 1] + w in have):
                return False
        elif w not in glued:  # 'Z99' written as 'Z 99'
            return False
    return True
