"""
Topic selection: US YouTube Autocomplete ("alphabet soup"), channel-RSS outliers, the 70/20/10 mix, the original-fiction
guards. Everything network-shaped is mocked; the offline guard blocks anything that is not.
"""
from tests import _offline  # noqa: F401  (blocks real network access in unit tests)
import random
import unittest
from collections import Counter
from datetime import datetime, timedelta, timezone
from unittest import mock

from src import topic_ideas as ti

NOW = datetime(2026, 11, 25, 12, tzinfo=timezone.utc)


class R:
    def __init__(self, body=None, status=200, text=""):
        self._b, self.status_code, self.text = body, status, text

    def json(self):
        if self._b is None:
            raise ValueError("no json")
        return self._b


def feed(entries):
    """A YouTube channel Atom feed: [(title, published_iso, views)]."""
    items = "".join(
        f"<entry><title>{t}</title><published>{p}</published><media:group><media:community><media:statistics views=\"{v}\"/>"
        f"</media:community></media:group></entry>" for t, p, v in entries)
    return ('<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom" xmlns:media="http://search.yahoo.com/mrss/">'
            f"<title>c</title>{items}</feed>")


def days_ago(n):
    return (NOW - timedelta(days=n)).strftime("%Y-%m-%dT%H:%M:%S+00:00")


class AutocompleteTests(unittest.TestCase):
    def test_alphabet_soup_asks_for_the_us_and_ranks_by_how_often_a_phrase_is_suggested(self):
        calls = []
        def get(url, params=None, headers=None, timeout=None):
            calls.append((url, dict(params)))
            q = params["q"]
            return R([q, ["true scary stories national parks", "true scary stories at the gas station", f"{q} netflix", "ok", "scary stories café"]])
        with mock.patch("requests.get", side_effect=get), mock.patch("time.sleep"):
            phrases = ti.autocomplete_demand("horror", letters="ab")
        self.assertEqual(calls[0][0], "https://suggestqueries.google.com/complete/search")
        self.assertEqual({k: calls[0][1][k] for k in ("client", "ds", "hl", "gl")}, {"client": "firefox", "ds": "yt", "hl": "en", "gl": "us"})
        self.assertEqual(len(calls), 3 * 3, "3 seed phrases x (the seed + 2 letters)")
        self.assertEqual(phrases[0], "true scary stories national parks")
        self.assertFalse(any("netflix" in p or p == "ok" or not p.isascii() for p in phrases), "other people's property, junk and non-English are dropped")

    def test_a_blocked_or_offline_autocomplete_stops_quietly_after_three_failures(self):
        n = {"calls": 0}
        def get(*a, **k):
            n["calls"] += 1; raise ConnectionError("blocked")
        with mock.patch("requests.get", side_effect=get), mock.patch("time.sleep"):
            self.assertEqual(ti.autocomplete_demand("crime"), [])
        self.assertEqual(n["calls"], 3)


class OutlierTests(unittest.TestCase):
    def test_the_feed_parser_reads_title_date_and_views(self):
        out = ti.parse_channel_feed(feed([("A video", days_ago(1), 1234), ("No stats", days_ago(2), 5)]))
        self.assertEqual([(e["title"], e["views"]) for e in out], [("A video", 1234), ("No stats", 5)])
        self.assertEqual(ti.parse_channel_feed(feed([])), [])

    def test_only_a_recent_video_far_above_its_channels_normal_is_an_outlier(self):
        entries = [("Normal 1", days_ago(30), 2000), ("Normal 2", days_ago(25), 2500), ("Normal 3", days_ago(20), 1800),
                   ("Normal 4", days_ago(18), 2200), ("Normal 5", days_ago(16), 2100), ("Normal 6", days_ago(15), 2300),
                   ("I Found A Door In My Basement", days_ago(3), 21000),        # ~10x, recent -> outlier
                   ("Old hit", days_ago(40), 90000)]                              # huge but old -> not "right now"
        with mock.patch("requests.get", return_value=R(text=feed(entries))):
            hits = ti.competitor_outliers(["UC1"], now=NOW)
        self.assertEqual([h["title"] for h in hits], ["I Found A Door In My Basement"])
        self.assertGreaterEqual(hits[0]["ratio"], 3)

    def test_small_samples_low_views_and_broken_feeds_are_ignored(self):
        few = feed([("a", days_ago(1), 50000), ("b", days_ago(2), 100)])
        tiny = feed([(f"t{i}", days_ago(20 + i), 100) for i in range(6)] + [("spike", days_ago(1), 600)])   # 6x but under the views floor
        responses = iter([R(text=few), R(text=tiny), R(status=404), R(text="<not xml")])
        with mock.patch("requests.get", side_effect=lambda *a, **k: next(responses)):
            self.assertEqual(ti.competitor_outliers(["U1", "U2", "U3", "U4"], now=NOW), [])

    def test_the_channel_count_is_capped(self):
        n = {"calls": 0}
        def get(*a, **k):
            n["calls"] += 1; return R(status=404)
        with mock.patch("requests.get", side_effect=get):
            ti.competitor_outliers([f"UC{i}" for i in range(40)], now=NOW, max_channels=5)
        self.assertEqual(n["calls"], 5)


