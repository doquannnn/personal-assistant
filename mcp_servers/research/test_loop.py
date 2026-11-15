"""Research loop with a fake web and a fake model (cd mcp_servers/research && python3 -m unittest)."""
import re
import unittest

import loop
import rank
import web

PAD = " Filler text about phones in general so the page is long enough to be kept by the fetcher." * 3


class Web:
    """search: query -> urls by keyword; fetch: url -> page text."""

    def __init__(self, pages, index):
        self.pages, self.index, self.queries = pages, index, []

    def search(self, query):
        self.queries.append(query)
        return [{"url": u, "title": u} for key, urls in self.index.items() if key in query.lower() for u in urls]

    def fetch(self, url):
        return {"title": url, "text": self.pages[url] + PAD} if url in self.pages else None


class Model:
    """Plan = fixed; facts = whatever `rules` finds in the passages it is shown."""

    def __init__(self, plan, rules, queries=()):
        self.plan, self.rules, self.queries, self.calls = plan, rules, list(queries), 0

    def __call__(self, system, user, schema):
        self.calls += 1
        if schema is loop.PLAN_SCHEMA:
            return self.plan
        facts = []
        shown = user.split("Passages:\n", 1)[1].split("\n\nList every fact", 1)[0]
        for label, block in re.findall(r"\[(S\d+)\] (.*?)(?=\n\n\[S\d+\] |\Z)", shown, re.S):
            for needle, subject, aspect, value in self.rules:
                if needle in block:
                    facts.append({"subject": subject, "aspect": aspect, "value": value,
                                  "source": label, "quote": needle})
        return {"facts": facts, "queries": self.queries}


def run(question, web, model):
    r = loop.Research(question, web.search, web.fetch, model, today="2026-11-15", log=lambda *_: None)
    return r, r.run()


class Rank(unittest.TestCase):
    def test_fold_and_numbers(self):
        self.assertEqual(rank.squash("Màn  hình: 6,59 inch"), "man hinh 6 59 inch")
        self.assertEqual(rank.numbers('8,000 mAh, 6.59"'), {"8000", "659"})

    def test_grounded(self):
        p = "Battery | 8000 mAh (typical), 80W wired"
        self.assertTrue(rank.grounded("8.000 mAh", "8000 mAh", p))
        self.assertFalse(rank.grounded("7150 mAh", "8000 mAh", p))      # number not in the passage
        self.assertFalse(rank.grounded("8000 mAh", "battery is huge", p))  # quote not in the passage

    def test_bm25_prefers_the_matching_passage(self):
        s = rank.bm25("battery capacity", ["the display is bright", "battery capacity 8000 mAh", "camera"])
        self.assertEqual(max(range(3), key=s.__getitem__), 1)

    def test_disagree_needs_the_same_unit(self):
        self.assertTrue(rank.disagree("8000 mAh", "Pin 7150 mAh"))
        self.assertFalse(rank.disagree("6.59 inch", "2768 x 1272 resolution"))
        self.assertFalse(rank.disagree('6.59"', "6,59 inches, 144Hz"))
        self.assertFalse(rank.disagree("7150 mAh EU, 8000 mAh global", "8.000mAh"))

    def test_names_needs_the_model_number(self):
        self.assertFalse(rank.names("Oppo Find Z99 Ultra", "Oppo Find X9 Ultra: 7050 mAh, 200 MP"))
        self.assertTrue(rank.names("Oppo Find Z99 Ultra", "OPPO Find Z 99 Ultra review"))
        self.assertTrue(rank.names("iPhone 17 Pro Max", "Apple iPhone17 Pro Max tech specs"))
        self.assertFalse(rank.names("iPhone 17", "iPhone 16 has a 6.1-inch display"))
        self.assertTrue(rank.names("giá vàng SJC", "bảng giá hôm nay 15/11"))

    def test_similar_queries(self):
        self.assertGreater(rank.similar("oppo find x10 specs", "Oppo Find X10 specs 2026"), 0.7)
        self.assertLess(rank.similar("oppo find x10 specs", "oppo find x10 battery official"), 0.7)


PLAN1 = {"subjects": ["Oppo Find X10"], "aspects": ["display", "battery"], "queries": ["oppo find x10 specs"],
         "sites": []}


