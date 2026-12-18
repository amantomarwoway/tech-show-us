"""
The blended story (crime + horror + mystery + suspense + thriller in ONE story, a genre change every 45-60 s, one familiar-place +
familiar-person + impossible-event promise), the hook doctor, the Shorts' own scripts, the genre-shift cues, the Community-tab planner,
make-public and the uploader calls. Language models, YouTube and the image services are replaced by fakes.
"""
from tests import _offline  # noqa: F401  (blocks real network access in unit tests)
import random
import shutil
import subprocess
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from PIL import Image

import src.database as db
import src.hooks as hooks
import src.shorts_writer as sw_
import src.story_writer as sw

HAVE_FFMPEG = shutil.which("ffmpeg") is not None


def beats(modes, words=60):
    return [{"type": "narration", "speaker": "narrator", "text": " ".join([f"w{i}x{j}" for j in range(words)]), "mode": m} for i, m in enumerate(modes)]


class BlendTests(unittest.TestCase):
    def test_a_valid_blend_visits_four_genres_and_never_stays_in_one_for_over_75_seconds(self):
        self.assertIsNone(sw.check_modes(beats(["horror", "horror", "crime", "crime", "mystery", "suspense", "thriller", "horror"])))
        self.assertIn("visits only 2", sw.check_modes(beats(["horror", "crime"] * 4)))
        self.assertIn("runs for over", sw.check_modes(beats(["horror"] * 4 + ["crime", "mystery", "suspense"])))
        self.assertIn('every beat needs "mode"', sw.check_modes(beats(["horror", None, "crime"])))
        self.assertIn("horror", sw.check_modes(beats(["horror"] * 4 + ["crime", "mystery", "suspense"])), "the message names the genre that overstayed")

    def test_the_last_resort_assigns_a_valid_pattern(self):
        bs = beats(["horror"] * 12)
        sw.assign_modes(bs)
        self.assertIsNone(sw.check_modes(bs)); self.assertGreaterEqual(len({b["mode"] for b in bs}), 4)

    def test_every_genre_change_gets_a_sound_cue_and_a_visual_flag_but_never_overrides_a_real_effect(self):
        st = {"beats": [{"text": "Rain fell.", "mode": "horror", "sfx_kind": "ambient"}, {"text": "Detective Cole arrived.", "mode": "crime", "sfx_kind": "ambient"},
                        {"text": "He ran!", "mode": "thriller", "sfx_kind": "action", "sfx_keyword": "door slam", "sfx_trigger_word": "ran"},
                        {"text": "Then silence.", "mode": "thriller", "sfx_kind": "ambient"}]}
        sw.apply_mode_cues(st)
        b = st["beats"]
        self.assertNotIn("genre_shift", b[0]); self.assertTrue(b[1]["genre_shift"])
        self.assertEqual((b[1]["sfx_keyword"], b[1]["sfx_kind"], b[1]["sfx_trigger_word"]), ("deep cinematic hit", "action", "Detective"))
        self.assertTrue(b[2]["genre_shift"]); self.assertEqual(b[2]["sfx_keyword"], "door slam", "a beat that already has an effect keeps it")
        self.assertNotIn("genre_shift", b[3])

    def test_normalization_fills_the_promise_the_community_fields_modes_and_whisper(self):
        story = {"genre": "blend", "title": "T", "title_long": "I took the night shift", "description": "A clerk. A door.", "premise": "p", "characters": [],
                 "promise": {"place": "a gas station", "person": "the night clerk"},
                 "community_poll": {"question": "Who lied?", "options": ["Cole", "the clerk"]},
                 "beats": [{"type": "narration", "text": "A.", "visual_description": "v", "mode": "Horror", "delivery": "whispered"},
                           {"type": "narration", "text": "B.", "visual_description": "v", "mode": "nonsense", "delivery": ""}]}
        sw._normalize_story(story)
        self.assertEqual(story["promise"], {"place": "a gas station", "person": "the night clerk", "incident": ""})
        self.assertEqual([b["mode"] for b in story["beats"]], ["horror", "horror"], "an invalid mode inherits the previous beat's")
        self.assertEqual([b["delivery"] for b in story["beats"]], ["whisper", "normal"])
        self.assertEqual(story["community_poll"]["options"], ["Cole", "the clerk"])
        self.assertTrue(story["community_post"]["text"]); story2 = {"title_long": "x", "beats": [], "community_poll": {"options": ["only one"]}}
        sw._normalize_story(story2); self.assertGreaterEqual(len(story2["community_poll"]["options"]), 2)

    def test_the_prompt_demands_the_promise_the_genre_shifts_the_asmr_voice_and_a_hook_that_names_the_place(self):
        seen = {}
        def gen(prompt, temperature=0.95):
            seen["p"] = prompt; raise RuntimeError("stop")
        with mock.patch.object(sw, "generate_json", side_effect=gen), mock.patch("src.pattern_analytics.suggest_next_pillar", return_value="locked_room"):
            with self.assertRaises(RuntimeError): sw.write_story(None, max_retries=0)
        p = seen["p"]
        for needle in ("ONE blended story", "FAMILIAR PLACE + A FAMILIAR PERSON + AN IMPOSSIBLE EVENT", "FIVE GENRES", "EVERY 45-60 SECONDS", "SOFT-SPOKEN, ASMR",
                       "BEAT 1 is ONE sentence of at most", "flash-forward", '"promise"', '"community_poll"', '"delivery": "normal"', "a FAMILIAR place"):
            self.assertIn(needle, p)

    def test_the_final_retry_repairs_the_genre_pattern_by_rule_instead_of_failing_the_run(self):
        from tests.test_series import _episode
        flat = _episode()
        for i, b in enumerate(flat["beats"]): b["mode"] = "horror"; b.setdefault("delivery", "normal")
        flat["genre"] = "blend"
        calls = []
        def gen(prompt, temperature=0.95):
            calls.append(1); return dict(flat, beats=[dict(b) for b in flat["beats"]])
        with mock.patch.object(sw, "generate_json", side_effect=gen), mock.patch("src.pattern_analytics.suggest_next_pillar", return_value="locked_room"), \
                mock.patch.object(sw, "check_elements", return_value=None), mock.patch.object(sw, "check_style", return_value=None):
            story = sw.write_story("blend", max_retries=1)
        self.assertEqual(len(calls), 2, "one rejected attempt with feedback, then the rule-based repair on the last")
        self.assertIsNone(sw.check_modes(story["beats"])); self.assertTrue(any(b.get("genre_shift") for b in story["beats"]))


