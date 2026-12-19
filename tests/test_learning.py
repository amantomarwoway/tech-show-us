"""
The self-improving half of the bot: scoring and choosing packaging variants, re-packaging videos that do not earn clicks, the first
comment, the goal tracker, the Analytics reports, the CTAs (long + Shorts), packaging variants in the metadata, and the VFX.
Analytics / YouTube are replaced by fakes; the offline guard blocks anything else.
"""
from tests import _offline  # noqa: F401  (blocks real network access in unit tests)
import os
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from PIL import Image

import src.database as db
import src.repackage as rp
import src.strategy as st

NOW = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
HAVE_FFMPEG = shutil.which("ffmpeg") is not None


class DbCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.p = mock.patch.object(db, "DB_PATH", self.tmp / "t.db"); self.p.start(); db.init_db()

    def tearDown(self):
        self.p.stop(); shutil.rmtree(self.tmp, ignore_errors=True)

    def publish(self, vid, *, days=10, formula="rule", style="cctv", text="RULE #4", ret=None, views=None, ctr=None, meta=True, **extra):
        story = {"genre": "horror", "title": "Vault", "title_long": "I took a night shift. They gave me rules.",
                 "title_options": {"rule": "I took a night shift. They gave me rules", "discovery": "I found a tape in the vault",
                                   "anomaly": "Something stood outside the vault for hours", "confession": "I never told anyone about the vault"},
                 "thumbnail_concept": "a vault door", "thumbnail_texts": ["RULE #4", "IT KNEW", "STILL THERE"], "description": "A clerk. A door.",
                 "description_hook": "A clerk. A door.", "engagement_question": "Who do you trust?", "premise": "p", "tags": ["scary"], "search_keywords": []}
        db.record_story_upload(vid, f"Title {vid}", "locked_room", series_id=1, part_no=1, publish_at=(NOW - timedelta(days=days)).isoformat(),
                               packaging={"title_formula": formula, "thumb_style": style, "thumb_text": text, "desc_variant": "hook", "tag_strategy": "mix", "cta_variant": "e0"},
                               meta={"story": story, "series_title": "The Vault", "part_no": 1, "mode": "opening", "next_label": "premieres Friday",
                                     "engagement_question": "Who do you trust?"} if meta else None)
        if ret is not None or views is not None:
            db.update_story_performance(vid, avg_view_percentage=ret, views=views, ctr=ctr)
        if extra:
            db.update_video_fields(vid, **extra)


