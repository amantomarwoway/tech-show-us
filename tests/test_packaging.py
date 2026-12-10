"""
Packaging and polish: monetization-safe titles, thumbnail rules (3 words, never repeating the title, CCTV look with REC
overlay, text that always fits), emotion-driven voice delivery, the voice EQ chain, the film look. No network, no keys.
"""
from tests import _offline  # noqa: F401  (blocks real network access in unit tests)
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

HAVE_FFMPEG = shutil.which("ffmpeg") is not None


class SafeWordsTests(unittest.TestCase):
    def test_risky_words_are_replaced_and_case_is_kept(self):
        from src.safety_words import safe_text
        self.assertEqual(safe_text("The Murder at the farm"), "The Incident at the farm")
        self.assertEqual(safe_text("I found a dead body"), "I found a missing person")
        self.assertEqual(safe_text("He killed them, blood everywhere"), "He vanished them, red stains everywhere")
        self.assertEqual(safe_text("A bloodhound barked"), "A bloodhound barked", "whole words only: 'bloodhound' is not 'blood'")
        self.assertEqual(safe_text(None), "")

    def test_titles_are_cut_for_phones_at_a_sentence_or_a_word(self):
        from src.safety_words import shorten_title
        self.assertEqual(shorten_title("I spent three hours breaking into a sealed panic room. What we found inside made no sense."),
                         "I spent three hours breaking into a sealed panic room.")
        t = shorten_title("I worked the night shift at a lonely gas station off Route nine and then everything changed")
        self.assertLessEqual(len(t), 58); self.assertTrue("I worked the night shift at a lonely gas station off Route nine and then".startswith(t))
        self.assertEqual(shorten_title("Short title"), "Short title")

    def test_thumbnail_text_is_three_words_safe_and_never_repeats_the_title(self):
        from src.safety_words import thumbnail_text
        title = "I took a night shift. They gave me 4 rules"
        self.assertEqual(thumbnail_text("rule four don't break it now", title), "RULE FOUR DON'T")
        out = thumbnail_text("night shift rules", title)          # every word is already in the title -> a stock curiosity line
        self.assertNotIn("NIGHT", out); self.assertNotIn("SHIFT", out); self.assertNotIn("RULES", out)
        from src.safety_words import FALLBACK_THUMBNAIL_TEXTS
        self.assertIn(out, FALLBACK_THUMBNAIL_TEXTS)
        self.assertEqual(thumbnail_text("", "x", "seed"), thumbnail_text("", "x", "seed"), "deterministic")
        self.assertEqual(thumbnail_text("the murder", "I was home"), "THE INCIDENT")

    def test_the_writer_applies_the_packaging_rules(self):
        from src.story_writer import _normalize_story
        story = {"characters": [], "title": "T", "title_long": "I witnessed a murder at the old mill. Nobody believed me when I called.",
                 "thumbnail_text": "witnessed a murder tonight now", "beats": [{"type": "narration", "text": "A line.", "visual_description": "x"}]}
        _normalize_story(story)
        self.assertNotIn("murder", story["title_long"].lower()); self.assertLessEqual(len(story["title_long"]), 58)
        self.assertNotIn("WITNESSED", story["thumbnail_text"]); self.assertLessEqual(len(story["thumbnail_text"].split()), 3)

    def test_the_prompt_demands_first_person_short_titles_and_non_repeating_thumbnail_text(self):
        import src.story_writer as sw
        seen = {}
        def gen(prompt, temperature=0.95):
            seen["p"] = prompt; raise RuntimeError("stop")
        with mock.patch.object(sw, "generate_json", side_effect=gen), mock.patch("src.pattern_analytics.suggest_next_pillar", return_value="locked_room"):
            with self.assertRaises(RuntimeError): sw.write_story("horror", max_retries=0)
        for needle in ("FIRST-PERSON", "AT MOST 55 characters", "NEVER repeat a word of the title", "found-footage", "murder / kill / suicide"):
            self.assertIn(needle, seen["p"])