class PickTests(unittest.TestCase):
    demand = staticmethod(lambda g: ["true scary stories national parks", "rules for surviving the night shift"])
    outliers = staticmethod(lambda ids, now=None: [{"title": "I Found A Door In My Basement", "views": 90000, "ratio": 5.2, "channel_id": "UCx"}])

    def test_the_mix_is_about_70_20_10(self):
        rng = random.Random(7)
        c = Counter(ti.pick_premise("horror", {"channel_ids": ["UCx"]}, now=NOW, rng=rng, demand=self.demand, outliers=self.outliers)["source"] for _ in range(3000))
        share = {k: v / 3000 for k, v in c.items()}
        self.assertAlmostEqual(share["evergreen"], 0.70, delta=0.04)
        self.assertAlmostEqual(share.get("demand", 0) + share.get("outlier", 0), 0.20, delta=0.04)
        self.assertAlmostEqual(share["seasonal"], 0.10, delta=0.03)

    def test_every_premise_tells_the_writer_to_copy_nothing(self):
        for seed in range(40):
            idea = ti.pick_premise("crime", {"channel_ids": ["UCx"]}, now=NOW, rng=random.Random(seed), demand=self.demand, outliers=self.outliers)
            self.assertIn("ORIGINAL", idea["premise"]); self.assertIn("copy no existing title", idea["premise"])
            self.assertTrue(idea["signal"])

    def test_live_demand_falls_back_to_an_evergreen_trope_when_nothing_is_found(self):
        rng = mock.Mock(); rng.random.side_effect = [0.8]; rng.choice.side_effect = lambda seq: seq[0]
        idea = ti.pick_premise("horror", None, now=NOW, rng=rng, demand=lambda g: [], outliers=lambda ids, now=None: [])
        self.assertEqual(idea["source"], "evergreen")

    def test_a_failing_live_source_never_raises(self):
        def boom(*a, **k): raise RuntimeError("network down")
        for seed in range(30):
            idea = ti.pick_premise("thriller", {"channel_ids": ["UC"]}, now=NOW, rng=random.Random(seed), demand=boom, outliers=boom)
            self.assertIn(idea["source"], ("evergreen", "seasonal"))

    def test_seasons_follow_the_us_calendar_and_every_genre_has_tropes(self):
        self.assertEqual(ti.seasonal_tropes(datetime(2026, 12, 20))[0], "US winter")
        self.assertEqual(ti.seasonal_tropes(datetime(2026, 1, 5))[0], "US winter")
        self.assertEqual(ti.seasonal_tropes(datetime(2026, 7, 4))[0], "US summer")
        self.assertEqual(ti.seasonal_tropes(datetime(2026, 11, 2))[0], "US autumn")
        for genre in ("horror", "crime", "thriller", "suspense", "mystery"):
            self.assertGreaterEqual(len(ti.EVERGREEN[genre]), 5); self.assertTrue(ti._SEED_PHRASES[genre])
        for months in range(1, 13):
            self.assertTrue(ti.seasonal_tropes(datetime(2026, months, 15))[1])

    def test_research_exposes_the_channel_ids_for_free(self):
        import src.topic_research as tr
        items = [{"id": {"videoId": f"v{i}"}} for i in range(3)]
        videos = [{"id": f"v{i}", "snippet": {"title": "Scary Story", "channelId": f"UC{i % 2}", "tags": ["scary stories"]}, "statistics": {"viewCount": "10"}} for i in range(3)]
        yt = mock.MagicMock()
        yt.search().list().execute.return_value = {"items": items}
        yt.videos().list().execute.return_value = {"items": videos}
        with mock.patch.object(tr, "_get_youtube_client", return_value=yt), mock.patch.object(tr, "_scrape_niche_browser", return_value=None):
            r = tr.research_niche("scary story")
        self.assertEqual(r["channel_ids"], ["UC0", "UC1"])


if __name__ == "__main__":
    unittest.main()