class StrategyTests(DbCase):
    def test_score_uses_retention_ctr_views_and_subscribers_and_none_without_data(self):
        self.assertIsNone(st.result_score({}, None, NOW))
        good = {"avg_view_percentage": 0.55, "ctr": 0.06, "views": 3000, "subs_gained": 30, "publish_at": (NOW - timedelta(days=10)).isoformat()}
        bad = {"avg_view_percentage": 0.15, "ctr": 0.01, "views": 50, "subs_gained": 0, "publish_at": (NOW - timedelta(days=10)).isoformat()}
        self.assertGreater(st.result_score(good, 100, NOW), 0.9); self.assertLess(st.result_score(bad, 100, NOW), 0.25)
        self.assertIsNotNone(st.result_score({"avg_view_percentage": 0.4}, None, NOW), "retention alone is enough")

    def test_options_are_tried_then_the_best_is_exploited_with_some_exploration(self):
        rng = random.Random(3); tried = []
        for i, _ in enumerate(st.CATALOG["title_formula"]):
            f = st.choose_variant("title_formula", rng=rng, now=NOW); tried.append(f); self.publish(f"V{i}", formula=f)
        self.assertEqual(sorted(tried), sorted(st.CATALOG["title_formula"]), "every formula is tried once before any repeats")
        self.assertIn(st.choose_variant("title_formula", rng=rng, now=NOW), st.CATALOG["title_formula"])
        for i, (ret, views) in enumerate(((.45, 4000), (.30, 1500), (.52, 6000), (.25, 900))):
            db.update_story_performance(f"V{i}", avg_view_percentage=ret, views=views)
        best = max(st.variant_table("title_formula", NOW).items(), key=lambda kv: kv[1]["avg"])[0]
        picks = [st.choose_variant("title_formula", rng=random.Random(i), now=NOW) for i in range(300)]
        self.assertEqual(max(set(picks), key=picks.count), best)
        self.assertGreater(len(set(picks)), 1, "exploration never stops completely")
        self.assertNotIn(best, {st.choose_variant("title_formula", rng=random.Random(i), now=NOW, exclude=(best,)) for i in range(20)})

    def test_niche_research_decides_which_untried_formula_goes_first(self):
        prior = st.formula_priors(["I found a tape in my attic", "I found a dashcam video", "I found a photo", "I took a job"])
        self.assertEqual(st.choose_variant("title_formula", priors=prior, now=NOW), "discovery")
        self.assertEqual([st.classify_title(t) for t in ("They gave me 4 rules", "I found an unlisted dashcam video", "My camera caught something standing outside", "I never told anyone")],
                         ["rule", "discovery", "anomaly", "confession"])

    def test_the_writers_brief_reports_what_the_audience_did(self):
        self.assertEqual(st.performance_brief(NOW), "")
        self.publish("A", ret=.20, views=500, ret_hook=0.55, drop_at=0.31, ret_end=0.1); self.publish("B", ret=.50, views=5000, ret_hook=0.6, drop_at=0.3, ret_end=0.2)
        db.save_goal_snapshot("2026-12-09", 140, 31.0, 2.0, 5000)
        brief = st.performance_brief(NOW)
        for needle in ("Only 57%", "opening is losing", "around 30%", "Few viewers reach the end", "Best-performing", "5,000 subscribers", "140"):
            self.assertIn(needle, brief)


class FakeAnalytics:
    def __init__(self, ctr=None, impressions=None, views=0, retention=0.4, views_by=None):
        self.ctr, self.impressions, self.views, self.retention, self.views_by = ctr, impressions, views, retention, views_by or {}
        self.windows = []

    def fetch_ctr_and_impressions(self, vid, start=None, end=None, **kw):
        self.windows.append((vid, start, end)); return self.ctr, self.impressions

    def fetch_video_stats(self, vid, start=None, end=None, **kw):
        return {"views": self.views_by.get(vid, self.views), "averageViewPercentage": self.retention}


