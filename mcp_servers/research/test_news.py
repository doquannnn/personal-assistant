"""News digest with fake feeds, a fake news search and a fake model (python3 -m unittest)."""
import datetime
import email.utils
import re
import unittest

import news
import web

NOW = datetime.datetime(2026, 11, 17, 12, 0, tzinfo=news.VN).timestamp()
FEED_URLS = [("https://a.vn/rss", None), ("https://b.vn/rss", None), ("https://c.vn/rss/xem-nhieu", "popular")]


def rfc(hours_ago):
    return email.utils.formatdate(NOW - hours_ago * 3600)


def item(url, title, desc="", hours_ago=2):
    return {"url": url, "title": title, "desc": desc, "published": rfc(hours_ago)}


# Same event on several sites, worded differently; a few one-site stories; noise.
STORIES = {
    "https://a.vn/rss": [
        item("https://a.vn/apec-1.html", "Tổng Bí thư Tô Lâm lên đường dự Tuần lễ Cấp cao APEC 33",
             "(Dân trí) - Sáng 17/11, Tổng Bí thư lên đường dự APEC tại Thâm Quyến."),
        item("https://a.vn/vang.html", "Giá vàng hôm nay 17/11 giảm mạnh, SJC còn 150 triệu đồng",
             "Giá vàng SJC giảm 1 triệu đồng mỗi lượng."),
        item("https://a.vn/bong-da.html", "Tuyển Việt Nam gặp Kyrgyzstan tối nay ở trận tranh vô địch"),
        item("https://a.vn/cu-20260927101010123.htm", "Bài cũ được đưa lại vào feed", hours_ago=1),
        item("https://a.vn/hom-qua.html", "Tin của ba ngày trước", hours_ago=72),
    ],
    "https://b.vn/rss": [
        item("https://b.vn/apec.html", "Tổng Bí thư Tô Lâm lên đường dự Tuần lễ Cấp cao APEC lần thứ 33",
             "Tổng Bí thư và Phu nhân lên đường tham dự APEC 33."),
        item("https://b.vn/vang.html", "Giá vàng hôm nay 17/11 giảm mạnh, SJC còn 150 triệu",
             "VTV.vn - Giá vàng SJC giảm."),
        item("https://b.vn/mua.html", "Đắk Lắk dự báo mưa lớn từ 19/11, yêu cầu hồ chứa xả lũ"),
        item("https://b.vn/cong-thuc.html", "Cách làm bún cá Nha Trang ngon như ngoài hàng"),
    ],
    "https://c.vn/rss/xem-nhieu": [
        item("https://c.vn/cau-crimea.html", "Cầu Crimea trúng đòn trong cuộc tập kích UAV lớn chưa từng thấy"),
        item("https://c.vn/2021.html", "Tin xem nhiều từ năm 2021", hours_ago=24 * 365 * 5),
    ],
}
SEARCH = [
    {"url": "https://d.vn/apec", "title": "Tổng Bí thư Tô Lâm lên đường dự Tuần lễ Cấp cao APEC 33 tại Trung Quốc",
     "desc": "", "published": "2026-11-17T01:00:00+00:00"},
    {"url": "https://d.vn/vulcan", "title": "Tên lửa Vulcan phóng thất bại, phá hủy 40 vệ tinh Amazon", "desc": "",
     "published": None},
    {"url": "https://e.vn/amazon", "title": "Tên lửa Vulcan phóng thất bại, Amazon mất 40 vệ tinh", "desc": "", "published": None},
    {"url": "https://e.vn/nhan-su", "title": "Thủ tướng bổ nhiệm Thứ trưởng Bộ Tài chính mới", "desc": "",
     "published": None},
]


class Model:
    """Picks every candidate in order (so twins too, the code must drop them), up to `limit`.
    Dedupe: groups the chosen headlines that start with the given title prefixes."""

    def __init__(self, limit=8, fail=False, groups=(), first=""):
        self.limit, self.fail, self.groups, self.first, self.prompts = limit, fail, groups, first, []

    def __call__(self, system, user, schema):
        self.prompts.append(user)
        if self.fail:
            raise OSError("llama down")
        lines = re.findall(r"^\[(\d+)\] \(.*?\) (.*)$", user, re.M)
        if schema is news.DEDUPE_SCHEMA:
            return {"groups": [[int(n) for n, t in lines if any(t.startswith(p) for p in g)] for g in self.groups]}
        lines.sort(key=lambda nt: not (self.first and self.first in nt[1]))  # stable
        return {"ids": [int(n) for n, _ in lines][:self.limit]}