class Loop(unittest.TestCase):
    def test_one_round_when_everything_is_on_the_first_pages(self):
        web = Web({"https://a.com/x10": "Display 6.59 inch 144Hz\nBattery 8000 mAh",
                   "https://b.com/x10": "Battery 8000 mAh typical"},
                  {"specs": ["https://a.com/x10", "https://b.com/x10"]})
        model = Model(PLAN1, [("6.59 inch", "Oppo Find X10", "display", "6.59 inch 144Hz"),
                              ("8000 mAh", "Oppo Find X10", "battery", "8000 mAh")])
        r, text = run("thông số oppo find x10", web, model)
        self.assertEqual((r.rounds, r.stopped), (1, "all cells filled"))
        self.assertEqual(r.status(("Oppo Find X10", "battery")), "confirmed")   # a.com and b.com agree
        self.assertIn("| battery | 8000 mAh [1][2] |", text)
        self.assertIn("Looked up on 15/11/2026", text)
        self.assertEqual(model.calls, 2)                                         # plan + one extraction

    def test_searches_again_for_the_empty_cell(self):
        web = Web({"https://a.com/x10": "Display 6.59 inch 144Hz",
                   "https://c.com/bat": "Oppo Find X10 battery 8000 mAh"},
                  {"specs": ["https://a.com/x10"], "battery": ["https://c.com/bat"]})
        model = Model(PLAN1, [("6.59 inch", "Oppo Find X10", "display", "6.59 inch"),
                              ("8000 mAh", "Oppo Find X10", "battery", "8000 mAh")])
        r, text = run("thông số oppo find x10", web, model)
        self.assertEqual((r.rounds, r.stopped), (2, "all cells filled"))
        self.assertIn("Oppo Find X10 battery", web.queries)                      # made by code for the gap
        self.assertNotIn("chưa tìm thấy", text)

    def test_made_up_numbers_are_dropped(self):
        web = Web({"https://a.com/x10": "Display 6.59 inch 144Hz\nBattery 8000 mAh"}, {"specs": ["https://a.com/x10"]})
        model = Model(PLAN1, [("6.59 inch", "Oppo Find X10", "display", "6.59 inch"),
                              ("8000 mAh", "Oppo Find X10", "battery", "7150 mAh")])
        r, text = run("thông số oppo find x10", web, model)
        self.assertEqual(r.status(("Oppo Find X10", "battery")), "empty")
        self.assertNotIn("7150", text)
        self.assertIn("NOT FOUND", text)

    def test_conflict_is_requeried_once_then_reported(self):
        web = Web({"https://a.com/x10": "Battery 8000 mAh", "https://b.com/x10": "Battery 7150 mAh"},
                  {"specs": ["https://a.com/x10", "https://b.com/x10"]})
        plan = {**PLAN1, "aspects": ["battery"]}
        model = Model(plan, [("8000 mAh", "Oppo Find X10", "battery", "8000 mAh"),
                             ("7150 mAh", "Oppo Find X10", "battery", "7150 mAh")])
        r, text = run("pin oppo find x10", web, model)
        self.assertIn("Oppo Find X10 battery official", web.queries)
        self.assertIn("SOURCES DISAGREE", text)
        self.assertIn("8000 mAh [1] ≠ 7150 mAh [2]", text)
        self.assertLessEqual(r.rounds, 2)

    def test_vague_specs_becomes_concrete_aspects(self):
        web = Web({}, {})
        r, _ = run("thông số oppo find x10", web, Model({**PLAN1, "aspects": ["Thông số"], "keywords": []}, []))
        self.assertEqual(r.aspects, loop.SPEC_ASPECTS)

    def test_vague_aspect_among_others_is_replaced_too(self):
        plan = {**PLAN1, "aspects": ["specifications", "release date", "features"], "keywords": []}
        r, _ = run("iPhone 17 Pro Max specifications, release date, and features", Web({}, {}), Model(plan, []))
        self.assertEqual(r.aspects, loop.SPEC_ASPECTS + ["release date"])
        r, text = run("so sánh iPhone 17 và iPhone 17 Pro Max", Web({}, {}), Model({**PLAN1, "aspects": ["So sánh"]}, []))
        self.assertEqual(r.aspects, loop.SPEC_ASPECTS)

    def test_complementary_values_are_not_a_conflict(self):
        web = Web({"https://a.com/x10": "Display 6.59 inch", "https://b.com/x10": "Display 2768 x 1272 pixels"},
                  {"specs": ["https://a.com/x10", "https://b.com/x10"]})
        model = Model({**PLAN1, "aspects": ["display"]},
                      [("6.59 inch", "Oppo Find X10", "display", "6.59 inch"),
                       ("2768 x 1272", "Oppo Find X10", "display", "2768 x 1272 pixels")])
        r, text = run("màn hình oppo find x10", web, model)
        self.assertNotIn("DISAGREE", text)
        self.assertIn("6.59 inch [1]; 2768 x 1272 pixels [2]", text)

    def test_nothing_found_stops_early_and_says_so(self):
        web = Web({"https://a.com/other": "This page is about something else entirely."},
                  {"z99": ["https://a.com/other"]})
        plan = {"subjects": ["Oppo Find Z99 Ultra"], "aspects": ["display"], "queries": ["oppo find z99 ultra specs"],
                "sites": []}
        r, text = run("thông số Oppo Find Z99 Ultra", web, Model(plan, [], queries=["find z99 ultra display"]))
        self.assertLessEqual(r.rounds, 2)
        self.assertIn("NOTHING FOUND", text)

    def test_another_model_s_page_is_not_used(self):
        web = Web({"https://a.com/x9u": "Oppo Find X9 Ultra\nDisplay 6.82 inch AMOLED\nBattery 7050 mAh"},
                  {"z99": ["https://a.com/x9u"]})
        plan = {"subjects": ["Oppo Find Z99 Ultra"], "aspects": ["display"], "queries": ["oppo find z99 ultra specs"],
                "sites": []}
        r, text = run("thông số Oppo Find Z99 Ultra",
                      web, Model(plan, [("6.82 inch", "Oppo Find Z99 Ultra", "display", "6.82 inch AMOLED")]))
        self.assertEqual(r.facts, [])
        self.assertIn("NOTHING FOUND", text)
        self.assertNotIn("6.82", text)

    def test_blocked_search_is_not_reported_as_not_found(self):
        def refused(query):
            raise RuntimeError("brave: too many requests")
        r = loop.Research("giá vàng SJC hôm nay", refused, lambda u: None,
                          Model({**PLAN1, "aspects": ["giá"]}, []), log=lambda *_: None)
        text = r.run()
        self.assertIn("SEARCH UNAVAILABLE", text)
        self.assertNotIn("NOTHING FOUND", text)

    def test_compare_table_and_preferred_site(self):
        web = Web({"https://www.apple.com/iphone-17/specs/": "iPhone 17 display 6.3-inch",
                   "https://www.apple.com/iphone-17-pro/specs/": "iPhone 17 Pro Max display 6.9-inch",
                   "https://blog.com/cmp": "iPhone 17 display 6.1-inch"},
                  {"iphone": ["https://blog.com/cmp", "https://www.apple.com/iphone-17/specs/",
                              "https://www.apple.com/iphone-17-pro/specs/"]})
        plan = {"subjects": ["iPhone 17", "iPhone 17 Pro Max"], "aspects": ["display"],
                "queries": ["iphone 17 vs iphone 17 pro max"], "sites": ["apple.com"]}
        model = Model(plan, [("iPhone 17 display 6.3-inch", "iPhone 17", "display", "6.3 inch"),
                             ("iPhone 17 display 6.1-inch", "iPhone 17", "display", "6.1 inch"),
                             ("Pro Max display 6.9-inch", "iphone 17 pro max", "display", "6.9 inch")])
        r, text = run("so sánh iphone 17 và iphone 17 pro max từ website apple", web, model)
        self.assertLessEqual({"iPhone 17 site:apple.com", "iPhone 17 Pro Max site:apple.com"},
                             set(web.queries[:3]))                               # sent in parallel
        self.assertEqual(r.sources[0]["domain"], "apple.com")                    # read first
        self.assertIn("| Tiêu chí | iPhone 17 | iPhone 17 Pro Max |", text)
        self.assertRegex(text, r"\| display \| 6\.3 inch \[\d\] \| 6\.9 inch \[\d\] \|")  # apple.com wins
        self.assertNotIn("DISAGREE", text)

    def test_budget_and_no_repeated_queries(self):
        pages = {f"https://s{i}.com/p": "nothing useful here at all" for i in range(40)}
        web = Web(pages, {"x": list(pages)})
        model = Model(PLAN1 | {"queries": ["x specs"]}, [], queries=["x specs", "X  Specs", "x other thing"])
        r, _ = run("x", web, model)
        self.assertLessEqual(r.rounds, loop.MAX_ROUNDS)
        self.assertLessEqual(r.pages, loop.MAX_PAGES)
        self.assertEqual(len(web.queries), len({rank.squash(q) for q in web.queries}))