class RepackageTests(DbCase):
    def run_pass(self, analytics, apply, now=NOW):
        return rp.run_repackaging(now, analytics=analytics, apply=apply)

    def fake_apply(self):
        calls = []
        def apply(video, change):
            calls.append(change)
            return {"title": f"new title {len(calls)}", "title_formula": change.get("formula") or video["title_formula"],
                    "thumb_style": change.get("style") or video["thumb_style"], "thumb_text": change.get("text") or f"TEXT{len(calls)}"}
        return apply, calls

    def test_a_working_packaging_is_left_alone(self):
        self.publish("V", days=5)
        apply, calls = self.fake_apply()
        acts = self.run_pass(FakeAnalytics(ctr=0.08, impressions=2000, views=900), apply)
        self.assertEqual([a["action"] for a in acts], ["keep"]); self.assertEqual(calls, [])
        self.assertEqual(db.get_video("V")["repack_attempts"], rp.DONE)
        self.assertEqual(db.history_for("V")[-1]["outcome"], "good")

    def test_a_low_ctr_video_gets_a_new_thumbnail_first_then_a_new_title_then_both(self):
        self.publish("V", days=5); apply, calls = self.fake_apply()
        weak = FakeAnalytics(ctr=0.012, impressions=3000, views=40)
        self.run_pass(weak, apply)
        self.assertEqual(set(calls[0]), {"style", "text_offset"}); self.assertNotEqual(calls[0]["style"], "cctv", "a DIFFERENT look than the one it wears")
        v = db.get_video("V"); self.assertEqual((v["repack_attempts"], v["thumb_style"], v["title"]), (1, calls[0]["style"], "new title 1"))
        self.assertEqual(self.run_pass(weak, apply, NOW + timedelta(days=1)), [], "each change gets a clean measurement window first")
        self.run_pass(weak, apply, NOW + timedelta(days=4))
        self.assertIn("formula", calls[1]); self.assertNotEqual(calls[1]["formula"], "rule"); self.assertIn("desc_variant", calls[1]); self.assertIn("tag_strategy", calls[1])
        self.run_pass(weak, apply, NOW + timedelta(days=8))
        self.assertTrue({"style", "formula"} <= set(calls[2]), "attempt 3 changes the thumbnail AND the title")
        self.assertEqual(db.get_video("V")["repack_attempts"], 3)
        self.assertNotEqual(calls[0]["style"], calls[2]["style"], "attempt 3 does not reuse attempt 1's look")

    def test_after_the_last_attempt_the_best_measured_variant_is_restored(self):
        self.publish("V", days=5); apply, calls = self.fake_apply()
        windows = [FakeAnalytics(ctr=0.02, impressions=2000, views=60), FakeAnalytics(ctr=0.035, impressions=2000, views=90),
                   FakeAnalytics(ctr=0.01, impressions=2000, views=30), FakeAnalytics(ctr=0.015, impressions=2000, views=40)]
        for i, a in enumerate(windows):
            self.run_pass(a, apply, NOW + timedelta(days=4 * i))
        hist = db.history_for("V")
        self.assertEqual([h["attempt"] for h in hist], [0, 1, 2, 3])
        self.assertEqual(len(calls), 4, "3 attempts + 1 restore of the best")
        self.assertEqual(calls[3]["style"], hist[1]["thumb_style"], "attempt 1 (CTR 3.5%) was the best: it is put back")
        self.assertEqual(db.get_video("V")["repack_attempts"], rp.DONE)

    def test_without_ctr_views_per_day_decides_and_unknown_waits(self):
        self.publish("V", days=5); apply, calls = self.fake_apply()
        self.publish("W", days=5)
        self.run_pass(FakeAnalytics(views_by={"V": 250, "W": 20}), apply, NOW)   # V: 50 views/day (not bad, not clearly good) / W: 4 views/day (weak)
        self.assertEqual(len(calls), 1, "only the weak one is re-packaged; the undecided one waits")
        self.assertEqual(db.get_video("W")["repack_attempts"], 1); self.assertEqual(db.get_video("V")["repack_attempts"], 0)

    def test_limits_age_window_and_per_run_cap(self):
        for i in range(4): self.publish(f"V{i}", days=5)
        self.publish("YOUNG", days=1); self.publish("OLD", days=60); self.publish("NOMETA", days=5, meta=False)
        apply, calls = self.fake_apply()
        acts = self.run_pass(FakeAnalytics(ctr=0.01, impressions=2000, views=10), apply)
        self.assertEqual(len(acts), 2, "REPACK_PER_RUN caps the work (each change costs API units and an image)")
        self.assertFalse({a["video_id"] for a in acts} & {"YOUNG", "OLD", "NOMETA"})

    def test_the_real_apply_regenerates_the_thumbnail_and_rewrites_title_description_and_tags(self):
        self.publish("V", days=5)
        video = db.get_video("V")
        thumb = self.tmp / "t.jpg"; Image.new("RGB", (1280, 720)).save(thumb)
        with mock.patch("src.story_thumbnail.build_story_thumbnail", return_value=thumb) as bt, \
                mock.patch("src.youtube_uploader.upload_thumbnail") as up, mock.patch("src.youtube_uploader.update_video", return_value=True) as uv:
            res = rp._apply_live(video, {"style": "poster", "formula": "anomaly", "text_offset": 1, "desc_variant": "question", "tag_strategy": "specific"})
        self.assertEqual(bt.call_args.kwargs["style"], "poster"); up.assert_called_once_with("V", thumb)
        sent = uv.call_args.kwargs
        self.assertIn("Something stood outside the vault for hours", sent["title"]); self.assertIn("(Part 1)", sent["title"])
        self.assertTrue(sent["description"].splitlines()[3].startswith("Who do you trust?"), "after the two anchor lines the description opens with the question variant")
        self.assertEqual((res["title_formula"], res["thumb_style"]), ("anomaly", "poster"))
        self.assertNotIn(res["thumb_text"].split()[0] if res["thumb_text"] else "§", sent["title"].upper().split(), "thumbnail words never repeat the title")