def digest(question="tin tức nổi bật Việt Nam hôm nay", model=None, stories=STORIES, search=SEARCH, refuse=False):
    asked = []

    def feed(url):
        return stories[url]

    def news_search(q):
        asked.append(q)
        if refuse:
            raise web.SearchUnavailable("everything refused")
        return [r for r in search if ("crimea" in r["url"]) == q.startswith("Cầu Crimea")]  # found by title only
    d = news.Digest(question, news_search, feed, model or Model(), today="2026-11-17", now=lambda: NOW,
                    log=lambda *_: None, feeds=FEED_URLS)
    return d, d.run(), asked


class Detect(unittest.TestCase):
    def test_news_questions(self):
        for q in ["tìm kiếm về bản tin headlines Việt Nam hôm nay", "tin tức tiêu điểm hôm nay",
                  "thời sự 17/11", "what's the news today", "tin nóng công nghệ",
                  "tin bóng đá hôm nay", "các tin kinh tế mới nhất"]:
            self.assertTrue(news.is_news(q), q)
        for q in ["thông số OnePlus 16", "giá vàng SJC hôm nay", "Oppo Find X10 ra mắt ngày nào",
                  "thông tin iPhone 18 mới nhất"]:
            self.assertFalse(news.is_news(q), q)

    def test_topic_words(self):
        self.assertEqual(news.topic_words("tìm kiếm về bản tin headlines Việt Nam hôm nay"), [])
        self.assertEqual(news.topic_words("tin tức công nghệ hôm nay 17/11"), ["công", "nghệ"])

    def test_site_name_is_cut_from_search_titles(self):
        self.assertEqual(news.clean_title("Chuyện gì đang diễn ra? | Znews.vn", "znews.vn"), "Chuyện gì đang diễn ra?")
        self.assertEqual(news.clean_title("Nvidia bác tin - Việt Giải Trí", "vietgiaitri.com"), "Nvidia bác tin")
        self.assertEqual(news.clean_title("Bệnh viện Việt Nam - Thụy Điển", "vtv.vn"), "Bệnh viện Việt Nam - Thụy Điển")

    def test_dates(self):
        want = datetime.datetime(2026, 11, 17, 11, 50, tzinfo=news.VN).timestamp()
        self.assertEqual(news.parse_date("Tue, 17 Nov 26 11:50:00 +0700"), want)
        self.assertEqual(news.parse_date("Tue, 17 Nov 2026 11:50:00 +07"), want)
        self.assertEqual(news.parse_date("11/17/2026 11:50:00 AM"), want)
        self.assertEqual(news.parse_date("2026-11-17T04:50:00+00:00"), want)
        self.assertIsNone(news.parse_date("hôm qua"))
        self.assertEqual(news.url_day("https://dantri.com.vn/x-20260927130910763.htm"), datetime.date(2026, 9, 27))
        self.assertEqual(news.url_day("https://thanhnien.vn/x-185261117103040952.htm"), datetime.date(2026, 11, 17))
        self.assertIsNone(news.url_day("https://vnexpress.net/x-5145356.html"))


