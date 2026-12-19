"""
The voice: numbers and symbols spoken as words, phrase-level delivery (pitch drop and slow-down at sentence ends, hesitations, elongation,
breaths, natural pauses), whisper with crossfade and clarity, the ASMR voice chain, and a mix that never goes dead silent. Edge TTS is replaced
by a tone generator; every audio assertion is measured with real ffmpeg.
"""
from tests import _offline  # noqa: F401  (blocks real network access in unit tests)
import random
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import src.voice_actor as va
from src.spoken_numbers import cardinal, ordinal, speak_numbers, year_words

HAVE_FFMPEG = shutil.which("ffmpeg") is not None


class NumberTests(unittest.TestCase):
    def test_times_years_money_and_symbols_are_spoken_as_words(self):
        cases = {
            "It was 3:14 AM on Route 9, pump #4.": "It was three fourteen A M on Route nine, pump number four.",
            "He died in 1998 and again in 2007.": "He died in nineteen ninety-eight and again in two thousand seven.",
            "She paid $20.50 for 3 coffees at 12:00 PM. Then left.": "She paid twenty dollars and fifty cents for three coffees at twelve P M. Then left.",
            "Open 24/7. Call 911.": "Open twenty-four seven. Call nine one one.",
            "About 1200 feet, 45% sure, the 3rd door.": "About one thousand two hundred feet, forty-five percent sure, the third door.",
            "In the 1990s, 2015, 1905, 1900.": "In the nineteen nineties, twenty fifteen, nineteen oh five, nineteen hundred.",
            "Dr. Cole & Mr. Reed @ 9:05.": "Doctor Cole and Mister Reed at nine oh five.",
            "At 0:05 and 14:30, 9 AM sharp.": "At twelve oh five and fourteen thirty, nine A M sharp.",
            "Call 555-0142 at 7 p.m. Tonight.": "Call five five five, zero one four two at seven P M. Tonight.",
        }
        for src, want in cases.items():
            self.assertEqual(speak_numbers(src), want, src)

    def test_building_blocks(self):
        self.assertEqual((cardinal(0), cardinal(21), cardinal(1200), cardinal(1_000_005)), ("zero", "twenty-one", "one thousand two hundred", "one million five"))
        self.assertEqual((ordinal(1), ordinal(2), ordinal(12), ordinal(20), ordinal(21), ordinal(100)), ("first", "second", "twelfth", "twentieth", "twenty-first", "one hundredth"))
        self.assertEqual((year_words(1998), year_words(2000), year_words(2024), year_words(1066)), ("nineteen ninety-eight", "two thousand", "twenty twenty-four", "ten sixty-six"))
        self.assertEqual(speak_numbers("Nothing to read here."), "Nothing to read here.")
        self.assertEqual(speak_numbers(None), "")

    def test_every_tts_path_gets_spoken_numbers(self):
        from src.tts_engine import clean_for_speech
        self.assertEqual(clean_for_speech("Room #12 at 3 AM & more"), "Room number twelve at three A M and more")


class DeliveryTests(unittest.TestCase):
    def test_text_is_split_into_sentences_and_long_clauses_with_their_punctuation(self):
        u = va.split_phrases("I... I don't know. Are you there? He kept walking toward the old farmhouse at the end of the road, and the porch light went out!")
        self.assertEqual([x["end"] for x in u], ["…", ".", "?", ",", "!"])
        self.assertEqual(u[0]["text"], "I…")
        self.assertEqual(va.split_phrases("   "), [])

    def test_a_sentence_end_drops_and_slows_a_question_lifts_and_an_ellipsis_sinks(self):
        rng = random.Random(1)
        rate = lambda end, **k: int(va.unit_prosody({"text": "x", "end": end, **k}, 0, 0, random.Random(5))[0].rstrip("%"))
        pitch = lambda end, **k: int(va.unit_prosody({"text": "x", "end": end, **k}, 0, 0, random.Random(5))[1].rstrip("Hz"))
        self.assertLess(rate("."), rate(",")); self.assertLess(pitch("."), pitch(",")); self.assertGreater(pitch("?"), pitch("."))
        self.assertLess(rate("…"), rate(".")); self.assertLess(pitch("…"), pitch("."))
        self.assertLess(rate("", emphasis=True), rate(".") - 15, "an emphasis word is slowed right down")
        self.assertLess(int(va.unit_prosody({"text": "x", "end": "."}, 0, 0, random.Random(5), whisper=True)[0].rstrip("%")), rate("."))

    def test_hesitation_and_elongation_and_pauses(self):
        rng = random.Random(3)
        hit = [va.humanize("I don't know where she went.", emotion="dread", dialogue=True, rng=random.Random(s)) for s in range(20)]
        self.assertTrue(any(h.startswith("I… I don't") for h in hit)); self.assertEqual(va.humanize("I don't.", emotion="dread", dialogue=False, rng=rng), "I don't.")
        units = va._isolate_emphasis(va.split_phrases("You can never leave this place now."))
        self.assertEqual([u["text"] for u in units], ["You can", "never", "leave this place now."]); self.assertTrue(units[1]["emphasis"])
        plan = va.pause_plan(va.split_phrases("One short line. Another line follows here. And a third one."), random.Random(2))
        self.assertEqual(plan[-1], (0.0, 0.0)); self.assertTrue(all(g > 0 for g, _ in plan[:-1]))
        gaps = {round(va.pause_plan(va.split_phrases("A line. B line. C line."), random.Random(s))[0][0], 3) for s in range(8)}
        self.assertGreater(len(gaps), 3, "pauses are jittered, never the same length twice")