class CommentGoalTests(DbCase):
    def test_one_question_is_posted_per_public_video_exactly_once(self):
        self.publish("A", days=0.5); self.publish("B", days=0.01); self.publish("C", days=3, meta=False)
        posted = []
        n = rp.run_first_comments(NOW, post=lambda vid, text: posted.append((vid, text)) or "c1")
        self.assertEqual((n, posted), (1, [("A", "Who do you trust?")]), "B is not public yet, C has no question")
        self.assertEqual(rp.run_first_comments(NOW, post=lambda *a: self.fail("never twice")), 0)
        with mock.patch.object(rp, "AUTO_FIRST_COMMENT", False):
            self.assertEqual(rp.run_first_comments(NOW, post=lambda *a: "x"), 0)

    def test_a_failed_comment_is_retried_next_time(self):
        self.publish("A", days=0.5)
        self.assertEqual(rp.run_first_comments(NOW, post=lambda *a: None), 0)
        self.assertEqual(rp.run_first_comments(NOW, post=lambda *a: "ok"), 1)

    def test_goal_progress_is_stored_and_logged(self):
        with self.assertLogs("src.repackage", level="INFO") as cm:
            rp.snapshot_goals(NOW, fetch=lambda: {"subscribers": 250, "long_hours": 400.0, "short_hours": 12.0, "views_28d": 9000})
        self.assertIn("250 / 5,000 (5%)", cm.output[0]); self.assertIn("400 / 8,000 (5%)", cm.output[0])
        self.assertEqual(db.latest_goal_snapshot()["subscribers"], 250)
        self.assertIsNone(rp.snapshot_goals(NOW, fetch=lambda: None))


class AnalyticsReportTests(unittest.TestCase):
    def test_retention_curve_hook_mid_end_and_biggest_drop(self):
        import src.youtube_analytics as ya
        rows = [[i / 100, 1.0 - i * 0.008] for i in range(1, 101)]
        rows[9][1] = rows[8][1] - 0.2                                   # a cliff just before 10%
        with mock.patch.object(ya, "_report", return_value=rows):
            c = ya.fetch_retention_curve("V")
        self.assertAlmostEqual(c["hook"], rows[2][1]); self.assertAlmostEqual(c["mid"], rows[49][1]); self.assertAlmostEqual(c["end"], rows[94][1])
        self.assertAlmostEqual(c["drop_at"], 0.10, places=2)
        with mock.patch.object(ya, "_report", return_value=[[0.5, 0.5]]):
            self.assertIsNone(ya.fetch_retention_curve("V"))

    def test_search_share_and_goal_totals_and_a_missing_scope_is_explained_once(self):
        import src.youtube_analytics as ya
        with mock.patch.object(ya, "_report", return_value=[["YT_SEARCH", 300], ["SUGGESTED", 700]]):
            self.assertAlmostEqual(ya.fetch_search_share("V"), 0.3)
        def report(metrics, **kw):
            if kw.get("dimensions") == "creatorContentType": return [["VIDEO_ON_DEMAND", 6000], ["SHORTS", 600]]
            return [[1234]]
        yt = mock.MagicMock(); yt.channels().list().execute.return_value = {"items": [{"statistics": {"subscriberCount": "321"}}]}
        with mock.patch.object(ya, "_report", side_effect=report), mock.patch.object(ya, "_get_youtube_client", return_value=yt):
            self.assertEqual(ya.fetch_channel_goals(), {"subscribers": 321, "long_hours": 100.0, "short_hours": 10.0, "views_28d": 1234})
        ya._scope_hint_shown = False
        with mock.patch.object(ya, "_report", side_effect=Exception("403 insufficientPermissions")):
            with self.assertLogs("src.youtube_analytics", level="ERROR") as cm:
                self.assertIsNone(ya.fetch_video_stats("V")); self.assertIsNone(ya.fetch_video_stats("W"))
        self.assertEqual(len(cm.output), 1); self.assertIn("yt-analytics.readonly", cm.output[0])

    def test_the_uploader_calls_resend_the_whole_snippet_and_never_raise(self):
        import src.youtube_uploader as yu
        yt = mock.MagicMock()
        yt.videos().list().execute.return_value = {"items": [{"snippet": {"title": "old", "description": "d", "tags": ["a"], "categoryId": "24"}}]}
        with mock.patch.object(yu, "_get_youtube_client", return_value=yt):
            self.assertTrue(yu.update_video("V", title="new <b>"))
        body = yt.videos().update.call_args.kwargs["body"]["snippet"]
        self.assertEqual((body["title"], body["tags"], body["categoryId"]), ("new b", ["a"], "24"), "tags and category survive the update")
        with mock.patch.object(yu, "_get_youtube_client", side_effect=RuntimeError("down")):
            self.assertFalse(yu.update_video("V", title="x")); self.assertIsNone(yu.post_comment("V", "x")); self.assertIsNone(yu.video_status("V"))