class TopicTests(unittest.TestCase):
    def test_the_blended_premise_is_a_familiar_place_a_familiar_person_and_an_impossible_event(self):
        import src.topic_ideas as ti
        for seed in range(30):
            idea = ti.pick_premise("blend", None, rng=random.Random(seed), demand=lambda g: [], outliers=lambda ids, now=None: [])
            self.assertTrue(idea["premise"]); self.assertIn("FAMILIAR place", idea["premise"]) if idea["source"] != "seasonal" else None
        t = ti.familiar_triad(random.Random(1))
        self.assertIn(", where ", t); self.assertTrue(any(p in t.lower() for p in ti.PEOPLE)); self.assertTrue(any(pl in t for pl in ti.PLACES))


class HookTests(unittest.TestCase):
    def story(self):
        return {"promise": {"place": "a gas station", "person": "the night clerk", "incident": "the dead pay"},
                "beats": [{"text": "It was a dark and stormy night at the old gas station.", "type": "narration"}, {"text": "Nothing happened for a while.", "type": "narration"},
                          {"text": "Third.", "type": "narration"}]}

    def test_the_best_scoring_clean_opening_replaces_the_current_one(self):
        st = self.story()
        data = {"current_score": 4, "candidates": [{"pattern": "a", "beat1": "The man at pump four died in March.", "beat2": "He still pays in cash, and the receipt is dated tomorrow.", "score": 9},
                                                   {"pattern": "b", "beat1": "Why does the dead pay in cash?", "beat2": "x y z", "score": 10},       # a question: rejected
                                                   {"pattern": "c", "beat1": "A shiver ran down my spine at pump four.", "beat2": "Odd and odd.", "score": 10}]}   # a cliché: rejected
        with mock.patch.object(hooks, "generate_json", return_value=data):
            self.assertTrue(hooks.polish_hook(st))
        self.assertEqual(st["beats"][0]["text"], "The man at pump four died in March."); self.assertEqual(st["hook"], "The man at pump four died in March.")
        self.assertEqual(st["beats"][2]["text"], "Third.")

    def test_the_current_opening_wins_ties_and_any_failure_keeps_it(self):
        st = self.story(); original = [b["text"] for b in st["beats"]]
        with mock.patch.object(hooks, "generate_json", return_value={"current_score": 9, "candidates": [{"beat1": "The man at pump four died.", "beat2": "He pays.", "score": 9}]}):
            self.assertFalse(hooks.polish_hook(st))
        for bad in (RuntimeError("503"), ValueError("x")):
            with mock.patch.object(hooks, "generate_json", side_effect=bad):
                self.assertFalse(hooks.polish_hook(st))
        for junk in ("not a dict", {"candidates": "x"}, {"current_score": 1, "candidates": [{"score": "high"}]}):
            with mock.patch.object(hooks, "generate_json", return_value=junk):
                self.assertFalse(hooks.polish_hook(st))
        self.assertEqual([b["text"] for b in st["beats"]], original)
        self.assertFalse(hooks.polish_hook({"beats": []}))


