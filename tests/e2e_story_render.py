"""
END-TO-END run of the whole series show with REAL ffmpeg rendering and every network service replaced by a
stand-in (Gemini, TTS, image APIs, YouTube, Facebook, Instagram). Slow (a few minutes) — run by hand:

    python tests/e2e_story_render.py

What it proves, on real video files:
  1. PART 1 (opening): a model answer shaped like a real one (long multi-sentence beats, quotes, a stage direction)
     is repaired and split into image-sized beats, voiced, illustrated, rendered (15 s+ video with audio),
     mixed with music/sound effects, cut into Shorts (vertical, with the end banner), scheduled on YouTube
     (publishAt at the weekly slot), Facebook (scheduled) and queued for Instagram; the story enters the DB.
  2. PART 2 (continuation of the SAME story, in the same weekly slot a week later): the prompt carries the series
     bible and recap, the characters keep their voices, their looks are in the image prompts, the previous part gets a
     "Next part" link, and the episode joins the series playlist.
  3. The publish queue then posts only Instagram (YouTube/Facebook publish by themselves at the slot).
No faster-whisper needed: alignment falls back to proportional timing if it is absent.
"""
import contextlib
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.chdir(Path(__file__).resolve().parent.parent)

import main_story
import src.aligner as aligner
import src.config as c
import src.database as db
import src.story_pipeline as sp
import src.voice_actor as va
import src.story_shorts as ss
import src.story_writer as sw
from src import schedule

PARAS = [
    "Route nine's diner closed at midnight, and Sarah counted the till twice. Rain tapped the windows while the neon sign buzzed above the empty "
    "parking lot, flickering between red and white. Somewhere behind the counter a cold coffee pot ticked as it cooled, and she could not shake "
    "the feeling that the room was holding its breath, waiting for somebody to make the first mistake of the night.",
    "A pickup idled outside with its lights off. Sarah watched it through the pie case, counting the minutes it did not move. Nobody sat behind "
    "the wheel that she could see, but the exhaust kept rising, white against the dark, and the radio inside the cab was playing a song she "
    "knew from her grandmother's kitchen.",
    "Dave kept the grill running because he said the noise helped. Sarah did not tell him she had stopped hearing it an hour ago. Her phone "
    "showed 2:47, no bars, and a text from her sister that simply read: leave now, before he finishes the coffee.",
    "Last winter the sheriff had parked out front for three nights straight and never once came in. Nobody asked why. Sarah thought about that "
    "while the bell above the door gave a single, polite ring, although the door had not moved and the street was empty.",
    "Under the register she kept a flashlight, a tire iron and the old key to the basement freezer. She had never needed the key. Tonight she "
    "put it in her apron pocket and felt, absurdly, a little better, the way a child does with a nightlight on.",
    "Something scraped across the roof, slowly, from the front of the diner to the back. Dave looked up at the ceiling tiles and then at "
    "Sarah, and for the first time in two years he stopped talking altogether.",
]
TMP = None
VOICES, PROMPTS, IMAGE_PROMPTS = [], [], []


MODES = ["horror", "crime", "mystery", "suspense", "thriller"]


def short_scripts(n: int) -> dict:
    """What the model returns for the Shorts prompt: standalone scripts with a hook, one CTA in the middle and an unfinished last line."""
    out = []
    for k in range(n):
        out.append({"kind": "hook", "loop_note": "the last words run into the hook", "beats": [
            {"text": f"The cook at diner {k + 1} died in March.", "visual_description": "a diner grill at night, steam rising", "emotion": "dread", "delivery": "normal", "cta": False},
            {"text": "Yet every night at three the grill is warm and a plate of eggs is waiting for a customer who never comes.", "visual_description": "a plate of eggs on a counter", "emotion": "dread", "cta": False},
            {"text": "Follow for the rest.", "visual_description": "an empty diner booth", "emotion": "calm", "cta": True},
            {"text": "Last night I counted the plates in the kitchen and there was one more than yesterday and the name written on its rim was mine", "visual_description": "a ceramic plate with a name", "emotion": "panic", "delivery": "whisper", "cta": False},
            {"text": "and when I turned around the cook was standing in the doorway holding the same plate and saying that", "visual_description": "a silhouette in a doorway", "emotion": "dread", "cta": False}]})
    return {"shorts": out}