class CtaAndWritingTests(unittest.TestCase):
    def _beats(self, n=40):
        return [{"beat_number": i, "type": "narration", "speaker": "narrator", "text": f"Line {i} here.", "visual_description": f"v{i}",
                 "scene_id": (i + 1) // 2, "bgm_keyword": "x"} for i in range(1, n + 1)]

    def test_long_ctas_sit_between_scenes_and_are_rotated(self):
        import src.story_pipeline as sp
        story = {"beats": self._beats()}; texts = sp.add_cta_beats(story, seed="s|2")
        cta = [(i, b["cta"]) for i, b in enumerate(story["beats"]) if b.get("cta")]
        self.assertEqual([k for _, k in cta], ["anchor", "opening", "middle"])
        for i, _ in cta:
            self.assertNotEqual(story["beats"][i + 1]["scene_id"], story["beats"][i]["scene_id"], "never inside a split scene")
        self.assertIn("end", texts["opening"].lower()); self.assertIn("like", texts["middle"].lower())
        self.assertTrue({"headphones", "scary story"} <= {w for w in ("headphones", "scary story") if w in texts["anchor"].lower()}, "the spoken line carries the search words")
        self.assertLess(cta[0][0], 4, "right after the two hook beats, inside the first 30 seconds")
        self.assertEqual([b["beat_number"] for b in story["beats"]], list(range(1, 44)))
        self.assertEqual(sp.add_cta_beats({"beats": self._beats(8)}, seed="x"), {}, "a very short story gets none")
        from src import cta_library as c
        self.assertGreater(len({c.opening_text(f"s{i}|1") for i in range(10)}), 1)

    def test_the_closing_cta_asks_for_subscribe_like_share_and_names_the_next_part(self):
        from src import cta_library as c
        for v in c.END_VARIANTS:
            t = c.end_text(v, finale=False, part_no=2, when="this Friday night")
            self.assertIn("subscribe", t.lower()); self.assertIn("part 3", t.lower()); self.assertIn("this Friday night", t)
            self.assertNotIn("{", t)
            self.assertNotIn("part 6", c.end_text(v, finale=True, part_no=5, when="x").lower(), "a finale never promises a next part")

    def test_a_short_ends_with_a_spoken_cta_that_never_overwrites_the_long_audio(self):
        import src.story_shorts as ss
        tmp = Path(tempfile.mkdtemp())
        try:
            imgs = []
            for i in range(2):
                p = tmp / f"s{i}.jpg"; Image.new("RGB", (1280, 720)).save(p); imgs.append(p)
            items = [{"beat": {"type": "narration", "speaker": "narrator", "text": "t", "elements": [], "emotion": ""}, "duration": 9.0, "words": [], "audio": tmp / f"a{i}.wav", "image": imgs[i]} for i in range(2)]
            seen = {}
            def fake_syn(beats, voice_map, prefix="story_beat"):
                seen["prefix"], seen["text"] = prefix, beats[0]["text"]
                return [{"beat": beats[0], "duration": 3.5, "words": [], "audio": tmp / "cta.wav"}]
            def fake_render(its, images, w, h, slug, *, is_short, ass_name, end_cta=None):
                seen["n"], seen["images"] = len(its), len(images); return tmp / "o.mp4", {}
            with mock.patch.object(ss, "SCENES_DIR", tmp), mock.patch.object(ss, "_synthesize_items", side_effect=fake_syn), mock.patch.object(ss, "render_video", side_effect=fake_render):
                short = ss.build_story_short({"items": items, "slug": "s", "voice_map": {}}, [0, 1], 2, "hook", "banner", "Follow for part 2.")
            self.assertEqual((seen["n"], seen["images"]), (3, 3), "the CTA is a third item over the last picture")
            self.assertEqual(seen["prefix"], "short2_cta", "its own audio files, not story_beat_N")
            self.assertEqual(short["spoken_cta"], "Follow for part 2.")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_ctas_and_the_outro_are_never_cut_into_a_short(self):
        import src.story_shorts as ss
        items = [{"beat": {"type": "narration", "elements": ["curiosity"], "emotion": "calm"}, "duration": 5.0} for _ in range(20)]
        items[8]["beat"]["cta"] = "middle"; items[19]["beat"].update(outro=True, cta="end", jumpscare=True, elements=["fear"])
        seen = []
        with mock.patch.object(ss, "build_story_short", side_effect=lambda a, idxs, k, kind, cta=None, spoken=None: (seen.append((idxs, spoken)), {"path": Path("x"), "hook": "h", "duration": 20, "kind": kind, "beats": idxs})[1]):
            ss.build_story_shorts({"items": items}, 3, "banner", cta_seed="7|1", part_no=1)
        flat = [i for idxs, _ in seen for i in idxs]
        self.assertNotIn(8, flat); self.assertNotIn(19, flat)
        self.assertTrue(all(sp for _, sp in seen), "every Short gets a spoken closing line")

    def test_the_writer_is_asked_again_when_the_draft_sounds_like_a_machine(self):
        import src.story_writer as sw
        from tests.test_series import _episode
        cliche = _episode()
        for b in cliche["beats"][:12]: b["text"] = "A shiver ran down her spine and little did he know the silence was deafening."
        prompts = []
        def gen(prompt, temperature=0.95):
            prompts.append(prompt); return cliche if len(prompts) == 1 else _episode()
        with mock.patch.object(sw, "generate_json", side_effect=gen), mock.patch("src.pattern_analytics.suggest_next_pillar", return_value="locked_room"):
            story = sw.write_story("horror")
        self.assertEqual(len(prompts), 2); self.assertIn("stock horror phrases", prompts[1]); self.assertIsInstance(story, dict)

    def test_packaging_variants_change_the_metadata(self):
        from src.platform_metadata import build_long_posts
        story = {"genre": "horror", "universe_town": "X", "title_long": "I took a night shift.", "title": "t",
                 "title_options": {"rule": "They gave me four rules", "anomaly": "Something stood outside"}, "description": "A clerk. A door.",
                 "description_hook": "HOOK TEXT.", "engagement_question": "Who do you trust?", "premise": "A clerk locks in.", "tags": ["vault story"], "search_keywords": []}
        a = build_long_posts(story, None, series={"title": "S"}, part_no=1, mode="opening", formula="rule", desc_variant="question", tag_strategy="core")["youtube"]
        b = build_long_posts(story, None, series={"title": "S"}, part_no=1, mode="opening", formula="anomaly", desc_variant="teaser", tag_strategy="specific")["youtube"]
        self.assertTrue(a["title"].startswith("They gave me four rules")); self.assertTrue(b["title"].startswith("Something stood outside"))
        self.assertIn("Who do you trust?", a["description"].splitlines()[3]); self.assertIn("In this part: A clerk locks in.", b["description"])
        self.assertEqual(a["tags"][0], "asmr scary stories"); self.assertEqual(b["tags"][0], "asmr scary stories"); self.assertIn("vault story", b["tags"][:6])


@unittest.skipUnless(HAVE_FFMPEG, "ffmpeg required")
class VfxTests(unittest.TestCase):
    def test_vfx_are_assigned_to_the_right_beats(self):
        import src.story_pipeline as sp
        mk = lambda **b: {"beat": {"scene_id": b.pop("sid"), **b}, "duration": 6.0, "words": b.get("w", [])}
        items = [mk(sid=1), mk(sid=1, elements=["fear"]), mk(sid=2, elements=["suspense"]),
                 {"beat": {"scene_id": 3, "jumpscare": True, "sfx_trigger_word": "scream", "elements": ["fear"]}, "duration": 6.0,
                  "words": [{"word": "She", "start": 0.1, "end": 0.3}, {"word": "scream!", "start": 1.4, "end": 1.9}]}]
        v = sp.build_vfx(items)
        self.assertEqual(v[0], {}); self.assertEqual(v[1], {"flicker": True}); self.assertEqual(v[2], {"fade_in": True, "flicker": True})
        self.assertEqual(v[3], {"fade_in": True, "jumpscare_at": 1.4}, "timed to the word the sound effect hits on; a jumpscare is not flickered")
        with mock.patch.object(sp, "VFX_JUMPSCARE", False), mock.patch.object(sp, "VFX_FLICKER", False), mock.patch.object(sp, "VFX_SCENE_FADE", False):
            self.assertEqual(sp.build_vfx(items), [{}, {}, {}, {}])

    def test_the_clip_filters_are_valid_ffmpeg_and_the_flash_and_fade_are_visible(self):
        import src.video_builder as vb
        tmp = Path(tempfile.mkdtemp())
        try:
            img = tmp / "i.jpg"; Image.new("RGB", (320, 180), (70, 70, 70)).save(img)
            def luma_at(clip, t):
                f = tmp / "f.png"
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(t), "-i", str(clip), "-frames:v", "1", str(f)], check=True)
                return Image.open(f).convert("L").getpixel((160, 90))
            plain, flash, fade = tmp / "p.mp4", tmp / "f.mp4", tmp / "d.mp4"
            vb._ken_burns_clip(img, 48, plain, 320, 180, 0, None)
            vb._ken_burns_clip(img, 48, flash, 320, 180, 0, {"jumpscare_at": 0.5, "flicker": True})
            vb._ken_burns_clip(img, 48, fade, 320, 180, 0, {"fade_in": True})
            self.assertGreater(luma_at(flash, 0.52), luma_at(plain, 0.52) + 40, "the white flash at the jumpscare")
            self.assertLess(luma_at(fade, 0.0), luma_at(plain, 0.0) - 30, "a new scene fades up from black")
            self.assertAlmostEqual(luma_at(fade, 1.5), luma_at(plain, 1.5), delta=8)
            r = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", str(flash)], capture_output=True, text=True)
            self.assertEqual(int(r.stdout.strip()), 48, "the effects never change the clip's length")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_the_thumbnail_found_footage_look_changes_the_picture(self):
        import src.story_thumbnail as stt
        base = Image.new("RGB", (1280, 720), (90, 120, 90))
        cctv, poster = stt._film_look(base, "cctv"), stt._film_look(base, "poster")
        self.assertEqual(cctv.size, (1280, 720))
        self.assertLess(cctv.getpixel((5, 5))[0], base.getpixel((5, 5))[0], "vignette darkens the corner")
        self.assertGreater(abs(cctv.getpixel((640, 361))[1] - cctv.getpixel((640, 362))[1]) + abs(cctv.getpixel((640, 360))[1] - cctv.getpixel((640, 361))[1]), 0, "scanlines/grain")
        self.assertNotEqual(list(cctv.crop((600, 300, 640, 340)).getdata()), list(poster.crop((600, 300, 640, 340)).getdata()))