def good_script(**over):
    sc = {"kind": "hook", "loop_note": "ends mid-thought, the hook completes it",
          "beats": [{"text": "The man at pump four died in March.", "visual_description": "a gas pump at night", "emotion": "dread", "delivery": "normal", "cta": False},
                    {"text": "Yet every night at three he pays in cash and the receipt is dated tomorrow.", "visual_description": "a hand on a counter", "emotion": "dread", "cta": False},
                    {"text": "Follow for the rest.", "visual_description": "a dark road", "emotion": "calm", "cta": True},
                    {"text": "Last night I counted the bills and every one of them was warm, and then the register started to print a name, mine, and the door chimed even though", "visual_description": "a register", "emotion": "panic", "delivery": "whisper", "cta": False}]}
    sc.update(over)
    return sc


class ShortsScriptTests(unittest.TestCase):
    def test_a_good_script_passes_and_each_rule_is_enforced_with_a_clear_message(self):
        self.assertIsNone(sw_.validate_script(good_script()))
        check = lambda mutate: sw_.validate_script(mutate(good_script()))
        def hook(sc): sc["beats"][0]["text"] = "Why did the man at pump four die in March, and why does he keep paying?"; return sc
        def cta_last(sc): sc["beats"][2]["cta"], sc["beats"][3]["cta"] = False, True; return sc
        def two_cta(sc): sc["beats"][1]["cta"] = True; return sc
        def finished(sc): sc["beats"][3]["text"] = "Last night I counted the bills and every one of them was warm and that was the end of it."; return sc
        def short(sc): sc["beats"] = sc["beats"][:2]; return sc
        def long_(sc): sc["beats"][1]["text"] = " ".join(["word"] * 120); return sc
        def cliche(sc): sc["beats"][1]["text"] = "A shiver ran down my spine, little did he know, the silence was deafening at the pump every night."; return sc
        self.assertIn("hook", check(hook)); self.assertIn("first or the last", check(cta_last)); self.assertIn("exactly one", check(two_cta))
        self.assertIn("unfinished", check(finished)); self.assertIn("4-8 beats", check(short)); self.assertIn("spoken words", check(long_)); self.assertIn("stock", check(cliche))
        ell = good_script(); ell["beats"][3]["text"] = ell["beats"][3]["text"].rsplit(",", 1)[0] + "..."
        self.assertIsNone(sw_.validate_script(ell), "an ellipsis is a valid unfinished ending")

    def test_scripts_are_normalized_into_beats_the_pipeline_can_voice_and_picture(self):
        n = sw_._normalize(good_script(), 1)
        self.assertEqual(n["hook"], "The man at pump four died in March."); self.assertEqual(n["index"], 1)
        b = n["beats"]
        self.assertEqual([x["cta"] for x in b], [None, None, "short", None]); self.assertEqual(b[3]["delivery"], "whisper")
        self.assertTrue(all(x["type"] == "narration" and x["speaker"] == "narrator" and x["visual_description"] for x in b))
        self.assertEqual([x["scene_id"] for x in b], [1, 1, 2, 2])

    def test_the_prompt_asks_for_the_hook_the_loop_the_cta_placement_and_the_promise(self):
        seen = []
        def gen(prompt, temperature=0.95):
            seen.append(prompt); return {"shorts": [good_script(), good_script()]}
        story = {"promise": {"place": "a gas station", "person": "the night clerk", "incident": "the dead pay"}, "characters": [{"name": "Sarah"}]}
        with mock.patch.object(sw_, "generate_json", side_effect=gen):
            scripts = sw_.write_shorts(story, n=2, series_title="The Night Clerk", part_label="Part 2", part_no=2, brief="Hooks under 8 words did best.")
        self.assertEqual(len(scripts), 2)
        for needle in ("DIFFERENT standalone Shorts", "a gas station", "the night clerk", "the dead pay", "at most 9 words", "THE LOOP", "UNFINISHED",
                       "placed WHERE IT WORKS BEST", "NEVER the first or the last beat", "Follow for part 3", "followers and subscribers", "Hooks under 8 words did best", "Sarah"):
            self.assertIn(needle, seen[0])

    def test_invalid_scripts_are_fed_back_once_and_a_total_failure_raises_so_the_caller_can_fall_back(self):
        bad = good_script(); bad["beats"][3]["text"] = bad["beats"][3]["text"].rsplit(",", 1)[0] + "."
        prompts = []
        def gen(prompt, temperature=0.95):
            prompts.append(prompt); return {"shorts": [bad]} if len(prompts) == 1 else {"shorts": [good_script()]}
        with mock.patch.object(sw_, "generate_json", side_effect=gen):
            out = sw_.write_shorts({"promise": {}}, n=1, series_title="S", part_label="Part 1", part_no=1)
        self.assertEqual(len(out), 1); self.assertIn("REJECTED", prompts[1]); self.assertIn("unfinished", prompts[1])
        with mock.patch.object(sw_, "generate_json", return_value={"shorts": [bad]}):
            with self.assertRaises(RuntimeError): sw_.write_shorts({"promise": {}}, n=2, series_title="S", part_label="Part 1", part_no=1)

    def test_a_scripted_short_is_voiced_pictured_and_rendered_on_its_own(self):
        import src.story_shorts as ss
        tmp = Path(tempfile.mkdtemp())
        try:
            synth, imgs, rendered = [], [], {}
            def fake_syn(bs, voice_map, prefix="story_beat"):
                synth.append((prefix, [b["text"] for b in bs]))
                return [{"beat": b, "duration": 5.0, "words": [], "audio": tmp / f"{prefix}{i}.wav"} for i, b in enumerate(bs)]
            def fake_img(prompt, name, w, h):
                imgs.append((name, w, h)); p = tmp / f"{name}.jpg"; Image.new("RGB", (w, h)).save(p); return p
            def fake_render(items, images, w, h, slug, *, is_short, ass_name, end_cta=None):
                rendered.update(n=len(items), images=len(images), slug=slug, banner=end_cta, short=is_short); return tmp / "o.mp4", {}
            story = {"promise": {}, "beats": [{"bgm_keyword": "soft rain"}], "characters": []}
            with mock.patch.object(ss, "write_shorts", create=True), mock.patch("src.shorts_writer.write_shorts", return_value=[sw_._normalize(good_script(), 1), sw_._normalize(good_script(), 2)]), \
                    mock.patch.object(ss, "_synthesize_items", side_effect=fake_syn), mock.patch.object(ss, "render_video", side_effect=fake_render), \
                    mock.patch("src.visual_generator.generate_scene_image", side_effect=fake_img):
                out = ss.build_scripted_shorts({"slug": "ep", "voice_map": {}}, story, 2, "FULL STORY", series_title="S", part_label="Part 1", part_no=1)
            self.assertEqual(len(out), 2); self.assertTrue(all(s["script"] for s in out))
            self.assertEqual([p for p, _ in synth], ["short1_beat", "short2_beat"], "their own audio files")
            self.assertLessEqual(len({n for n, _, _ in imgs if n.startswith("short1_")}), 3, "at most 3 pictures per Short")
            self.assertTrue(all((w, h) == (1080, 1920) for _, w, h in imgs)); self.assertEqual((rendered["short"], rendered["banner"]), (True, "FULL STORY"))
            self.assertEqual(out[0]["spoken_cta"], "Follow for the rest.")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class CommunityAndPublishTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.p = mock.patch.object(db, "DB_PATH", self.tmp / "t.db"); self.p.start(); db.init_db()

    def tearDown(self):
        self.p.stop(); shutil.rmtree(self.tmp, ignore_errors=True)

    def test_three_posts_are_planned_around_release_day_stored_and_written_to_a_checklist(self):
        import src.community as cm
        story = {"engagement_question": "Who lied?", "community_post": {"text": "A door that should be locked.", "image_concept": "a motel door"},
                 "community_poll": {"question": "Who is lying?", "options": ["Cole", "the clerk", "nobody"]}}
        with mock.patch.object(cm, "COMMUNITY_MD", self.tmp / "c.md"), mock.patch.object(cm, "COMMUNITY_DIR", self.tmp / "img"), mock.patch.object(cm, "ROOT_DIR", self.tmp):
            posts = cm.plan_posts(story, video_id="V1", series_title="S", part_label="Part 2", release=date(2026, 12, 18))
            self.assertEqual([(p["kind"], p["post_on"].isoformat()) for p in posts], [("image", "2026-12-18"), ("poll", "2026-12-19"), ("question", "2026-12-20")])
            img = self.tmp / "src.jpg"; Image.new("RGB", (64, 64)).save(img)
            ids = cm.save_posts(posts, "V1", "S — Part 2", make_image=lambda concept, name: img)
        self.assertEqual(len(ids), 3)
        rows = db.get_community_posts("V1")
        self.assertEqual([r["status"] for r in rows], ["todo"] * 3); self.assertEqual(rows[1]["options"], ["Cole", "the clerk", "nobody"]); self.assertTrue(rows[0]["image_path"])
        md = (self.tmp / "c.md").read_text()
        self.assertIn("- [ ] **POLL**", md); self.assertIn("Options: Cole | the clerk | nobody", md); self.assertIn("https://youtu.be/V1", md)
        db.mark_community_post_posted(ids[0]); self.assertEqual(len(db.get_community_posts(status="todo")), 2)

    def test_an_image_failure_leaves_a_text_only_post(self):
        import src.community as cm
        with mock.patch.object(cm, "COMMUNITY_MD", self.tmp / "c.md"), mock.patch.object(cm, "ROOT_DIR", self.tmp):
            posts = cm.plan_posts({"community_post": {"image_concept": "x"}}, video_id="V2", series_title="S", part_label="Part 1", release=date(2026, 1, 1))
            cm.save_posts(posts, "V2", "S", make_image=lambda *a: (_ for _ in ()).throw(RuntimeError("image sources down")))
        self.assertIsNone(db.get_community_posts("V2")[0]["image_path"])

    def test_unlisted_videos_are_found_oldest_first_and_only_the_due_ones_on_request(self):
        from datetime import datetime, timedelta, timezone
        now = datetime(2026, 12, 10, tzinfo=timezone.utc)
        for vid, days, vis in (("A", -3, "unlisted"), ("B", 2, "unlisted"), ("C", -1, "public"), ("D", -2, "private")):
            db.record_story_upload(vid, vid, "p", publish_at=(now + timedelta(days=days)).isoformat(), visibility=vis)
        self.assertEqual([v["video_id"] for v in db.unlisted_videos()], ["A", "B"])
        self.assertEqual([v["video_id"] for v in db.unlisted_videos(due_before=now)], ["A"])
        self.assertEqual(db.last_long_video(exclude="D")["video_id"], "C")

    def test_set_privacy_resends_the_status_and_drops_a_pending_schedule(self):
        import src.youtube_uploader as yu
        yt = mock.MagicMock()
        yt.videos().list().execute.return_value = {"items": [{"status": {"privacyStatus": "private", "publishAt": "2026-12-20T01:00:00Z", "selfDeclaredMadeForKids": False, "embeddable": True}}]}
        with mock.patch.object(yu, "_get_youtube_client", return_value=yt):
            self.assertTrue(yu.set_privacy("V", "public"))
        body = yt.videos().update.call_args.kwargs["body"]
        self.assertEqual(body["status"], {"privacyStatus": "public", "selfDeclaredMadeForKids": False, "embeddable": True})
        with mock.patch.object(yu, "_get_youtube_client", side_effect=RuntimeError("down")):
            self.assertFalse(yu.set_privacy("V", "public"))
        with self.assertRaises(ValueError): yu.set_privacy("V", "everyone")