class Digest(unittest.TestCase):
    def test_same_event_on_many_sites_is_one_story_ranked_first(self):
        d, out, _ = digest()
        lines = [x for x in out.splitlines() if re.match(r"\d+\. ", x)]
        self.assertIn("APEC", lines[0])
        self.assertIn("(3 sites)", lines[0])                      # a.vn, b.vn, d.vn
        self.assertEqual(sum("APEC" in x for x in lines), 1)      # once, not three times
        self.assertEqual(sum("Giá vàng" in x for x in lines), 1)
        self.assertIn("(2 sites)", next(x for x in lines if "Giá vàng" in x))

    def test_six_to_eight_stories_from_many_sites(self):
        d, out, _ = digest()
        lines = [x for x in out.splitlines() if re.match(r"\d+\. ", x)]
        self.assertGreaterEqual(len(lines), 6)
        self.assertLessEqual(len(lines), 8)
        sources = re.findall(r"^\[\d+\] (\S+): .* - (https?://\S+)$", out, re.M)
        self.assertGreaterEqual(len({dom for dom, _ in sources}), 4)
        for n in re.findall(r"\[(\d+)\]", "\n".join(lines)):     # every mark has its source line
            self.assertIn(f"\n[{n}] ", out)

    def test_old_items_are_dropped(self):
        d, out, _ = digest()
        self.assertNotIn("ba ngày trước", out)
        self.assertNotIn("Bài cũ", out)                           # feed date new, URL says September
        self.assertNotIn("năm 2021", out)                         # most-read list keeps old items

    def test_near_twins_the_model_picks_are_dropped(self):
        d, out, _ = digest()  # the fake model picks both Vulcan headlines
        lines = [x for x in out.splitlines() if re.match(r"\d+\. ", x)]
        self.assertEqual(sum("Vulcan" in x for x in lines), 1)

    def test_one_match_seen_from_two_angles_is_one_story(self):
        stories = dict(STORIES)
        stories["https://a.vn/rss"] = STORIES["https://a.vn/rss"] + [
            item("https://a.vn/nhan-dinh.html", "Nhận định Việt Nam vs Kyrgyzstan, 19h: thắng để vô địch")]
        stories["https://b.vn/rss"] = STORIES["https://b.vn/rss"] + [
            item("https://b.vn/xem.html", "Xem trực tiếp Việt Nam vs Kyrgyzstan ở đâu, kênh nào?")]
        model = Model(groups=[("Nhận định Việt Nam", "Xem trực tiếp Việt Nam", "Tuyển Việt Nam gặp")],
                      first="Kyrgyzstan")
        d, out, _ = digest(model=model, stories=stories)
        lines = [x for x in out.splitlines() if re.match(r"\d+\. ", x)]
        self.assertEqual(sum("Kyrgyzstan" in x for x in lines), 1)
        self.assertIn("(2 sites)", next(x for x in lines if "Kyrgyzstan" in x))

    def test_a_model_group_without_shared_names_is_ignored(self):
        model = Model(groups=[("Đắk Lắk", "Cầu Crimea")])
        d, out, _ = digest(model=model)
        self.assertIn("Đắk Lắk", out)
        self.assertIn("Cầu Crimea", out)

    def test_one_leaders_two_meetings_stay_two_stories(self):
        stories = dict(STORIES)
        stories["https://a.vn/rss"] = STORIES["https://a.vn/rss"] + [item(
            "https://a.vn/chile.html", "Tổng Bí thư, Chủ tịch nước chủ trì lễ đón Tổng thống Chile",
            "Tổng Bí thư, Chủ tịch nước Tô Lâm chủ trì lễ đón Tổng thống Chile Jose Antonio Kast.")]
        stories["https://b.vn/rss"] = STORIES["https://b.vn/rss"] + [item(
            "https://b.vn/tq.html", "Tổng Bí thư, Chủ tịch nước Tô Lâm gặp Tập Cận Bình tại Thâm Quyến",
            "Tổng Bí thư, Chủ tịch nước Tô Lâm hội đàm với Tập Cận Bình.")]
        model = Model(groups=[("Tổng Bí thư, Chủ tịch nước",)], first="Tập Cận Bình")
        d, out, _ = digest(model=model, stories=stories)
        lines = [x for x in out.splitlines() if re.match(r"\d+\. ", x)]
        self.assertTrue(any("Chile" in x for x in lines))
        self.assertTrue(any("Tập Cận Bình" in x for x in lines))
        self.assertFalse(any("Chile" in x and "Tập Cận Bình" in x for x in lines))

    def test_lottery_and_advertorials_are_left_out(self):
        stories = dict(STORIES)
        stories["https://a.vn/rss"] = STORIES["https://a.vn/rss"] + [
            item("https://a.vn/xs.html", "Kết quả xổ số miền Nam hôm nay ngày 17/11/2026"),
            item("https://a.vn/spx.html", "SPX Express hỗ trợ nhà bán tối ưu khâu giao nhận cuối năm")]
        stories["https://b.vn/rss"] = STORIES["https://b.vn/rss"] + [
            item("https://b.vn/xs.html", "Xổ số miền Nam ngày 17 tháng 11: kết quả xổ số hôm nay"),
            item("https://b.vn/spx.html", "Giải pháp giao nhận linh hoạt hỗ trợ nhà bán cuối năm",
                 "SPX Express giúp nhà bán tối ưu vận hành.")]
        d, out, _ = digest(stories=stories)
        self.assertNotIn("xổ số", out.lower())
        self.assertNotIn("nhà bán", out)
        d, out, _ = digest("tin xổ số hôm nay", stories=stories)
        self.assertIn("xổ số", out.lower())

    def test_most_read_and_more_sites_rank_higher_in_the_candidates(self):
        model = Model()
        digest(model=model)
        cands = re.findall(r"^\[\d+\] \((\d+) sites?(, most-read)?", model.prompts[0], re.M)
        self.assertEqual(cands[0][0], "3")
        popular = next(i for i, c in enumerate(cands) if c[1])
        single = [i for i, c in enumerate(cands) if c[0] == "1" and not c[1]]
        self.assertLess(popular, min(single))

    def test_too_few_picks_are_topped_up_and_a_dead_model_still_gives_a_digest(self):
        for model in (Model(limit=2), Model(fail=True)):
            d, out, _ = digest(model=model)
            self.assertGreaterEqual(len([x for x in out.splitlines() if re.match(r"\d+\. ", x)]), 6)

    def test_lead_is_cleaned(self):
        d, out, _ = digest()
        self.assertNotIn("(Dân trí) - ", out)
        self.assertNotIn("VTV.vn - ", out)

    def test_single_site_story_is_searched_again(self):
        d, out, asked = digest(search=SEARCH + [{"url": "https://f.vn/crimea", "desc": "", "published": None,
                                                 "title": "Cầu Crimea trúng đòn trong cuộc tập kích UAV lớn"}])
        self.assertTrue(any(q.startswith("Cầu Crimea") for q in asked))
        line = next(x for x in out.splitlines() if "Crimea" in x and re.match(r"\d+\. ", x))
        self.assertIn("(2 sites)", line)

    def test_topic_news_keeps_only_feed_items_about_the_topic(self):
        d, out, asked = digest(question="tin tức về Vulcan hôm nay", model=Model())
        self.assertIn("Vulcan", out)
        self.assertNotIn("Giá vàng", out)                          # feed items off the topic
        self.assertTrue(all("vulcan" in q.lower() for q in asked[:3]))           # round 1: the topic

    def test_nothing_and_refused(self):
        _, out, _ = digest(stories={u: [] for u, _ in FEED_URLS}, search=[])
        self.assertIn("NOTHING FOUND", out)
        _, out, _ = digest(stories={u: [] for u, _ in FEED_URLS}, refuse=True)
        self.assertIn("SEARCH UNAVAILABLE", out)