class WorkflowTests(unittest.TestCase):
    def test_the_queue_and_analytics_jobs_import_with_only_the_light_dependencies(self):
        """The queue / make-public / analytics jobs install only requests, Pillow and the Google API client: nothing they import at start-up
        may need speech, ML or Gemini libraries (that would fail the job on a clean runner)."""
        code = (
            "import sys, importlib.abc\n"
            "HEAVY = {'edge_tts','faster_whisper','numpy','torch','whisper','pydub','scipy','imageio','ctranslate2','onnxruntime','av'}\n"
            "class Block(importlib.abc.MetaPathFinder):\n"
            "    def find_spec(self, name, path, target=None):\n"
            "        if name.split('.')[0] in HEAVY or name == 'google.genai' or name.startswith('google.genai.'):\n"
            "            raise ImportError(name + ' is not installed in the light environment')\n"
            "sys.meta_path.insert(0, Block())\n"
            "import main_story, src.story_analytics_sync\n")
        root = Path(__file__).resolve().parent.parent
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=root, env={**os.environ, "PYTHONPATH": str(root)})
        self.assertEqual(r.returncode, 0, r.stderr[-600:])

    def test_the_commit_step_stages_the_database_even_when_the_other_data_files_do_not_exist_yet(self):
        """Production bug: `git add data/words.db data/end_screen_checklist.md ...` aborts with "fatal: pathspec did not match" when ONE path is
        missing (a first run has no checklist) — and then the database was not committed either. The step now adds one path at a time."""
        import yaml
        root = Path(__file__).resolve().parent.parent
        d = yaml.safe_load((root / ".github/workflows/run-story-bot.yml").read_text())
        step = next(st for job in d["jobs"].values() for st in job["steps"] if st.get("name", "").startswith("Commit DB"))
        tmp = Path(tempfile.mkdtemp())
        try:
            sh = lambda cmd: subprocess.run(["bash", "-c", cmd], cwd=tmp, capture_output=True, text=True)
            sh("git init -q . && git config user.email t@t && git config user.name t && mkdir -p data && echo db > data/words.db")
            r = sh(step["run"])
            files = sh("git show --name-only --pretty=format: HEAD").stdout.split()
            self.assertEqual(files, ["data/words.db"], (files, r.stderr[-300:]))
            self.assertNotIn("pathspec", r.stderr)            # (a push without a remote is expected to complain in this scratch repo)
            (tmp / "data" / "community").mkdir(); (tmp / "data" / "community" / "V1.jpg").write_bytes(b"x"); (tmp / "data" / "end_screen_checklist.md").write_text("- [ ] a\n")
            (tmp / "data" / "words.db").write_text("db2")
            sh(step["run"])
            files = set(sh("git show --name-only --pretty=format: HEAD").stdout.split())
            self.assertEqual(files, {"data/words.db", "data/end_screen_checklist.md", "data/community/V1.jpg"})
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_the_build_workflow_offers_make_public_and_passes_the_visibility_settings(self):
        import yaml
        root = Path(__file__).resolve().parent.parent
        d = yaml.safe_load((root / ".github/workflows/run-story-bot.yml").read_text())
        self.assertEqual((d.get("on") or d.get(True))["workflow_dispatch"]["inputs"]["command"]["options"], ["build", "publish-queue", "make-public"])
        text = (root / ".github/workflows/run-story-bot.yml").read_text()
        for needle in ("YT_VISIBILITY", "AUTO_PUBLIC", "data/community_posts.md", "data/end_screen_checklist.md", "REVIEW_MODE: ${{ vars.REVIEW_MODE || '0' }}"):
            self.assertIn(needle, text)
        self.assertNotIn("POLLINATIONS", text)

    def test_the_analytics_workflow_has_what_re_packaging_needs(self):
        import yaml
        root = Path(__file__).resolve().parent.parent
        d = yaml.safe_load((root / ".github/workflows/story-analytics.yml").read_text())
        step = next(s for s in d["jobs"]["sync"]["steps"] if s.get("name", "").startswith("Sync analytics"))
        for name in ("YT_REFRESH_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN", "AI_HORDE_API_KEY"):
            self.assertIn(name, step["env"])
        self.assertNotIn("POLLINATIONS_API_KEY", step["env"], "Pollinations is gone")
        self.assertIn("python -m src.story_analytics_sync", step["run"])
        self.assertTrue(any("fonts-dejavu" in s.get("run", "") for s in d["jobs"]["sync"]["steps"]), "thumbnails need a font")


if __name__ == "__main__":
    unittest.main()