def make_story(part_no: int, mode: str) -> dict:
    """Shaped like a real Gemini answer: ~75-word narration beats, quoted dialogue with a stage direction."""
    cycle = ["fear", "curiosity", "suspense", "excitement", "mystery"]
    beats = []
    for i in range(1, 33):
        dialogue = i % 6 == 0
        speaker = ("Sarah" if i % 12 == 6 else ("Dave" if part_no > 1 else "Sheriff Garrett")) if dialogue else "narrator"
        beats.append({
            "beat_number": i, "type": "dialogue" if dialogue else "narration", "speaker": speaker,
            "text": (f'"(whispering) You should not be here, Sarah. Number {i} is not safe."' if dialogue else PARAS[i % len(PARAS)]),
            "visual_description": f"beat {i}: an american diner at night, sheriff cruiser outside",
            "emotion": "dread" if 14 <= i <= 20 else "calm",
            "elements": ["suspense", "mystery"] if i <= 4 else [cycle[i % 5]],
            "jumpscare": i == 12, "mode": MODES[((i - 1) // 2) % 5], "delivery": "whisper" if i % 9 == 0 else "normal",
            "bgm_keyword": "eerie piano" if i < 10 else ("tense suspense strings" if i < 22 else "dark ambient drone"),
            "sfx_keyword": "heavy rain" if i in (1, 2, 3) else ("door slam" if i == 12 else "none"),
            "sfx_kind": "ambient" if i in (1, 2, 3) else ("action" if i == 12 else "none"),
            "sfx_trigger_word": "buzzed" if i == 12 else "",
            "pause_after_sec": 3.0 if i in (11, 19) else 0,
        })
    story = {
        "genre": "blend", "pillar": "x", "title": f"The Diner On Route Nine p{part_no}",
        "title_long": "I closed the diner alone. I was not the only one inside.",
        "thumbnail_concept": "a lit diner window at night with a silhouette", "thumbnail_text": "DON'T LOOK",
        "description": "A clerk. A stranger. A door that never opens twice.", "tags": ["horror story"], "search_keywords": ["diner story"],
        "premise": f"part {part_no} premise",
        "promise": {"place": "a diner on Route Nine", "person": "the night clerk", "incident": "the dead cook still flips the eggs"},
        "community_post": {"text": "The grill is warm again tonight.", "image_concept": "a diner grill at night"},
        "community_poll": {"question": "Who is the cook working for?", "options": ["The sheriff", "The clerk", "Nobody alive"]}, "recurring_character_used": "", "hook": "The bell rang at 3 AM.", "beats": beats,
        "series_update": {"recap": f"RECAP-AFTER-PART-{part_no}", "open_threads": ["who is behind the counter?"],
                          "cliffhanger": f"the bell rang again in part {part_no}", "next_part_teaser": "it gets worse"},
    }
    if mode == "opening":
        story["characters"] = [{"name": "Sarah", "gender": "female", "role": "clerk", "voice_note": "tired", "appearance": "woman in her 30s, brown ponytail, yellow diner uniform"},
                               {"name": "Sheriff Tom Garrett", "gender": "male", "role": "sheriff", "voice_note": "gruff", "appearance": "heavy man, grey moustache, tan uniform"}]
        story["series"] = {"title": "The Diner On Route Nine", "logline": "A clerk, a diner, a thing that knows her name.", "planned_parts": 4,
                           "arc": ["Part 1: the bell", "Part 2: the sheriff", "Part 3: the basement", "Part 4: the truth"], "setting": "Oregon"}
    else:
        story["characters"] = [{"name": "Dave", "gender": "male", "role": "cook", "voice_note": "nervous", "appearance": "thin man, red apron"}]
    return story


def fake_json(prompt, temperature=0.9):
    PROMPTS.append(prompt)
    if prompt.startswith("You write YouTube Shorts"):
        return short_scripts(int(re.search(r"Write (\d+) DIFFERENT", prompt).group(1)))
    if prompt.startswith("You write the first five seconds"):
        return {"current_score": 5, "candidates": [{"pattern": "a", "beat1": "The cook at Route Nine died in March.", "beat2": "He still flips the eggs every night at three, and the grill is warm.", "score": 9}]}
    if "NEW MULTI-PART SERIES" in prompt:
        return make_story(1, "opening")
    part = int(re.search(r"THIS IS PART (\d+) of", prompt).group(1))
    return make_story(part, "finale" if "FINAL PART" in prompt else "middle")


def fake_tts(text, name, voice=None, rate="+0%", pitch="+0Hz"):
    VOICES.append((text, voice))
    dest = TMP / name
    d = max(len(text.split()) * 0.05, 0.6)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"sine=frequency=220:duration={d}", "-c:a", "libmp3lame", str(dest)], check=True)
    return dest


