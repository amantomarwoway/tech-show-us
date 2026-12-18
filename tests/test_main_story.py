"""
Wiring tests for main_story.py — the series show. Heavy stages (story generation, rendering) and every network
call are mocked; the REAL database, schedule, series planner, metadata builders and queue logic run.
Run:  python -m unittest discover -s tests -p "test_*.py" -v
"""
from tests import _offline  # noqa: F401  (blocks real network access in unit tests)
import contextlib
import json
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import main_story
import src.database as db
from src import schedule
from src.config import SHORTS_PER_EPISODE_BY_SLOT


def make_story(part_no: int, mode: str) -> dict:
    story = {"genre": "horror", "pillar": "locked_room", "title": f"The Steel Vault p{part_no}",
             "title_long": "I broke into a sealed panic room. Something was inside.", "description": "A clerk. A stranger. A door.",
             "universe_town": "Blackwood Pines, Oregon", "recurring_character_used": "", "tags": ["horror story"],
             "hook": "The bell rang at 3 AM.", "thumbnail_text": "DON'T LOOK", "premise": f"premise {part_no}",
             "part_no": part_no, "mode": mode,
             "characters": [{"name": "Sarah", "gender": "female", "role": "detective", "voice_note": "calm", "appearance": "40s, navy coat"}],
             "series_update": {"recap": f"recap after part {part_no}", "open_threads": ["who locked it?"], "cliffhanger": f"cliffhanger {part_no}"}}
    if mode == "opening":
        story["series"] = {"title": "The Steel Vault", "logline": "Locked in with it.", "planned_parts": 4, "arc": ["Part 1: a"], "setting": "Oregon"}
    return story


class MainStoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for d in ("output", "pending", "data"):
            (self.tmp / d).mkdir()
        self.long = self.tmp / "long.mp4"; self.long.write_bytes(b"L" * 2048)
        self.yt_ids = iter([f"YT{i}" for i in range(20)])
        self.build_calls, self.short_calls, self.yt_calls = [], [], []
        self.stack = contextlib.ExitStack()
        P = self.stack.enter_context
        P(mock.patch.object(db, "DB_PATH", self.tmp / "t.db"))
        for name, value in (("ROOT_DIR", self.tmp), ("PENDING_DIR", self.tmp / "pending"), ("OUTPUT_DIR", self.tmp / "output"),
                            ("CHECKLIST_PATH", self.tmp / "data" / "related_video_checklist.md")):
            P(mock.patch.object(main_story, name, value))
        self.topic = P(mock.patch.object(main_story, "pick_premise", return_value={"premise": "PREMISE-SEED", "source": "evergreen", "signal": "a night shift"}))
        self.research = P(mock.patch.object(main_story, "research_niche", return_value={"sample_size": 3, "suggested_tags": ["horror"]}))

        def fake_build(genre=None, premise="", research=None, pillar=None, *, series=None, part_no=1, mode="opening", planned_parts=0, next_label="", **kw):
            self.build_calls.append({"genre": genre, "premise": premise, "series": series, "part_no": part_no, "mode": mode, "planned": planned_parts, "next_label": next_label})
            return {"story": make_story(part_no, mode), "long_video_path": self.long,
                    "assets": {"slug": f"vault-p{part_no}", "voice_map": {"Sarah": "en-US-JennyNeural"}, "items": [], "appearances": {}}}
        self.build = P(mock.patch.object(main_story, "build_story_video", side_effect=fake_build))

        def fake_shorts(assets, n=2, cta_text=None, **kw):
            self.short_calls.append((n, cta_text))
            out = []
            for k in range(1, n + 1):
                f = self.tmp / f"short{len(self.short_calls)}_{k}.mp4"; f.write_bytes(b"S" * 1024)
                out.append({"path": f, "hook": f"Hook {k}.", "duration": 28.0, "kind": "hook" if k == 1 else "tension", "beats": [k]})
            return out
        self.shorts = P(mock.patch.object(main_story, "build_story_shorts", side_effect=fake_shorts))        # the fallback: cut from the episode
        self.scripted_calls = []
        def fake_scripted(assets, story, n, cta_text=None, **kw):
            self.scripted_calls.append((n, cta_text, kw))
            out = []
            for k in range(1, n + 1):
                f = self.tmp / f"scripted{len(self.scripted_calls)}_{k}.mp4"; f.write_bytes(b"S" * 1024)
                out.append({"path": f, "hook": f"The man at pump {k} died in March.", "duration": 27.0, "kind": "hook", "beats": [1, 2], "script": True})
            return out
        self.scripted = P(mock.patch.object(main_story, "build_scripted_shorts", side_effect=fake_scripted))
        self.thumb_path = self.tmp / "thumb.jpg"; self.thumb_path.write_bytes(b"J" * 50)
        self.thumb = P(mock.patch.object(main_story, "build_story_thumbnail", return_value=self.thumb_path))

        def fake_upload(path, title, desc, tags, **kw):
            vid = next(self.yt_ids); self.yt_calls.append({"id": vid, "title": title, "desc": desc, "tags": tags, "kw": kw}); return vid
        self.yt = P(mock.patch.object(main_story, "upload_video", side_effect=fake_upload))
        self.yt_thumb = P(mock.patch.object(main_story, "upload_thumbnail"))
        self.playlist = P(mock.patch.object(main_story, "ensure_playlist", return_value="PL1"))
        self.add_pl = P(mock.patch.object(main_story, "add_to_playlist"))
        self.append_desc = P(mock.patch.object(main_story, "append_to_description", return_value=True))
        fb, ig = main_story.facebook_publisher, main_story.instagram_publisher
        self.fb_long = P(mock.patch.object(fb, "publish_long_video", return_value="FB_LONG"))
        self.fb_reel = P(mock.patch.object(fb, "publish_reel", side_effect=lambda *a, **k: f"FB_R{self.fb_reel.call_count}"))
        P(mock.patch.object(fb, "is_configured", return_value=True)); P(mock.patch.object(ig, "is_configured", return_value=True))
        self.ig_reel = P(mock.patch.object(ig, "publish_reel", return_value="IG_REEL"))
        import src.community as community
        P(mock.patch.object(community, "COMMUNITY_MD", self.tmp / "data" / "community_posts.md")); P(mock.patch.object(community, "COMMUNITY_DIR", self.tmp / "data" / "community"))
        P(mock.patch ("src.community.ROOT_DIR", self.tmp))
        self.scene = self.tmp / "scene.jpg"; self.scene.write_bytes(b"I" * 64)
        P(mock.patch("src.visual_generator.generate_scene_image", return_value=self.scene))
        self.set_priv = P(mock.patch.object(main_story, "set_privacy", return_value=True))
        P(mock.patch.dict(os.environ, {"STORY_GENRE": "horror"}))
        db.init_db()
        self.now = datetime.now(timezone.utc)
        self.slot_index, self.slot_time = schedule.next_open_long_slot(self.now, force=True)

    def tearDown(self):
        self.stack.close(); shutil.rmtree(self.tmp, ignore_errors=True)

    def _build(self, review=False, force=True):
        with mock.patch.object(main_story, "REVIEW_MODE", review):
            return main_story.run_build(force=force)

    def _existing_series(self, parts_done=1, planned=4, slot_index=None):
        sid = db.create_series("The Steel Vault", "horror", "locked_room", planned, self.slot_index if slot_index is None else slot_index,
                               {"recap": "old recap", "voice_map": {"Sarah": "en-US-JennyNeural"}, "characters": [{"name": "Sarah", "gender": "female"}], "cliffhanger": "old"})
        db.update_series(sid, parts_done=parts_done, playlist_id="PLX")
        for part in range(1, parts_done + 1):
            db.record_story_upload(f"PREV{part}", f"t{part}", "locked_room", series_id=sid, part_no=part, slot_index=self.slot_index,
                                   publish_at=(self.slot_time - timedelta(days=7 * (parts_done - part + 1))).isoformat())
        return sid

    # -------------------------------------------------------------- a brand-new story
    def test_a_new_story_is_uploaded_unlisted_unscheduled_with_platform_specific_text(self):
        self.assertEqual(self._build(), 0)
        call = self.build_calls[0]
        self.assertEqual((call["series"], call["part_no"], call["mode"], call["genre"]), (None, 1, "opening", "horror"))
        self.assertEqual(call["premise"], "PREMISE-SEED", "a new story is built around the picked topic")
        yt = self.yt_calls[0]
        self.assertNotIn("publish_at", yt["kw"], "nothing is scheduled")
        self.assertEqual(yt["kw"]["privacy_status"], "unlisted")
        self.assertTrue(yt["title"].endswith("(Part 1) | ASMR Scary Story"), yt["title"])
        lines = yt["desc"].splitlines()
        self.assertIn("The Steel Vault — Part 1", lines[0]); self.assertIn("ASMR Scary Stories", lines[0])
        self.assertIn("Creepy ASMR Storytime", lines[1]); self.assertIn("Soft Spoken", lines[1])
        self.assertIn("https://www.youtube.com/playlist?list=PL1", yt["desc"])
        self.assertIn("Next: Part 2 premieres", yt["desc"])
        self.assertTrue({"asmr scary stories", "scary stories to fall asleep to"} <= set(yt["tags"][:6]), "search anchors lead the tags")
        self.assertEqual(self.playlist.call_count, 1, "ONE playlist for the whole channel")
        self.assertEqual(self.add_pl.call_args_list[0].args, ("PL1", yt["id"])); self.assertEqual(self.add_pl.call_count, 1)
        self.assertEqual(db.get_playlist("main"), "PL1")
        self.yt_thumb.assert_called_once_with(yt["id"], self.thumb_path)
        fb = self.fb_long.call_args
        self.assertTrue(fb.kwargs["published"]); self.assertNotIn("scheduled_time", fb.kwargs)
        self.assertNotEqual(fb.args[1], yt["title"], "Facebook gets its own title")
        self.assertIn("soft-spoken scary story (ASMR)", fb.args[1]); self.assertNotIn("youtu", fb.args[2]); self.assertLessEqual(fb.args[2].count("#"), 5)
        s = db.series_for_slot(self.slot_index)
        self.assertEqual((s["title"], s["planned_parts"], s["parts_done"], s["status"]), ("The Steel Vault", 4, 1, "active"))
        self.assertEqual(s["bible"]["voice_map"], {"Sarah": "en-US-JennyNeural"})
        ep = db.episodes_for_series(s["id"])[0]
        self.assertEqual((ep["part_no"], ep["slot_index"], ep["publish_at"]), (1, self.slot_index, self.slot_time.isoformat()))
        self.assertEqual(db.get_video(yt["id"])["visibility"], "unlisted")
        self.assertTrue(db.slot_taken("long", self.slot_time))

    def test_community_posts_and_the_end_screen_checklist_are_prepared(self):
        self._build()
        posts = db.get_community_posts()
        self.assertEqual([p["kind"] for p in posts], ["image", "poll", "question"])
        self.assertEqual(len(posts[1]["options"]) >= 2, True); self.assertTrue(posts[0]["image_path"])
        text = (self.tmp / "data" / "community_posts.md").read_text()
        for needle in ("IMAGE POST", "POLL", "QUESTION POST", "Options:", f"https://youtu.be/{self.yt_calls[0]['id']}"):
            self.assertIn(needle, text)
        self.assertFalse((self.tmp / "data" / "end_screen_checklist.md").exists(), "the first video has no previous video")
        self.yt_ids = iter([f"B{i}" for i in range(20)])
        self.yt.side_effect = lambda path, title, desc, tags, **kw: next(self.yt_ids)
        self.slot_index, self.slot_time = schedule.next_open_long_slot(self.now, force=True)
        self._build()
        self.append_desc.assert_any_call(self.yt_calls[0]["id"], "▶ Next video: https://youtu.be/B0")
        self.assertIn("End screen of https://youtu.be/", (self.tmp / "data" / "end_screen_checklist.md").read_text())

    def test_shorts_have_their_own_script_go_up_unlisted_and_wait_in_the_queue_for_facebook_and_instagram(self):
        self._build()
        want = SHORTS_PER_EPISODE_BY_SLOT[self.slot_index]
        n, banner, kw = self.scripted_calls[0]
        self.assertEqual((n, banner), (want, "FULL STORY: PART 1 ON YOUTUBE — HEY DARKY")); self.assertEqual(kw["part_no"], 1)
        self.shorts.assert_not_called()
        shorts = self.yt_calls[1:]
        self.assertEqual(len(shorts), want)
        for c in shorts:
            self.assertEqual(c["kw"]["privacy_status"], "unlisted"); self.assertNotIn("publish_at", c["kw"])
            self.assertTrue(c["title"].endswith("| ASMR Scary Story #Shorts"), c["title"])
            self.assertIn("died in March", c["title"], "the title is the Short's OWN hook")
            self.assertIn(f"https://youtu.be/{self.yt_calls[0]['id']}", c["desc"]); self.assertIn("related video", c["desc"].lower())
        self.fb_reel.assert_not_called(); self.ig_reel.assert_not_called()       # they go out one a day, from the queue
        queued = db.get_due_publish_items((self.now + timedelta(days=30)).isoformat())
        self.assertEqual(len(queued), want)
        times = [q["due_at"] for q in queued]
        self.assertEqual(times, sorted(times)); self.assertEqual(len({t[:10] for t in times}), want, "one Short per day")
        for item, c in zip(queued, shorts):
            res = json.loads(item["result"]); self.assertEqual(res["youtube"], c["id"]); self.assertNotIn("facebook", res)
            self.assertTrue((self.tmp / item["file_path"]).exists())
            posts = item["payload"]["posts"]
            self.assertIn("Follow", posts["facebook"]["description"]); self.assertIn("#asmr", posts["instagram"]["caption"])
            self.assertNotEqual(posts["facebook"]["description"], posts["instagram"]["caption"])
        with db.get_conn() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM story_videos WHERE kind='short'").fetchone()[0], want)
        text = (self.tmp / "data" / "related_video_checklist.md").read_text()
        self.assertEqual(text.count("- [ ] https://youtu.be/"), want)

    def test_when_the_scripts_fail_the_shorts_are_cut_from_the_episode_instead(self):
        self.scripted.side_effect = RuntimeError("model produced nothing valid")
        self.assertEqual(self._build(), 0)
        self.shorts.assert_called_once()
        self.assertEqual(len(self.yt_calls) - 1, SHORTS_PER_EPISODE_BY_SLOT[self.slot_index])

    # -------------------------------------------------------------- the next parts
    def test_the_next_part_continues_the_same_story_and_links_the_parts(self):
        sid = self._existing_series(parts_done=1)
        self._build()
        call = self.build_calls[0]
        self.assertEqual((call["part_no"], call["mode"], call["series"]["id"]), (2, "middle", sid))
        self.assertIsNone(call["genre"], "a continuation takes its genre from the series")
        yt = self.yt_calls[0]
        self.assertTrue(yt["title"].endswith("(Part 2) | ASMR Scary Story"))
        self.assertIn("Previous part: https://youtu.be/PREV1", yt["desc"]); self.assertIn("playlist?list=PL1", yt["desc"])
        self.assertEqual(self.add_pl.call_args_list[0].args, ("PL1", yt["id"]))
        self.append_desc.assert_called_once_with("PREV1", f"▶ Next video: https://youtu.be/{yt['id']}")
        s = db.get_series(sid)
        self.assertEqual((s["parts_done"], s["status"], s["bible"]["recap"]), (2, "active", "recap after part 2"))
        self.assertEqual(s["bible"]["voice_map"], {"Sarah": "en-US-JennyNeural"})
        self.assertEqual(self.build_calls[0]["next_label"].split()[0] in ("Wednesday", "Friday", "Sunday"), True)

    def test_the_finale_finishes_the_story_and_frees_its_slot(self):
        sid = self._existing_series(parts_done=3, planned=4)
        self._build()
        self.assertEqual((self.build_calls[0]["part_no"], self.build_calls[0]["mode"]), (4, "finale"))
        self.assertTrue(self.yt_calls[0]["title"].endswith("(Final Part) | ASMR Scary Story"))
        self.assertEqual(self.scripted_calls[0][1], "FULL STORY: FINAL PART ON YOUTUBE — HEY DARKY"); self.assertTrue(self.scripted_calls[0][2]["finale"])
        self.assertNotIn("Next: Part", self.yt_calls[0]["desc"])
        s = db.get_series(sid)
        self.assertEqual(s["status"], "finished"); self.assertIsNotNone(s["finished_at"])
        self.assertIsNone(db.series_for_slot(self.slot_index), "the slot is free: the next occurrence starts a NEW story")

    # -------------------------------------------------------------- visibility and safety
    def test_review_mode_uploads_private_and_posts_nothing_public(self):
        self._build(review=True)
        for c in self.yt_calls:
            self.assertEqual(c["kw"]["privacy_status"], "private")
        self.assertFalse(self.fb_long.call_args.kwargs["published"])
        self.fb_reel.assert_not_called(); self.ig_reel.assert_not_called()

    def test_yt_visibility_can_be_switched_to_public(self):
        with mock.patch.object(main_story, "YT_VISIBILITY", "public"):
            self._build()
        self.assertTrue(all(c["kw"]["privacy_status"] == "public" for c in self.yt_calls))

    def test_a_youtube_failure_creates_no_story_and_publishes_nothing_else(self):
        self.yt.side_effect = RuntimeError("quota exceeded")
        with self.assertRaises(RuntimeError): self._build()
        self.assertEqual(db.get_active_series(), [], "a failed upload must not leave an orphan series behind")
        self.fb_long.assert_not_called(); self.fb_reel.assert_not_called(); self.ig_reel.assert_not_called()
        self.assertFalse(db.slot_taken("long", self.slot_time), "the slot stays open: tomorrow's run retries it")

    def test_secondary_failures_never_stop_the_run(self):
        self.fb_long.side_effect = KeyError("start_offset")
        self.playlist.side_effect = RuntimeError("playlist api"); self.yt_thumb.side_effect = RuntimeError("thumb api")
        self.append_desc.side_effect = RuntimeError("desc api"); self.scene.unlink()
        self.assertEqual(self._build(), 0)
        self.assertEqual(db.series_for_slot(self.slot_index)["parts_done"], 1)
        self.assertEqual(len(db.get_due_publish_items((self.now + timedelta(days=30)).isoformat())), SHORTS_PER_EPISODE_BY_SLOT[self.slot_index])
        self.assertTrue((self.tmp / "output" / "last_run.json").exists())

    def test_nothing_is_built_when_no_slot_is_open(self):
        with mock.patch.object(schedule, "next_open_long_slot", return_value=None):
            self.assertEqual(self._build(force=False), 0)
        self.build.assert_not_called(); self.yt.assert_not_called()

    def test_an_unknown_genre_is_rejected_before_any_work(self):
        with mock.patch.dict(os.environ, {"STORY_GENRE": "romance"}):
            with self.assertRaises(ValueError): self._build()
        self.research.assert_not_called()

    def test_a_new_story_defaults_to_the_blended_genre(self):
        with mock.patch.dict(os.environ, {"STORY_GENRE": ""}):
            self._build()
        self.assertEqual(self.build_calls[0]["genre"], "blend")

    def test_topic_selection_is_for_new_stories_only_and_never_fatal(self):
        sid = self._existing_series(parts_done=1)
        self._build()
        self.topic.assert_not_called()                                    # a continuation follows its bible
        self.assertEqual(self.build_calls[0]["premise"], "")
        self.build_calls.clear(); self.topic.reset_mock()
        with mock.patch.dict(os.environ, {"STORY_PREMISE": "my own idea"}):
            db.update_series(sid, status="finished")                      # free the slot: the next run opens a new story
            self._build()
        self.topic.assert_not_called(); self.assertEqual(self.build_calls[0]["premise"], "my own idea", "STORY_PREMISE overrides the picker")
        self.build_calls.clear()
        self.topic.side_effect = RuntimeError("everything is down")
        with mock.patch.dict(os.environ, {"STORY_PREMISE": ""}):
            self.assertEqual(self._build(), 0)
        self.assertEqual(self.build_calls[0]["premise"], "", "a failed picker means the writer invents the premise itself")

    def test_research_failure_is_not_fatal(self):
        self.research.side_effect = RuntimeError("youtube api down")
        self.assertEqual(self._build(), 0)

    # -------------------------------------------------------------- make-public
    def test_make_public_flips_every_unlisted_video_and_remembers_it(self):
        self._build()
        ids = [c["id"] for c in self.yt_calls]
        self.assertEqual(main_story.run_make_public(), 0)
        self.assertEqual(sorted(c.args for c in self.set_priv.call_args_list), sorted((i, "public") for i in ids))
        self.assertTrue(all(db.get_video(i)["visibility"] == "public" for i in ids))
        self.set_priv.reset_mock(); main_story.run_make_public(); self.set_priv.assert_not_called()

    def test_a_failed_flip_is_retried_next_time_and_only_due_videos_are_flipped_when_asked(self):
        self._build()
        self.set_priv.return_value = False; main_story.run_make_public()
        self.assertTrue(all(v["visibility"] == "unlisted" for v in db.unlisted_videos()), "not recorded as public: it will be retried")
        self.set_priv.return_value = True; self.set_priv.reset_mock()
        long_id = self.yt_calls[0]["id"]
        db.update_video_fields(long_id, publish_at=(datetime.now(timezone.utc) - timedelta(hours=1)).isoformat())
        with db.get_conn() as c:
            c.execute("UPDATE story_videos SET publish_at = ? WHERE kind = 'short'", ((datetime.now(timezone.utc) + timedelta(days=3)).isoformat(),))
        main_story.run_make_public(only_due=True)
        self.assertEqual([c.args[0] for c in self.set_priv.call_args_list], [long_id], "the Shorts' slots are still ahead")

    # -------------------------------------------------------------- the queue (Facebook + Instagram reels, one a day)
    def _due_now(self):
        with db.get_conn() as c:
            c.execute("UPDATE publish_queue SET due_at = ?", ((datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat(),))

    def test_the_queue_posts_the_facebook_and_instagram_reels_at_the_due_time_without_re_uploading_youtube(self):
        self._build(); self._due_now()
        yt_before = self.yt.call_count
        with mock.patch.object(main_story, "REVIEW_MODE", False):
            main_story.run_publish_queue()
        want = SHORTS_PER_EPISODE_BY_SLOT[self.slot_index]
        self.assertEqual((self.fb_reel.call_count, self.ig_reel.call_count), (want, want))
        self.assertIn("Follow", self.fb_reel.call_args.args[1]); self.assertIn("link in bio", self.ig_reel.call_args.args[1])
        self.assertTrue(self.fb_reel.call_args.kwargs["published"]); self.assertNotIn("scheduled_time", self.fb_reel.call_args.kwargs)
        self.assertEqual(self.yt.call_count, yt_before, "no second upload to YouTube")
        self.assertEqual(db.get_due_publish_items(), [])
        self.assertFalse(any((self.tmp / "pending").iterdir()), "posted files are removed")
        self.fb_reel.reset_mock(); self.ig_reel.reset_mock(); main_story.run_publish_queue()
        self.fb_reel.assert_not_called(); self.ig_reel.assert_not_called()

    def test_auto_public_flips_due_videos_when_the_queue_runs(self):
        self._build(); self._due_now()
        long_id = self.yt_calls[0]["id"]
        db.update_video_fields(long_id, publish_at=(datetime.now(timezone.utc) - timedelta(hours=1)).isoformat())
        with mock.patch.object(main_story, "AUTO_PUBLIC", True), mock.patch.object(main_story, "REVIEW_MODE", False):
            main_story.run_publish_queue()
        self.assertIn(long_id, [c.args[0] for c in self.set_priv.call_args_list])
        self.set_priv.reset_mock()
        with mock.patch.object(main_story, "AUTO_PUBLIC", False):
            main_story.run_publish_queue()
        self.set_priv.assert_not_called()

    def test_queued_files_are_named_by_story_and_part_so_equal_titles_cannot_overwrite_each_other(self):
        sid = self._existing_series(parts_done=1)
        self._build()
        names = sorted(p.name for p in (self.tmp / "pending").iterdir())
        self.assertTrue(all(n.startswith(f"s{sid}-p2-short") for n in names), names)
        self.assertEqual(len(names), len(set(names)))

    def test_a_failed_reel_is_retried_without_duplicates(self):
        self._build(); self._due_now()
        want = SHORTS_PER_EPISODE_BY_SLOT[self.slot_index]
        self.ig_reel.return_value = None
        with mock.patch.object(main_story, "REVIEW_MODE", False):
            main_story.run_publish_queue()
        self.assertEqual(len(db.get_due_publish_items()), want, "still pending")
        self.ig_reel.return_value = "IG_REEL"; self.ig_reel.reset_mock(); self.fb_reel.reset_mock()
        with mock.patch.object(main_story, "REVIEW_MODE", False):
            main_story.run_publish_queue()
        self.assertEqual(self.ig_reel.call_count, want); self.assertEqual(db.get_due_publish_items(), [])
        self.fb_reel.assert_not_called()                                   # Facebook had succeeded the first time: never twice

    def test_a_missing_queued_file_is_marked_failed_not_crashed(self):
        self._build(); self._due_now()
        for f in (self.tmp / "pending").iterdir(): f.unlink()
        self.assertEqual(main_story.run_publish_queue(), 0)
        self.ig_reel.assert_not_called(); self.assertEqual(db.get_due_publish_items(), [])


if __name__ == "__main__":
    unittest.main()