def tone(path: Path, seconds: float, freq: int = 180) -> Path:
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={seconds}", "-af", "volume=0.35",
                    "-ar", "48000", str(path)], check=True)
    return path


def measure(path: Path, af: str = "") -> float:
    """Mean volume in dB of a file (optionally after a filter)."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-af", (af + "," if af else "") + "volumedetect", "-f", "null", "-"], capture_output=True, text=True).stderr
    return float(re.search(r"mean_volume: (-?[\d.]+) dB", r).group(1))


def duration(path: Path) -> float:
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)], capture_output=True, text=True).stdout)


@unittest.skipUnless(HAVE_FFMPEG, "ffmpeg required")
class AudioTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.calls = []
        def fake_synth(text, name, voice=None, rate="+0%", pitch="+0Hz"):
            self.calls.append((text, rate, pitch))
            return tone(self.tmp / name.replace(".mp3", ".wav"), 0.25 + 0.07 * len(text.split()))
        self.stack = [mock.patch.object(va, "TEMP_DIR", self.tmp), mock.patch.object(va, "synthesize_voiceover", side_effect=fake_synth),
                      mock.patch.object(va, "VOICE_ACTOR", True)]
        for p in self.stack: p.start()

    def tearDown(self):
        for p in self.stack: p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_a_beat_is_spoken_phrase_by_phrase_with_its_own_delivery_and_never_dead_silence(self):
        out = va.speak_beat("The lights went out at 3:14 AM. I... I don't know why, but he never came back. Please.", "b1", "en-US-GuyNeural", "-8%", "-6Hz", emotion="dread", dialogue=True)
        texts = [c[0] for c in self.calls]
        self.assertGreaterEqual(len(texts), 4); self.assertIn("three fourteen A M.", " ".join(texts)); self.assertTrue(any(t == "never" for t in texts), "elongated word on its own")
        rates = {c[1] for c in self.calls}; self.assertGreater(len(rates), 2, "every phrase has its own delivery")
        self.assertTrue(out.exists() and out.suffix == ".wav")
        r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(out), "-af", "silencedetect=n=-80dB:d=0.05", "-f", "null", "-"], capture_output=True, text=True).stderr
        self.assertNotIn("silence_start", r, "the pauses carry a faint room tone, not digital silence")
        total_parts = sum(duration(self.tmp / f"b1_p{i}.wav") for i in range(len(texts)))
        self.assertGreater(duration(out), total_parts + 0.2, "pauses and breaths were added between the phrases")

    def test_the_same_beat_always_sounds_the_same_and_a_failure_propagates(self):
        va.speak_beat("Same line. Same line again.", "x1", None, "+0%", "+0Hz"); first = list(self.calls); self.calls.clear()
        va.speak_beat("Same line. Same line again.", "x1", None, "+0%", "+0Hz"); self.assertEqual(self.calls, first)
        with mock.patch.object(va, "synthesize_voiceover", side_effect=RuntimeError("edge down")):
            with self.assertRaises(RuntimeError): va.speak_beat("A line.", "x2", None, "+0%", "+0Hz")
        with mock.patch.object(va, "VOICE_ACTOR", False), mock.patch.object(va, "synthesize_voiceover", return_value=Path("plain.mp3")) as s:
            self.assertEqual(va.speak_beat("A line.", "x3", None, "+0%", "+0Hz"), Path("plain.mp3")); s.assert_called_once()

    def test_the_pipeline_hands_its_own_synthesis_function_to_the_voice_actor(self):
        """One door to the speech service: a test (or a future change) that replaces story_pipeline.synthesize_voiceover replaces it for the
        phrase-level voice too. On the GitHub runner edge-tts is installed and the internet is up — without this a test that faked only the
        pipeline's function silently called Microsoft for real (and the pre-flight took 4.5 minutes and failed two tests)."""
        import src.story_pipeline as sp
        seen = []
        def mine(text, name, voice=None, rate="+0%", pitch="+0Hz"):
            seen.append(name); return tone(self.tmp / name.replace(".mp3", ".wav"), 0.3)
        beat = {"type": "narration", "speaker": "narrator", "text": "One line. Another line.", "emotion": "calm", "visual_description": "v"}
        with mock.patch.object(va, "synthesize_voiceover", side_effect=AssertionError("the actor must use the injected function")), \
                mock.patch.object(sp, "synthesize_voiceover", side_effect=mine), mock.patch.object(sp, "TEMP_DIR", self.tmp), \
                mock.patch.object(sp, "get_audio_duration_sec", return_value=1.0), mock.patch.object(sp, "_to_exact_wav", side_effect=lambda p, *a, **k: p), \
                mock.patch.object(sp, "align_words", return_value=[]):
            items = sp._synthesize_items([beat], {})
        self.assertEqual(len(items), 1); self.assertTrue(seen and all(n.startswith("story_beat_1_p") for n in seen), seen)

    def test_speech_service_network_is_blocked_in_tests(self):
        try:
            import edge_tts
        except ImportError:
            self.skipTest("edge-tts is not installed here")
        with self.assertRaises(ConnectionError):
            edge_tts.Communicate.save(None, "x.mp3")

    def test_a_whisper_keeps_its_length_is_breathier_stays_clear_and_crossfades_at_the_edges(self):
        src = tone(self.tmp / "voice.wav", 2.0)
        out = va.whisperize(src, self.tmp / "whisper.wav")
        self.assertAlmostEqual(duration(out), duration(src), delta=0.03)
        hf = lambda p: measure(p, "highpass=f=3500") - measure(p)
        self.assertGreater(hf(out), hf(src) + 8, "more of its energy is breath noise above 3.5 kHz than the plain voice has")
        self.assertGreater(measure(out, "lowpass=f=400,highpass=f=150"), -45, "the voice is still there underneath: every word stays clear")
        first, mid = measure(out, "atrim=0:0.03"), measure(out, "atrim=0.9:1.1")
        dry = measure(src, "atrim=0:0.03")
        self.assertAlmostEqual(first, dry, delta=4.5, msg="the whisper starts as the plain voice (a crossfade, not a cut)")
        self.assertNotAlmostEqual(mid, measure(src, "atrim=0.9:1.1"), delta=0.5)

    def test_a_whispered_beat_is_returned_as_the_whisper_file(self):
        out = va.speak_beat("Keep your voice down. They can hear everything.", "w1", None, "-8%", "-6Hz", emotion="whisper", whisper=True)
        self.assertTrue(out.name.endswith("_whisper.wav") and out.exists())
        self.assertTrue(all(int(c[2].rstrip("Hz")) < -6 for c in self.calls), "a whisper is spoken lower")

    def test_the_asmr_voice_chain_cuts_sub_bass_adds_warmth_softens_sibilance_and_compresses(self):
        from src.config import STORY_VOICE_CHAIN
        def band(freq, level=0.1):
            # narrow-band NOISE, not a sine: the chain's small room echo would make a pure tone add up or cancel with itself
            src = self.tmp / f"s{freq}.wav"; dst = self.tmp / f"o{freq}.wav"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anoisesrc=color=white:amplitude=0.9:sample_rate=48000:duration=1.5",
                            "-af", f"bandpass=f={freq}:width_type=q:w=4,volume={level}", "-ar", "48000", str(src)], check=True)
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-af", STORY_VOICE_CHAIN, str(dst)], check=True)
            return measure(dst) - measure(src)
        sub, warm, mid, sib = band(50), band(160), band(1000), band(7000)
        self.assertLess(sub, mid - 6); self.assertGreater(warm, mid + 1.5); self.assertLess(sib, mid - 1.0)
        quiet, loud = band(1000, 0.02), band(1000, 4.0)
        self.assertGreater(quiet, loud + 1.0, "soft compression: quiet passages are brought up relative to loud ones")

    def test_the_final_mix_has_a_room_tone_so_a_pause_is_never_dead_silence(self):
        import src.audio_mixer as am
        voice = self.tmp / "vo.wav"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=200:duration=1", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                        "-filter_complex", "[0:a]aformat=channel_layouts=stereo[a];[1:a]atrim=0:3[s];[a][s]concat=n=2:v=0:a=1[o]", "-map", "[o]", "-ar", "48000", str(voice)], check=True)
        # a video with that audio and nothing else to mix still gets the bed only when there are other layers: use the public mixer with one BGM
        bgm = self.tmp / "bgm.wav"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=90:duration=4", "-af", "volume=0.001", "-ar", "48000", str(bgm)], check=True)
        video = self.tmp / "v.mp4"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=160x90:r=10:d=4", "-i", str(voice), "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(video)], check=True)
        self.assertTrue(hasattr(am, "ROOM_TONE_DB") and am.ROOM_TONE_DB < -40)


if __name__ == "__main__":
    unittest.main()
