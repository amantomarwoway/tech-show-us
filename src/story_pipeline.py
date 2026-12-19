"""
Story mode asset + video pipeline for the Hey Darky channel:

  write_story()  ->  voices per character  ->  per-beat TTS (+ dramatic pauses)
  -> per-beat word alignment  ->  one Western-styled image per beat
  -> speaker-aware captions  ->  video  ->  scene-matched BGM + exact SFX mix

prepare_story_assets() does everything that is shared by the long video AND
the Shorts (story, voices, audio, alignment) exactly once; render_long_video()
turns those assets into the 16:9 video; src/story_shorts.py reuses the same
assets for the vertical Shorts, so no beat is ever synthesized twice.

ROBUSTNESS (a 90-minute CI run must not die for one bad beat):
  * a beat whose voice-over cannot be synthesized is DROPPED (a story with one
    short beat missing still plays; a crashed run publishes nothing);
  * a beat whose image fails reuses the neighbouring beat's image.
Nothing is uploaded here — publishing lives in main_story.py.
"""
import json
import logging
import re
import subprocess
from pathlib import Path

from src.aligner import align_words, offset_words
from src.audio_mixer import build_audio_timeline, mix_story_audio
from src.caption_builder import build_story_captions
from src.character_voices import assign_voices, voice_for_beat
from src.config import (
    HOOK_DOCTOR,
    VFX_FLICKER,
    VFX_JUMPSCARE,
    VFX_SCENE_FADE,
    DIALOGUE_ACTION_PITCH,
    DIALOGUE_ACTION_RATE,
    DIALOGUE_TENSE_PITCH,
    DIALOGUE_TENSE_RATE,
    IMAGE_BUDGET_PER_EPISODE,
    IMAGE_HOOK_SECONDS,
    NARRATOR_ACTION_PITCH,
    NARRATOR_ACTION_RATE,
    NARRATOR_TENSE_PITCH,
    NARRATOR_TENSE_RATE,
    IMAGE_REUSE_MAX_BEATS,
    LONG_HEIGHT,
    LONG_WIDTH,
    OUTPUT_DIR,
    STORY_NARRATOR_PITCH,
    STORY_NARRATOR_RATE,
    STORY_VISUAL_STYLE_SUFFIX,
    TEMP_DIR,
)
from src import cta_library
from src.hooks import polish_hook
from src.voice_actor import speak_beat
from src.series_bible import appearance_map
from src.story_writer import write_story
from src.tts_engine import get_audio_duration_sec, synthesize_voiceover
from src.video_builder import build_video
from src.visual_generator import generate_scene_image

log = logging.getLogger(__name__)


def slugify(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(title).lower()).strip("-")
    return slug[:60] or "story"


MAX_IMAGE_PROMPT_CHARS = 880   # visual_generator caps URLs at 900; leave headroom


def styled_prompt(prompt: str) -> str:
    """Every image prompt gets the Western-culture suffix (config), so scenes show
    American/Western people, places and objects no matter what the model wrote.
    The suffix goes at the END (the Pexels/Pixabay fallbacks search on the first
    few words only) — so a long description is trimmed at a word boundary to make
    room for it; the suffix itself is never the part that gets cut."""
    room = MAX_IMAGE_PROMPT_CHARS - len(STORY_VISUAL_STYLE_SUFFIX)
    text = str(prompt).strip().rstrip(".,; ")
    if len(text) > room:
        text = text[:room].rsplit(" ", 1)[0].rstrip(".,; ")
    return text + STORY_VISUAL_STYLE_SUFFIX