@unittest.skipUnless(HAVE_FFMPEG, "ffmpeg required")
class GenreShiftVfxTests(unittest.TestCase):
    def test_a_genre_change_is_a_visible_flash_cut_and_the_beats_get_the_flag(self):
        import src.story_pipeline as sp
        import src.video_builder as vb
        items = [{"beat": {"scene_id": 1, "mode": "horror"}, "duration": 6.0}, {"beat": {"scene_id": 1, "mode": "crime", "genre_shift": True}, "duration": 6.0}]
        self.assertEqual(sp.build_vfx(items)[1], {"shift": True}); self.assertEqual(sp.build_vfx(items)[0], {})
        tmp = Path(tempfile.mkdtemp())
        try:
            img = tmp / "i.jpg"; Image.new("RGB", (320, 180), (70, 70, 70)).save(img)
            def luma(clip, t):
                f = tmp / "f.png"
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(t), "-i", str(clip), "-frames:v", "1", str(f)], check=True)
                return Image.open(f).convert("L").getpixel((160, 90))
            plain, shift = tmp / "p.mp4", tmp / "s.mp4"
            vb._ken_burns_clip(img, 48, plain, 320, 180, 0, None); vb._ken_burns_clip(img, 48, shift, 320, 180, 0, {"shift": True})
            self.assertGreater(luma(shift, 0.0), luma(plain, 0.0) + 30, "a bright flash on the first frames of the new genre")
            self.assertAlmostEqual(luma(shift, 1.0), luma(plain, 1.0), delta=6)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_the_glitch_and_spotlight_thumbnails_break_the_pattern(self):
        import src.story_thumbnail as stt
        base = Image.effect_noise((1280, 720), 30).convert("RGB")
        glitch, spot, plain = stt._film_look(base, "glitch"), stt._film_look(base, "spotlight"), stt._film_look(base, "poster")
        self.assertEqual(glitch.size, spot.size)
        centre, corner = spot.getpixel((845, 345)), spot.getpixel((20, 20))
        self.assertGreater(sum(centre), sum(corner) + 60, "one lit spot in a dark frame")
        ring = [spot.getpixel((x, 345)) for x in range(1074, 1094)]
        self.assertTrue(any(r > 180 and g < 90 and b < 90 for r, g, b in ring), "ringed in red")
        self.assertNotEqual(list(glitch.crop((0, 100, 1280, 700)).getdata())[:5000], list(plain.crop((0, 100, 1280, 700)).getdata())[:5000])


if __name__ == "__main__":
    unittest.main()