class Search(unittest.TestCase):
    """web.search with both sources faked."""

    def setUp(self):
        self.saved = (web.searxng, web.brave, web.BRAVE_KEY, web.SEARCH_GAP, web.MERGE)
        web.SEARCH_GAP, web.BRAVE_KEY, web._brave_off[0], web.MERGE = 0, "k", 0.0, True

    def tearDown(self):
        web.searxng, web.brave, web.BRAVE_KEY, web.SEARCH_GAP, web.MERGE = self.saved

    def test_fallback_mode_asks_searxng_only_when_brave_cannot_answer(self):
        web.MERGE, asked = False, []

        def free(q, n):
            asked.append(q)
            return self.hits("s1")

        def quota(q, n):
            raise web.urllib.error.HTTPError("u", 429, "Too Many Requests", {}, None)
        web.brave, web.searxng = (lambda q, n: self.hits("b1")), free
        self.assertEqual([r["url"] for r in web.search("a")], ["b1"])
        self.assertEqual(asked, [])                                              # Brave answered
        web.brave = quota
        self.assertEqual([r["url"] for r in web.search("b")], ["s1"])            # refused -> SearXNG
        self.assertEqual([r["url"] for r in web.search("c")], ["s1"])            # paused -> SearXNG
        web.BRAVE_KEY, web._brave_off[0] = "", 0.0
        self.assertEqual([r["url"] for r in web.search("d")], ["s1"])            # no key -> SearXNG
        self.assertEqual(asked, ["b", "c", "d"])

    @staticmethod
    def hits(*urls):
        return [{"url": u, "title": u} for u in urls]

    def test_results_alternate_brave_first_without_duplicates(self):
        web.brave = lambda q, n: self.hits("b1", "same", "b3")
        web.searxng = lambda q, n: self.hits("s1", "same", "s3")
        self.assertEqual([r["url"] for r in web.search("x")], ["b1", "s1", "same", "b3", "s3"])

    def test_blocked_searxng_still_answers_from_brave(self):
        def blocked(q, n):
            raise web.SearchUnavailable("bing: access denied")
        web.brave, web.searxng = (lambda q, n: self.hits("b1")), blocked
        self.assertEqual([r["url"] for r in web.search("x")], ["b1"])

    def test_brave_quota_pauses_brave_and_keeps_searxng(self):
        calls = []

        def quota(q, n):
            calls.append(q)
            raise web.urllib.error.HTTPError("u", 429, "Too Many Requests", {}, None)
        web.brave, web.searxng = quota, (lambda q, n: self.hits("s1"))
        self.assertEqual([r["url"] for r in web.search("x")], ["s1"])
        self.assertEqual([r["url"] for r in web.search("y")], ["s1"])
        self.assertEqual(calls, ["x"])                                           # not asked again

    def test_no_key_means_searxng_only(self):
        web.BRAVE_KEY = ""
        web.brave = lambda q, n: self.fail("called without a key")
        web.searxng = lambda q, n: self.hits("s1")
        self.assertEqual([r["url"] for r in web.search("x")], ["s1"])

    def test_everything_refused_raises(self):
        def blocked(q, n):
            raise web.SearchUnavailable("bing: access denied")

        def bad(q, n):
            raise web.urllib.error.HTTPError("u", 422, "invalid key", {}, None)
        web.brave, web.searxng = bad, blocked
        with self.assertRaises(web.SearchUnavailable):
            web.search("x")


if __name__ == "__main__":
    unittest.main()