def fake_image(prompt, scene_number, width=1920, height=1080):
    """Stand-in for the image APIs — no network in the test."""
    from PIL import Image, ImageDraw
    IMAGE_PROMPTS.append(prompt)
    seed = sum(map(ord, str(prompt))) % 200
    img = Image.new("RGB", (width, height), (20 + seed // 4, 25, 40 + seed // 3))
    ImageDraw.Draw(img).ellipse((width * .3, height * .3, width * .7, height * .7), fill=(255, 215, 0))
    dest = c.SCENES_DIR / f"scene{scene_number}.jpg"
    img.save(dest)
    return dest


def probe(p):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height", "-show_entries", "format=duration",
                          "-of", "json", str(p)], capture_output=True, text=True, check=True).stdout
    j = json.loads(out)
    video = next(s for s in j["streams"] if s["codec_type"] == "video")
    return {"duration": float(j["format"]["duration"]), "w": video["width"], "h": video["height"],
            "audio": any(s["codec_type"] == "audio" for s in j["streams"])}


def main():
    global TMP
    sp.LONG_WIDTH, sp.LONG_HEIGHT = 640, 360
    ss.SHORT_WIDTH, ss.SHORT_HEIGHT = 360, 640
    TMP = Path(tempfile.mkdtemp(prefix="e2e_"))
    for d in ("pending", "output", "data", "sfx"):
        (TMP / d).mkdir()
    uploads, fb_calls, ig_calls, playlist_adds, desc_appends, flips = [], [], [], [], [], []
    fb, ig = main_story.facebook_publisher, main_story.instagram_publisher
    ids = iter(f"YT{i:02d}" for i in range(60))

    def fake_upload(path, title, desc, tags, **kw):
        vid = next(ids); uploads.append({"id": vid, "path": Path(path), "title": title, "desc": desc, "kw": kw}); return vid

    playlists = iter(f"PL{i}" for i in range(10))
    patches = [
        mock.patch.object(db, "DB_PATH", TMP / "e2e.db"),
        mock.patch.object(main_story, "ROOT_DIR", TMP), mock.patch.object(main_story, "PENDING_DIR", TMP / "pending"),
        mock.patch.object(main_story, "OUTPUT_DIR", TMP / "output"), mock.patch.object(main_story, "REVIEW_MODE", False),
        mock.patch.object(main_story, "CHECKLIST_PATH", TMP / "data" / "related_video_checklist.md"),
        mock.patch.object(sw, "generate_json", side_effect=fake_json),
        mock.patch("src.hooks.generate_json", side_effect=fake_json), mock.patch("src.shorts_writer.generate_json", side_effect=fake_json),
        mock.patch("src.pattern_analytics.suggest_next_pillar", return_value="locked_room"),
        mock.patch.object(aligner, "_get_model", side_effect=ImportError("no whisper in the e2e")),
        mock.patch.object(sp, "IMAGE_HOOK_SECONDS", 12),          # the fake episode is only ~80 s long; a real one is ~17 minutes
        mock.patch.object(sp, "synthesize_voiceover", side_effect=fake_tts),
        mock.patch.object(va, "synthesize_voiceover", side_effect=fake_tts), mock.patch.object(va, "TEMP_DIR", TMP),
        mock.patch("src.community.COMMUNITY_MD", TMP / "data" / "community_posts.md"), mock.patch("src.community.COMMUNITY_DIR", TMP / "data" / "community"),
        mock.patch("src.community.ROOT_DIR", TMP), mock.patch("src.visual_generator.generate_scene_image", side_effect=lambda p, n, w, h: fake_image(p, n, w, h)),
        mock.patch.object(main_story, "set_privacy", side_effect=lambda vid, privacy: flips.append((vid, privacy)) or True),
        mock.patch.object(sp, "generate_scene_image", side_effect=fake_image),
        mock.patch("src.story_thumbnail.generate_scene_image", side_effect=fake_image),
        mock.patch("src.audio_fetcher.SFX_DIR", TMP / "sfx"),
        mock.patch.dict(os.environ, {"FREESOUND_API_KEY": "", "STORY_GENRE": "blend"}),
        mock.patch.object(main_story, "pick_premise", return_value={"premise": "PREMISE-E2E: a diner at night", "source": "evergreen", "signal": "a night shift"}),
        mock.patch.object(main_story, "research_niche", return_value={"sample_size": 2, "suggested_tags": ["scary stories"], "top_titles": ["x"], "suggested_keywords": ["diner"]}),
        mock.patch.object(main_story, "upload_video", side_effect=fake_upload),
        mock.patch.object(main_story, "upload_thumbnail"),
        mock.patch.object(main_story, "ensure_playlist", side_effect=lambda *a, **k: next(playlists)),
        mock.patch.object(main_story, "add_to_playlist", side_effect=lambda pl, vid: playlist_adds.append((pl, vid))),
        mock.patch.object(main_story, "append_to_description", side_effect=lambda vid, text: desc_appends.append((vid, text)) or True),
        mock.patch.object(fb, "is_configured", return_value=True), mock.patch.object(ig, "is_configured", return_value=True),
        mock.patch.object(fb, "publish_long_video", side_effect=lambda p, t, d, **k: fb_calls.append(("long", k)) or "FBL"),
        mock.patch.object(fb, "publish_reel", side_effect=lambda p, d, **k: fb_calls.append(("reel", k)) or "FBR"),
        mock.patch.object(ig, "publish_reel", side_effect=lambda p, cap, **k: ig_calls.append((Path(p), cap)) or "IGR"),
    ]
    with contextlib.ExitStack() as stack:
        for p in patches:
            stack.enter_context(p)


        # ============================== PART 1 ==============================
        assert main_story.run_build(force=True) == 0
        series = db.get_active_series()
        assert len(series) == 1, series
        s = series[0]
        assert (s["title"], s["planned_parts"], s["parts_done"], s["status"]) == ("The Diner On Route Nine", 4, 1, "active"), s
        assert s["bible"]["voice_map"].keys() >= {"Sarah", "Sheriff Tom Garrett"}
        long1 = uploads[0]
        assert "PREMISE-E2E: a diner at night" in PROMPTS[0], "the picked topic reaches the writer"
        assert "publish_at" not in long1["kw"] and long1["kw"]["privacy_status"] == "unlisted", long1["kw"]
        assert long1["title"].endswith("(Part 1) | ASMR Scary Story"), long1["title"]
        assert "ASMR Scary Stories" in long1["desc"].splitlines()[0] and "Creepy ASMR Storytime" in long1["desc"].splitlines()[1], long1["desc"][:300]
        assert any(p.startswith("You write the first five seconds") for p in PROMPTS), "the hook doctor ran"
        info = probe(long1["path"])
        assert info["audio"] and (info["w"], info["h"]) == (640, 360) and info["duration"] > 60, info
        saved = json.loads(next(c.OUTPUT_DIR.glob("*p1_story.json")).read_text())
        words = [len(b["text"].split()) for b in saved["beats"]]
        assert len(words) >= 40 and max(words) <= 44, (len(words), max(words))
        assert saved["beats"][0]["text"] == "The cook at Route Nine died in March.", "the hook doctor's opening was used"
        modes = [b["mode"] for b in saved["beats"]]
        assert len(set(modes)) == 5 and any(b.get("genre_shift") for b in saved["beats"]), "one story, five genres, with shifts"
        assert any(b.get("sfx_keyword") == "deep cinematic hit" for b in saved["beats"]), "a sound cue marks every genre change"
        assert any(b["delivery"] == "whisper" for b in saved["beats"])
        assert not any("whispering" in b["text"] for b in saved["beats"]), "stage directions must not be spoken"
        assert "Part 2 arrives" in saved["beats"][-1]["text"], saved["beats"][-1]["text"]
        print(f"PART 1: {len(words)} beats (longest {max(words)} words) | long {info['duration']:.0f}s | outro: {saved['beats'][-1]['text'][:60]}...")
        ctas = [b for b in saved["beats"] if b.get("cta")]
        assert [b["cta"] for b in ctas] == ["anchor", "opening", "middle", "end"], [b.get("cta") for b in ctas]
        assert ctas[0]["beat_number"] <= 4 and "headphones" in ctas[0]["text"].lower(), "the search words are spoken inside the first 30 seconds"
        end = ctas[-1]["text"].lower()
        assert "subscribe" in end and "part 2" in end and ("like" in end or "share" in end), end
        assert any(c in " ".join(t for t, _ in VOICES).lower() for c in ("stay until", "watch all the way", "don't leave early", "keep watching")), "opening CTA is spoken"
        first = db.get_video(long1["id"])
        for dim, options in (("title_formula", ("rule", "discovery", "anomaly", "confession")), ("thumb_style", ("cctv", "poster", "flashlight", "glitch", "spotlight")),
                             ("desc_variant", ("hook", "question", "teaser")), ("tag_strategy", ("core", "specific", "mix")), ("cta_variant", ("e0", "e1", "e2", "e3", "e4"))):
            assert first[dim] in options, (dim, first[dim])
        assert first["meta"]["story"]["title_options"] and first["meta"]["series_title"] == "The Diner On Route Nine", first["meta"].keys()
        n_images = len(IMAGE_PROMPTS)
        shorts_budget = c.SHORT_IMAGES_PER_SHORT * c.SHORTS_PER_EPISODE_BY_SLOT[s["slot_index"]]
        # the long video: one picture per scene within the budget; each Short has its own (<= 3); +1 for the Community-tab image
        assert n_images <= c.IMAGE_BUDGET_PER_EPISODE + shorts_budget + 1, (n_images, len(words))
        assert n_images - shorts_budget - 1 < len(words) * 0.7, (n_images, len(words))
        print(f"PART 1: {n_images} images in all (the long video within its budget of {c.IMAGE_BUDGET_PER_EPISODE}; each scripted Short up to {c.SHORT_IMAGES_PER_SHORT}; 1 community picture)")
        shorts1 = uploads[1:]
        want = c.SHORTS_PER_EPISODE_BY_SLOT[s["slot_index"]]
        assert len(shorts1) == want, (len(shorts1), want)
        for sh in shorts1:
            si = probe(sh["path"]); assert si["audio"] and (si["w"], si["h"]) == (360, 640) and 3 < si["duration"] < 45, si   # (the fake voice is far faster than a real one)
            assert sh["title"].endswith("| ASMR Scary Story #Shorts") and "died in March" in sh["title"], sh["title"]
            assert f"https://youtu.be/{long1['id']}" in sh["desc"] and "related video" in sh["desc"].lower()
            assert sh["kw"]["privacy_status"] == "unlisted" and "publish_at" not in sh["kw"]
        assert any(p.startswith("You write YouTube Shorts") for p in PROMPTS), "the Shorts have their own script"
        assert [k for k, _ in fb_calls].count("reel") == 0 and ig_calls == [], "Facebook and Instagram reels wait for the daily queue"
        long_fb = [k for kind, k in fb_calls if kind == "long"][0]
        assert long_fb.get("published") is True and "scheduled_time" not in long_fb, "the Facebook long video goes up now, unscheduled"
        print(f"PART 1: {want} scripted Shorts uploaded unlisted; the long video is unlisted too (nothing scheduled)")
        assert any("yellow diner uniform" in p for p in IMAGE_PROMPTS), "character looks must reach the image prompts"
        spoken = " ".join(t for t, _ in VOICES).lower()
        assert "follow for the rest" in spoken, "the Short's own spoken CTA is voiced"
        checklist = (TMP / "data" / "related_video_checklist.md").read_text()
        assert checklist.count("- [ ]") == want, checklist
        posts = db.get_community_posts(long1["id"]); assert [p["kind"] for p in posts] == ["image", "poll", "question"], posts
        assert "Options: The sheriff | The clerk | Nobody alive" in (TMP / "data" / "community_posts.md").read_text()
        queued = db.get_due_publish_items((dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=30)).isoformat())
        assert len(queued) == want

        # ============================== PART 2 (the same story, a week later) ==============================
        # Mark every other slot's next occurrences as taken so the soonest open slot is THIS story's next week.
        now = dt.datetime.now(dt.timezone.utc)
        for idx, t in schedule.open_long_slots(now, lead_days=15):
            if idx != s["slot_index"]:
                db.record_story_upload(f"FILL{idx}{t:%d}", "filler", "p", series_id=999, part_no=1, slot_index=idx, publish_at=t.isoformat())
        n_before, voices_before = len(uploads), len(VOICES)
        assert main_story.run_build(force=True) == 0
        s2 = db.get_series(s["id"])
        assert (s2["parts_done"], s2["status"], s2["bible"]["recap"]) == (2, "active", "RECAP-AFTER-PART-2"), s2
        assert len(db.get_active_series()) == 1, "part 2 continues the story; it does not start another"
        prompt2 = next(p for p in PROMPTS if "THIS IS PART 2 of" in p)
        for needle in ("RECAP-AFTER-PART-1", "the bell rang again in part 1", "yellow diner uniform", "'previously' recap", "NEW CLIFFHANGER"):
            assert needle in prompt2, needle
        long2 = uploads[n_before]
        assert long2["title"].endswith("(Part 2) | ASMR Scary Story") and f"Previous part: https://youtu.be/{long1['id']}" in long2["desc"], long2["desc"][:300]
        prev_video = db.last_long_video(exclude=long2["id"])["video_id"]            # (the e2e's filler rows count as earlier long videos)
        assert (prev_video, f"▶ Next video: https://youtu.be/{long2['id']}") in desc_appends, desc_appends
        assert "End screen of" in (TMP / "data" / "end_screen_checklist.md").read_text(), "the previous video's end screen is on the to-do list"
        main_pl = db.get_playlist("main")
        assert (main_pl, long1["id"]) in playlist_adds and (main_pl, long2["id"]) in playlist_adds and len({pl for pl, _ in playlist_adds}) == 1, "ONE playlist"
        voices2 = [v for t, v in VOICES[voices_before:]]
        assert set(s2["bible"]["voice_map"]) >= {"Sarah", "Sheriff Tom Garrett", "Dave"}
        vm1, vm2 = s["bible"]["voice_map"], s2["bible"]["voice_map"]
        assert all(vm2[n] == vm1[n] for n in vm1), "a character never changes voice between parts"
        assert len(set(vm2.values())) == len(vm2), "no two characters share a voice"
        info2 = probe(long2["path"]); assert info2["audio"] and info2["duration"] > 60, info2
        print(f"PART 2: continued the same story | recap+cliffhanger+looks in the prompt | voices kept {dict(vm2)} | long {info2['duration']:.0f}s")

        # ============================== the queue + make-public ==============================
        with db.get_conn() as cx:
            cx.execute("UPDATE publish_queue SET due_at = ?", ((dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=5)).isoformat(),))
        yt_before = len(uploads)
        assert main_story.run_publish_queue() == 0
        total_shorts = want + (len(uploads) - n_before - 1)
        assert len(ig_calls) == total_shorts and [k for k, _ in fb_calls].count("reel") == total_shorts, (len(ig_calls), total_shorts)
        assert all("link in bio" in cap and "#asmr" in cap for _, cap in ig_calls), ig_calls[0][1]
        assert len(uploads) == yt_before, "YouTube is NOT re-uploaded by the queue"
        assert db.get_due_publish_items() == []
        assert main_story.run_make_public() == 0
        assert {v for v, _ in flips} == {u["id"] for u in uploads} and all(p == "public" for _, p in flips), flips
        print(f"QUEUE: {len(ig_calls)} Facebook + Instagram Reels posted at their due time; make-public flipped {len(flips)} unlisted videos")

    print("E2E OK — blended story: part 1 -> part 2 (same story, voices, looks) -> unlisted YouTube + Facebook, scripted Shorts, community posts, one playlist -> reel queue -> make-public -> DB")


if __name__ == "__main__":
    main()