class ThumbnailTests(unittest.TestCase):
    def test_styles_rotate_deterministically_and_only_cctv_gets_the_rec_overlay(self):
        import src.story_thumbnail as st
        names = {st.pick_style({"title": f"story {i}", "part_no": i})[0] for i in range(30)}
        self.assertEqual(names, {"cctv", "poster", "flashlight"}, "all three looks are used across stories")
        s = {"title": "x", "part_no": 2}
        self.assertEqual(st.pick_style(s), st.pick_style(s))
        t = st.rec_time(s); self.assertRegex(t, r"^0[1-4]:\d\d AM$")

    def test_the_text_always_fits_and_the_rec_overlay_changes_the_corner(self):
        import src.story_thumbnail as st
        tmp = Path(tempfile.mkdtemp()); base = tmp / "b.jpg"; Image.new("RGB", (1280, 720), (10, 20, 30)).save(base)
        try:
            wide = st._compose(base, "WHO WAS THAT", tmp / "w.jpg")
            with Image.open(wide) as im: self.assertEqual(im.size, (1280, 720))
            plain, rec = st._compose(base, "", tmp / "a.jpg"), st._compose(base, "", tmp / "b2.jpg", rec="03:12 AM")
            corner = lambda p: Image.open(p).convert("RGB").crop((780, 20, 1280, 100))      # the top-right strip
            a, b = list(corner(plain).getdata()), list(corner(rec).getdata())
            self.assertGreater(sum(1 for x, y in zip(a, b) if x != y), 200, "the REC dot and timestamp were drawn")
            self.assertTrue(any(r > 180 and g < 80 and bl < 80 for r, g, bl in b), "a red REC dot")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_the_prompt_carries_the_chosen_style(self):
        import src.story_thumbnail as st
        story = {"thumbnail_concept": "a lit diner window", "title": "t", "part_no": 1, "thumbnail_text": "NOT ALONE"}
        seen = {}
        def gen(prompt, name, w, h):
            seen["p"] = prompt; raise RuntimeError("stop")
        with mock.patch.object(st, "generate_scene_image", side_effect=gen):
            self.assertIsNone(st.build_story_thumbnail(story))
        self.assertIn("a lit diner window", seen["p"]); self.assertIn(st.pick_style(story)[1][:30], seen["p"]); self.assertIn("no text", seen["p"])


class VoiceDeliveryTests(unittest.TestCase):
    def test_delivery_follows_the_emotion_of_the_beat(self):
        from src.story_pipeline import voice_delivery
        from src import config as c
        calm = {"elements": ["curiosity"], "emotion": "calm"}
        self.assertEqual(voice_delivery(calm, True), (c.STORY_NARRATOR_RATE, c.STORY_NARRATOR_PITCH))
        self.assertEqual(voice_delivery(calm, False), ("+0%", "+0Hz"))
        tense = {"elements": ["fear"], "emotion": "dread"}
        self.assertEqual(voice_delivery(tense, True), (c.NARRATOR_TENSE_RATE, c.NARRATOR_TENSE_PITCH))
        self.assertEqual(voice_delivery({"emotion": "uneasy whisper"}, False), (c.DIALOGUE_TENSE_RATE, c.DIALOGUE_TENSE_PITCH))
        action = {"elements": ["excitement"], "emotion": "panic"}
        self.assertEqual(voice_delivery(action, True), (c.NARRATOR_ACTION_RATE, c.NARRATOR_ACTION_PITCH))
        self.assertEqual(voice_delivery({"jumpscare": True, "elements": ["fear"]}, False), (c.DIALOGUE_ACTION_RATE, c.DIALOGUE_ACTION_PITCH), "a jumpscare beat is fast, not slow")
        # tense is slower than calm, action faster than calm
        pct = lambda r: int(r.replace("%", ""))
        self.assertLess(pct(c.NARRATOR_TENSE_RATE), pct(c.STORY_NARRATOR_RATE)); self.assertGreater(pct(c.NARRATOR_ACTION_RATE), pct(c.STORY_NARRATOR_RATE))

    def test_every_beat_is_voiced_with_its_own_delivery(self):
        import src.story_pipeline as sp
        calls = []
        def tts(text, name, voice=None, rate="+0%", pitch="+0Hz"):
            calls.append((text, rate, pitch)); raise RuntimeError("stop after recording")
        beats = [{"type": "narration", "speaker": "narrator", "text": "calm", "emotion": "calm"},
                 {"type": "narration", "speaker": "narrator", "text": "scary", "elements": ["fear"]}]
        with mock.patch.object(sp, "synthesize_voiceover", side_effect=tts):
            sp._synthesize_items(beats, {})
        self.assertNotEqual(calls[0][1:], calls[1][1:])