class NewsSearch(unittest.TestCase):
    def setUp(self):
        self.saved = (web.searxng_news, web.brave_news, web.BRAVE_KEY, web.SEARCH_GAP)
        web.SEARCH_GAP, web.BRAVE_KEY, web._brave_off[0] = 0, "k", 0.0

    def tearDown(self):
        web.searxng_news, web.brave_news, web.BRAVE_KEY, web.SEARCH_GAP = self.saved
        web._brave_off[0] = 0.0

    def test_brave_first_searxng_when_refused_or_no_key(self):
        asked = []

        def free(q, n):
            asked.append(q)
            return [{"url": "https://s/1", "title": "s"}]

        def quota(q, n):
            raise web.urllib.error.HTTPError("u", 429, "Too Many Requests", {}, None)
        web.brave_news, web.searxng_news = (lambda q, n: [{"url": "https://b/1", "title": "b"}]), free
        self.assertEqual(web.news("a")[0]["url"], "https://b/1")
        web.brave_news = quota
        self.assertEqual(web.news("b")[0]["url"], "https://s/1")
        web.BRAVE_KEY = ""
        self.assertEqual(web.news("c")[0]["url"], "https://s/1")
        self.assertEqual(asked, ["b", "c"])

    def test_both_refused_raises(self):
        def blocked(q, n):
            raise web.SearchUnavailable("bing news: access denied")
        web.BRAVE_KEY, web.searxng_news = "", blocked
        with self.assertRaises(web.SearchUnavailable):
            web.news("x")


if __name__ == "__main__":
    unittest.main()