def _to_exact_wav(audio_path: Path, pad_seconds: float = 0.0) -> Path:
    """Decode a beat's voice-over to 48 kHz stereo PCM WAV, optionally appending
    `pad_seconds` of digital silence (a deliberate dramatic pause).

    WHY: ffprobe reports an MP3's CONTAINER duration, but the decoded audio is
    ~38 ms shorter per file (encoder delay/padding). Across 40 beats that is a
    ~1.5 s drift between the audio and everything timed from it (video frames,
    captions, sound-effect timestamps). A WAV's duration is exactly
    samples / sample-rate, so all timing is derived from these files."""
    out = audio_path.with_name(audio_path.stem + "_exact.wav")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(audio_path)]
    if pad_seconds > 0:
        cmd += ["-af", f"apad=pad_dur={pad_seconds:.3f}"]
    cmd += ["-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(out)]
    subprocess.run(cmd, check=True, capture_output=True, text=True)
    return out


_TENSE_WORDS = ("dread", "fear", "terror", "tense", "uneas", "suspens", "horror", "creep", "eerie", "ominous", "whisper")
_ACTION_WORDS = ("panic", "chase", "frantic", "urgent", "rush", "run", "escape", "scream", "desperate")


def voice_delivery(beat: dict, is_narration: bool) -> tuple[str, str]:
    """(rate, pitch) for one beat. A flat read at one speed is what makes synthetic narration tiring over 17 minutes:
    frightening/tense lines are slower and lower, action and panic faster, everything else the base read (the
    narrator's own deeper, slower voice; characters' normal one)."""
    elements = set(beat.get("elements") or [])
    emotion = str(beat.get("emotion", "")).lower()
    action = bool(beat.get("jumpscare")) or "excitement" in elements or any(w in emotion for w in _ACTION_WORDS)
    tense = bool({"fear", "suspense"} & elements) or any(w in emotion for w in _TENSE_WORDS)
    if action:
        return (NARRATOR_ACTION_RATE, NARRATOR_ACTION_PITCH) if is_narration else (DIALOGUE_ACTION_RATE, DIALOGUE_ACTION_PITCH)
    if tense:
        return (NARRATOR_TENSE_RATE, NARRATOR_TENSE_PITCH) if is_narration else (DIALOGUE_TENSE_RATE, DIALOGUE_TENSE_PITCH)
    return (STORY_NARRATOR_RATE, STORY_NARRATOR_PITCH) if is_narration else ("+0%", "+0Hz")


def _synthesize_items(beats: list[dict], voice_map: dict, prefix: str = "story_beat") -> list[dict]:
    """One dict per beat that could be voiced: {beat, audio, duration, words}.
    Narration gets the deeper/slower narrator read (STORY_NARRATOR_RATE/PITCH);
    character dialogue stays at normal rate/pitch so it sounds like a
    different person, not just a different name."""
    items = []
    for idx, beat in enumerate(beats, start=1):
        voice = voice_for_beat(beat, voice_map)
        is_narration = beat.get("type") == "narration" or beat.get("speaker") == "narrator"
        try:
            rate, pitch = voice_delivery(beat, is_narration)
            try:
                audio = speak_beat(beat["text"], f"{prefix}_{idx}", voice, rate, pitch, emotion=str(beat.get("emotion", "")),
                                   whisper=(beat.get("delivery") == "whisper"), dialogue=not is_narration, synth=synthesize_voiceover)
            except Exception as e:                              # the expressive read is an upgrade, never a risk: fall back to a plain read
                log.warning("Expressive read of beat %s failed (%s) — plain read instead", idx, e)
                audio = synthesize_voiceover(beat["text"], f"{prefix}_{idx}.mp3", voice=voice, rate=rate, pitch=pitch)
            words = align_words(audio, beat["text"])  # aligned on the original, before padding
            pause = float(beat.get("pause_after_sec") or 0)
            audio = _to_exact_wav(audio, pause if pause >= 2.0 else 0.0)
            duration = get_audio_duration_sec(audio)
        except Exception as e:
            log.error("Beat %s (%r...) could not be voiced — dropping it: %s", idx, str(beat.get("text"))[:40], e)
            continue
        items.append({"beat": beat, "audio": audio, "duration": duration, "words": words})
    return items


def prompt_for_beat(beat: dict, appearances: dict[str, str] | None) -> str:
    """The beat's image prompt with the looks of the characters in it. An image generator cannot remember a
    face between images, but it can follow a concrete description: appending each present character's
    one-sentence appearance (from the series bible) keeps them recognisable across every image of every
    part. A character counts as present when they speak the beat or their full name / first name appears
    in the beat's prompt or text (at most two, to keep the prompt focused)."""
    base = str(beat["visual_description"]).strip().rstrip(".,; ")
    if not appearances:
        return base
    haystack = f"{base} {beat.get('text', '')}".lower()
    present = []
    speaker = beat.get("speaker")
    if beat.get("type") == "dialogue" and speaker in appearances:
        present.append(speaker)
    for name in appearances:
        first = name.split()[-1] if name.lower().startswith(("detective", "sheriff", "dr.", "officer")) else name.split()[0]
        if name not in present and (name.lower() in haystack or re.search(rf"\b{re.escape(first.lower())}\b", haystack)):
            present.append(name)
    for name in present[:2]:
        base += f", {name}: {appearances[name][:130].rstrip('.,; ')}"
    return base


def build_outro(mode: str, part_no: int, next_label: str, variant: str = "e0") -> str:
    """The last spoken beat of an episode — the conversion moment: subscribe, like, share, comment, and when the next part
    arrives (a series only works if people know when to come back). `variant` (e0..e4) is chosen by the learning loop."""
    when = f"this {next_label}" if next_label else "next week"
    return cta_library.end_text(variant, finale=(mode == "finale"), part_no=part_no, when=when)


def _cta_beat(prev: dict, text: str, kind: str) -> dict:
    """A spoken call-to-action beat that borrows the previous beat's picture, music and scene."""
    return {
        "beat_number": 0, "type": "narration", "speaker": "narrator", "text": text,
        "visual_description": prev.get("visual_description", ""), "emotion": "calm", "elements": [], "jumpscare": False,
        "bgm_keyword": prev.get("bgm_keyword", "dark ambient drone"), "sfx_keyword": "none", "sfx_kind": "none",
        "sfx_trigger_word": "", "pause_after_sec": 0, "scene_id": prev.get("scene_id"), "cta": kind,
        "mode": prev.get("mode"), "delivery": "normal",
    }


def add_cta_beats(story: dict, *, seed: str) -> dict:
    """Insert the mid-video spoken lines as narrator beats, always BETWEEN scenes (never inside a scene whose beats were split
    from one):
      * ANCHOR  — right after the two hook beats: one line that says what this is in the words the audience searches for
                  ("soft-spoken scary story ... headphones ... to fall asleep to"), inside the first 30 seconds;
      * OPENING — after the hook: "stay until the end" gives a reason to keep watching;
      * MIDDLE  — about 42% in: a short like + comment ask while attention is high.
    Returns {"anchor": text, "opening": text, "middle": text}. The closing CTA is added separately by prepare_story_assets (outro)."""
    beats = story["beats"]
    if len(beats) < 12:
        return {}

    def boundary(start: int) -> int:
        i = max(1, min(start, len(beats) - 1))
        while i < len(beats) - 1 and beats[i - 1].get("scene_id") is not None and beats[i - 1].get("scene_id") == beats[i].get("scene_id"):
            i += 1
        return i

    texts = {"anchor": cta_library.anchor_text(seed), "opening": cta_library.opening_text(seed), "middle": cta_library.middle_text(seed)}
    mid = boundary(int(len(beats) * 0.42))
    beats.insert(mid, _cta_beat(beats[mid - 1], texts["middle"], "middle"))      # later position first: indexes stay valid
    opening = boundary(6)
    beats.insert(opening, _cta_beat(beats[opening - 1], texts["opening"], "opening"))
    anchor = boundary(2)                                                           # right after the two hook beats
    beats.insert(anchor, _cta_beat(beats[anchor - 1], texts["anchor"], "anchor"))
    for n, b in enumerate(beats, start=1):
        b["beat_number"] = n
    return texts


def image_groups(items: list[dict], max_images: int | None = None, hook_seconds: float | None = None) -> list[list[int]]:
    """Indices of the items that share one image: consecutive beats of the SAME scene (scene_id), at most
    IMAGE_REUSE_MAX_BEATS per image. A beat with no scene_id gets an image of its own. FLUX on Cloudflare's free
    tier is limited to ~57 images a day, and a 30-second scene does not need a new
    picture every 10 seconds (the Ken Burns zoom alternates direction on every beat anyway).

    THE HOOK IS EXEMPT: during the first `hook_seconds` every beat gets its own picture (a new angle every few seconds
    is what holds a viewer in the first minute), and those groups are never merged afterwards.

    With `max_images`, a story that still needs more pictures than the budget (a model that wrote 70 tiny beats, each
    its own scene) has its NEIGHBOURING groups merged — always the adjacent pair with the fewest beats — until it fits.
    Beats stay in order and every beat keeps a picture."""
    hook = IMAGE_HOOK_SECONDS if hook_seconds is None else hook_seconds      # resolved at CALL time (config/tests can override)
    groups: list[list[int]] = []
    start, protected = 0.0, 0
    for i, item in enumerate(items):
        sid = item["beat"].get("scene_id")
        last = groups[-1] if groups else None
        in_hook = start < hook
        if (not in_hook and last is not None and sid is not None and len(groups) > protected
                and items[last[0]]["beat"].get("scene_id") == sid and len(last) < IMAGE_REUSE_MAX_BEATS):
            last.append(i)
        else:
            groups.append([i])
            if in_hook:
                protected = len(groups)
        start += float(item.get("duration") or 0)
    while max_images and len(groups) > max_images and len(groups) - protected >= 2:
        k = min(range(protected, len(groups) - 1), key=lambda j: len(groups[j]) + len(groups[j + 1]))
        groups[k] += groups.pop(k + 1)
    return groups


def attach_images(items: list[dict], width: int, height: int, tag: str = "",
                  appearances: dict[str, str] | None = None, max_images: int | None = IMAGE_BUDGET_PER_EPISODE) -> list[Path]:
    """One image per SCENE (see image_groups), from the scene's first beat's visual_description (Western-styled,
    with the looks of the characters in it); every beat of the scene gets that image. A failed image reuses the
    nearest successful neighbour; only if EVERY image fails does this raise."""
    groups = image_groups(items, max_images)
    paths: list[Path | None] = [None] * len(items)
    for k, idxs in enumerate(groups, start=1):
        try:
            path = generate_scene_image(
                styled_prompt(prompt_for_beat(items[idxs[0]]["beat"], appearances)), f"{tag}{k}", width, height)
        except Exception as e:
            log.warning("Image for scene group %s failed (%s) — will reuse a neighbouring image", k, e)
            continue
        for i in idxs:
            paths[i] = path
    if all(p is None for p in paths):
        raise RuntimeError("All beat image generation failed — aborting story build")
    last = next(p for p in paths if p is not None)  # leading gaps use the first good image
    for i, p in enumerate(paths):
        if p is None:
            paths[i] = last
        else:
            last = p
    log.info("%d images for %d beats (one per scene)", len(groups), len(items))
    return paths


def prepare_story_assets(story: dict, *, voice_map: dict | None = None, appearances: dict | None = None,
                         outro: str | None = None) -> dict:
    """Voices + audio + alignment for every beat (shared by long video and Shorts). `voice_map` is the
    series' voice map (characters keep their voices across parts); `appearances` the characters' looks;
    `outro` an extra closing narration beat. Returns {"story", "voice_map", "slug", "items", "appearances"}
    where each item also carries its 16:9 image under "image"."""
    voice_map = assign_voices(story["characters"], existing=voice_map)
    if outro and story["beats"]:
        last = story["beats"][-1]
        story["beats"].append({
            "beat_number": len(story["beats"]) + 1, "type": "narration", "speaker": "narrator", "text": outro,
            "visual_description": last["visual_description"], "emotion": "calm", "elements": [], "jumpscare": False,
            "bgm_keyword": last.get("bgm_keyword", "dark ambient drone"), "sfx_keyword": "none", "sfx_kind": "none",
            "sfx_trigger_word": "", "pause_after_sec": 0, "outro": True, "cta": "end", "scene_id": last.get("scene_id"),
        "mode": last.get("mode"), "delivery": "normal",
        })
    log.info("Synthesizing %d beats...", len(story["beats"]))
    items = _synthesize_items(story["beats"], voice_map)
    if not items:
        raise RuntimeError("No beat could be voiced — aborting story build")
    if len(items) < len(story["beats"]):
        log.warning("%d of %d beats were dropped (voice-over failures)", len(story["beats"]) - len(items), len(story["beats"]))
    log.info("Generating Western-styled scene images for %d beats...", len(items))
    images = attach_images(items, LONG_WIDTH, LONG_HEIGHT, tag="", appearances=appearances)
    for item, image in zip(items, images):
        item["image"] = image
    return {"story": story, "voice_map": voice_map, "appearances": appearances or {},
            "slug": slugify(story.get("title") or story.get("title_long")), "items": items}


def build_vfx(items: list[dict]) -> list[dict]:
    """The visual effect for each beat's clip: a FADE-IN when the picture changes to a new scene, a faint FLICKER on frightening or
    suspenseful beats, and the full JUMPSCARE treatment (zoom punch, white flash, colour split, shake) on the jumpscare beat, timed
    to the word the sound effect hits on (else 0.25 s in). Each effect has its own switch in config.py."""
    out, prev_scene = [], None
    for i, item in enumerate(items):
        beat = item["beat"]
        sid, spec = beat.get("scene_id"), {}
        if VFX_SCENE_FADE and i > 0 and sid is not None and sid != prev_scene:
            spec["fade_in"] = True
        if beat.get("genre_shift") and not beat.get("jumpscare"):
            spec["shift"] = True                          # the genre just changed: a flash-cut the viewer's eye cannot miss
        if beat.get("jumpscare"):
            if VFX_JUMPSCARE:
                trig = re.sub(r"[^a-z0-9']", "", str(beat.get("sfx_trigger_word") or "").lower())
                at = next((w["start"] for w in item.get("words") or [] if trig and re.sub(r"[^a-z0-9']", "", str(w["word"]).lower()) == trig), 0.25)
                spec["jumpscare_at"] = max(0.1, min(float(at), max(float(item.get("duration") or 1) - 0.5, 0.1)))
        elif VFX_FLICKER and {"fear", "suspense"} & set(beat.get("elements") or []):
            spec["flicker"] = True
        out.append(spec)
        prev_scene = sid
    return out


def render_video(items: list[dict], images: list[Path], width: int, height: int, slug: str,
                 *, is_short: bool, ass_name: str, end_cta: str | None = None) -> tuple[Path, dict]:
    """Shared renderer for the long video and the Shorts: captions -> Ken Burns
    video with the voice-over -> BGM + SFX mix. Returns (final_path, mix_report)."""
    beats = [it["beat"] for it in items]
    durations = [it["duration"] for it in items]
    local_words = [it["words"] for it in items]

    cumulative, beats_with_words = 0.0, []
    for it in items:
        beats_with_words.append((it["beat"], offset_words(it["words"], cumulative)))
        cumulative += it["duration"]
    ass_path = TEMP_DIR / ass_name
    build_story_captions(beats_with_words, ass_path, theme="karaoke", is_short=is_short, end_cta=end_cta)

    video = build_video(
        images, [it["audio"] for it in items], durations, ass_path,
        OUTPUT_DIR, width, height, output_slug=slug, vfx=build_vfx(items),
    )
    timeline = build_audio_timeline(beats, durations, local_words)
    mixed = video.with_name(f"{slug}_mixed.mp4")
    report = mix_story_audio(video, mixed, timeline)
    log.info("Audio layering for %s: %s", slug, report)
    return mixed, report


def render_long_video(assets: dict) -> Path:
    items = assets["items"]
    final, _ = render_video(
        items, [it["image"] for it in items], LONG_WIDTH, LONG_HEIGHT, assets["slug"],
        is_short=False, ass_name="story_captions.ass",
    )
    return final


def build_story_video(genre: str | None = None, premise: str = "", research: dict | None = None,
                      pillar: str | None = None, *, series: dict | None = None, part_no: int = 1,
                      mode: str = "opening", planned_parts: int = 0, next_label: str = "",
                      brief: str = "", cta_variant: str = "e0") -> dict:
    """One episode, from writing to a finished 15-20 minute video file. Returns
    {"story", "voice_map", "long_video_path", "assets"}; `assets` is what src/story_shorts.py needs to cut
    the Shorts without re-synthesizing. For a continuation pass the series row (its bible supplies the cast,
    their voices and looks); `next_label` ("Friday night") feeds the closing line; `brief` is what the audience did with
    recent parts (src/strategy.py) and changes how the writer writes; `cta_variant` picks the closing call to action."""
    log.info("Writing %s part %d (%s)...", genre or (series or {}).get("genre"), part_no, mode)
    story = write_story(genre, premise, pillar=pillar, research=research, series=series,
                        part_no=part_no, mode=mode, planned_parts=planned_parts, brief=brief)
    log.info("Story: %r | pillar=%s | %d characters | %d beats",
             story.get("title"), story.get("pillar"), len(story["characters"]), len(story["beats"]))
    if HOOK_DOCTOR:
        polish_hook(story)                      # a second pass whose only job is to beat the opening (never fatal)
    seed = f"{(series or {}).get('id') or story.get('title', '')}|{part_no}"
    ctas = add_cta_beats(story, seed=seed)
    story["cta"] = {**ctas, "end_variant": cta_variant}
    bible = (series or {}).get("bible", {})
    assets = prepare_story_assets(
        story, voice_map=bible.get("voice_map"), appearances=appearance_map(bible, story["characters"]),
        outro=build_outro(mode, part_no, next_label, cta_variant))
    long_video_path = render_long_video(assets)
    (OUTPUT_DIR / f"{assets['slug']}_story.json").write_text(
        json.dumps(story, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"story": story, "voice_map": assets["voice_map"],
            "long_video_path": long_video_path, "assets": assets}