@unittest.skipUnless(HAVE_FFMPEG, "ffmpeg required")
class AudioAndFilmTests(unittest.TestCase):
    def test_the_voice_chain_is_valid_ffmpeg_and_cuts_sub_bass_and_sibilance(self):
        from src.config import STORY_VOICE_CHAIN
        tmp = Path(tempfile.mkdtemp())
        try:
            def band_db(freq):
                src = tmp / f"s{freq}.wav"; out = tmp / f"o{freq}.wav"
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"sine=frequency={freq}:duration=1", "-ar", "48000", str(src)], check=True)
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-af", STORY_VOICE_CHAIN, str(out)], check=True)
                r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(out), "-af", "volumedetect", "-f", "null", "-"], capture_output=True, text=True).stderr
                return float(r.split("mean_volume:")[1].split("dB")[0])
            sub, warm, mid, sib = band_db(50), band_db(140), band_db(1000), band_db(7000)
            self.assertLess(sub, mid - 6, "sub-bass (50 Hz) is cut so TV speakers do not boom")
            self.assertGreater(warm, mid + 1.5, "chest warmth at 140 Hz")
            self.assertLess(sib, mid - 1.5, "the 'ess' region is softened")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_handheld_sway_is_per_clip_and_can_be_switched_off(self):
        import src.video_builder as vb
        a, b = vb._sway(0, "x"), vb._sway(1, "x")
        self.assertTrue(a.startswith("+") and "sin(on/" in a); self.assertNotEqual(a, b, "no two shots sway identically")
        with mock.patch.object(vb, "HANDHELD_SHAKE_PX", 0):
            self.assertEqual(vb._sway(0, "x"), "")

    def test_the_film_look_renders_and_changes_the_picture(self):
        import src.video_builder as vb
        from src.story_pipeline import _to_exact_wav
        tmp = Path(tempfile.mkdtemp())
        try:
            img = tmp / "i.jpg"; Image.new("RGB", (320, 180), (120, 80, 40)).save(img)        # a warm, saturated colour
            mp3 = tmp / "a.mp3"; subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=220:duration=2", "-c:a", "libmp3lame", str(mp3)], check=True)
            wav = _to_exact_wav(mp3)
            ass = tmp / "c.ass"
            ass.write_text("[Script Info]\nPlayResX: 320\nPlayResY: 180\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\nStyle: Default,DejaVu Sans,20,&H00FFFFFF,&H0000D7FF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,2,1,2,10,10,10,1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
            def corner_and_centre(path):
                f = tmp / "f.png"
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "0.5", "-i", str(path), "-frames:v", "1", str(f)], check=True)
                im = Image.open(f).convert("RGB"); self.px = (im.getpixel((3, 3)), im.getpixel((160, 90)))
                g = im.convert("L"); return g.getpixel((3, 3)), g.getpixel((160, 90))
            with mock.patch.object(vb, "TEMP_DIR", tmp):
                with mock.patch.object(vb, "FILM_LOOK", True):
                    on = vb.build_video([img], [wav], [2.0], ass, tmp, 320, 180, output_slug="on")
                with mock.patch.object(vb, "FILM_LOOK", False):
                    off = vb.build_video([img], [wav], [2.0], ass, tmp, 320, 180, output_slug="off")
            (c_off, m_off) = corner_and_centre(off); (c_on, m_on) = corner_and_centre(on)
            self.assertLess(c_on, c_off - 10, "the vignette darkens the corners")
            self.assertLess(abs(m_on - m_off), 6, "...and leaves the centre alone")
            corner_rgb, centre_rgb = self.px                                               # px of the film-look render? (last call = "off")
            with_look = corner_and_centre(on); (cr, cg, cb), (mr, mg, mb) = self.px
            self.assertLess(abs(cr / cg - mr / mg), 0.12, "the corner is darker but keeps its hue (luma-only darkening)")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
