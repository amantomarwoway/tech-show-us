"""
Shorts get their OWN script. A Short cut out of the middle of a 17-minute episode starts mid-scene, has no hook and no ending, and
cannot loop — so each Short is written as a tiny standalone story in the same world, on the same promise as the episode (a familiar
place + a familiar person + an impossible event), built for the three things that grow a channel from Shorts:
  * the HOOK: one sentence of at most 9 words, an impossible fact stated as plain truth, in the first second;
  * the LOOP: the last sentence is left unfinished so that, when the Short repeats, it runs straight into the first line (replays are
    the strongest signal a Short can earn);
  * the FOLLOW: one short spoken call to action placed where it works best — after the first spike of tension, never as the last
    line (the last line belongs to the loop) — plus the on-screen "full story" banner and a link to the episode in the description.
One LLM call writes all the Shorts of an episode. Anything invalid is fed back once; if the model still fails the caller falls back to
cutting Shorts from the episode (src/story_shorts.build_story_shorts), so an episode never loses its Shorts.
"""
import logging
import re

from src.config import CHANNEL_NAME, SHORT_SCRIPT_BEATS, SHORT_SCRIPT_WORDS
from src.llm_client import generate_json
from src.safety_words import safe_text
from src.style_guard import cliche_hits

log = logging.getLogger(__name__)
MAX_HOOK_WORDS = 12
MAX_CTA_WORDS = 12

_PROMPT = """You write YouTube Shorts / Instagram Reels / Facebook Reels scripts for "{channel}": soft-spoken scary stories for an audience
that watches late at night, often with headphones.

Write {n} DIFFERENT standalone Shorts for the story "{series_title}" ({part_label}). Each Short is its OWN tiny story in the same world
and on the same promise as the episode — familiar place: {place}; familiar person: {person}; impossible event: {incident} — but it
must NOT retell or spoil the episode: it is a new moment, a "this also happened" that makes people want the full story. Characters
you may use: {characters}.

THE GOAL OF EVERY SHORT is followers and subscribers: the viewer must (1) not scroll away in the first second, (2) watch to the end,
(3) watch it AGAIN, (4) follow, (5) open the full story.

STRUCTURE — each Short has {min_b}-{max_b} beats and {min_w}-{max_w} spoken words in total (about 22-35 seconds):
1. HOOK (beat 1): ONE sentence of at most 9 words that names the familiar place or person and states an impossible fact as plain
   truth ("The man at pump four died in March."). No greeting, no scene-setting, no question.
2. ESCALATION: every beat raises the stakes with one concrete detail (a time, a brand, a number, a sound). The genre feel changes at least
   once (horror -> crime -> mystery -> suspense -> thriller) so it never goes flat.
3. THE LOOP: the LAST beat must be left UNFINISHED — end it mid-thought with no full stop (an ellipsis or a dash is fine) — so that when the
   Short repeats, the last words flow straight into the first line and it reads as one endless story. Say how in "loop_note".
4. THE CALL TO ACTION: exactly ONE beat with "cta": true, a line of at most 9 words asking the viewer to follow or subscribe for the full
   story, placed WHERE IT WORKS BEST: right after the first big spike of tension. NEVER the first or the last beat. Vary the wording between
   Shorts ("Follow for the rest.", "The full story is on the channel. Follow.", "Stay with me. Follow for part {next}.").
VOICE: soft-spoken, intimate, natural: hesitations ("I... I didn't"), trailing off. Mark the creepiest beat "delivery": "whisper" (the
others "normal"). Never use stock phrases ("a shiver ran down", "little did", "suddenly").
VISUALS: each beat's "visual_description" is a specific, concrete VERTICAL (9:16) image of exactly what is on screen: American people, homes,
cars, streets; no text in the image.
{brief}
Return ONLY this JSON (no markdown):
{{"shorts": [{{"kind": "hook", "loop_note": "how the last words run into the first line",
  "beats": [{{"text": "spoken line", "visual_description": "...", "emotion": "dread", "delivery": "normal", "cta": false}}]}}]}}"""


def _spoken(beat: dict) -> str:
    return re.sub(r"\s+", " ", str(beat.get("text", ""))).strip()


def validate_script(script: dict) -> str | None:
    """None when the script has everything a Short needs; otherwise one sentence saying what to fix."""
    beats = script.get("beats")
    lo_b, hi_b = SHORT_SCRIPT_BEATS
    if not isinstance(beats, list) or not (lo_b <= len(beats) <= hi_b):
        return f"it needs {lo_b}-{hi_b} beats"
    texts = [_spoken(b) for b in beats]
    if not all(texts) or not all(str(b.get("visual_description", "")).strip() for b in beats):
        return "every beat needs text and a visual_description"
    words = sum(len(t.split()) for t in texts)
    lo_w, hi_w = SHORT_SCRIPT_WORDS
    if not (lo_w * 0.8 <= words <= hi_w * 1.25):
        return f"it has {words} spoken words; it must have {lo_w}-{hi_w}"
    hook = texts[0]
    if len(hook.split()) > MAX_HOOK_WORDS or hook.endswith("?"):
        return f"the hook is {len(hook.split())} words or a question; it must be ONE statement of at most 9 words"
    cta = [i for i, b in enumerate(beats) if b.get("cta")]
    if len(cta) != 1:
        return 'exactly one beat must have "cta": true'
    if cta[0] in (0, len(beats) - 1):
        return "the call to action must not be the first or the last beat (the last line is for the loop)"
    if len(texts[cta[0]].split()) > MAX_CTA_WORDS:
        return "the call-to-action line must be at most 9 words"
    last = texts[-1].rstrip()
    if re.search(r"(?<!\.)\.$|[!?]$", last) and not last.endswith(("...", "…")):
        return "the last beat is a finished sentence; leave it unfinished (an ellipsis or a dash) so the Short loops into its hook"
    if len(cliche_hits(" ".join(texts))) > 1:
        return "it uses stock horror phrases; use concrete details instead"
    return None


def _normalize(script: dict, index: int) -> dict:
    beats = []
    for i, b in enumerate(script["beats"]):
        beats.append({
            "beat_number": i + 1, "type": "narration", "speaker": "narrator", "text": safe_text(_spoken(b)),
            "visual_description": re.sub(r"\s+", " ", str(b["visual_description"])).strip(),
            "emotion": str(b.get("emotion") or "tension").lower(), "elements": ["fear"] if i < 2 else [], "jumpscare": False,
            "delivery": "whisper" if "whisper" in str(b.get("delivery", "")).lower() else "normal",
            "bgm_keyword": "dark ambient drone", "sfx_keyword": "none", "sfx_kind": "none", "sfx_trigger_word": "", "pause_after_sec": 0,
            "scene_id": i // 2 + 1, "cta": "short" if b.get("cta") else None,
        })
    return {"kind": str(script.get("kind") or "hook"), "hook": beats[0]["text"], "beats": beats,
            "loop_note": str(script.get("loop_note") or ""), "index": index}


def write_shorts(story: dict, *, n: int, series_title: str, part_label: str, part_no: int, finale: bool = False, brief: str = "") -> list[dict]:
    """The scripts for an episode's Shorts (see the module docstring). Raises when the model cannot produce at least one valid script."""
    promise = story.get("promise") or {}
    chars = ", ".join(c.get("name", "") for c in story.get("characters", [])[:6]) or "any new characters"
    prompt = _PROMPT.format(
        channel=CHANNEL_NAME, n=n, series_title=series_title, part_label=part_label, place=promise.get("place") or "a small-town gas station",
        person=promise.get("person") or "the night clerk", incident=promise.get("incident") or "something that cannot be true",
        characters=chars, min_b=SHORT_SCRIPT_BEATS[0], max_b=SHORT_SCRIPT_BEATS[1], min_w=SHORT_SCRIPT_WORDS[0], max_w=SHORT_SCRIPT_WORDS[1],
        next=part_no + 1, brief=f"WHAT THE AUDIENCE DID WITH RECENT SHORTS AND VIDEOS: {brief}\n" if brief else "")
    feedback, good = "", []
    for attempt in range(2):
        data = generate_json(prompt + feedback, temperature=0.95)
        scripts = data.get("shorts") if isinstance(data, dict) else data if isinstance(data, list) else None
        problems = []
        good = []
        for i, sc in enumerate(scripts or []):
            problem = validate_script(sc) if isinstance(sc, dict) else "not an object"
            (problems.append(f"Short {i + 1}: {problem}") if problem else good.append(_normalize(sc, len(good) + 1)))
        if len(good) >= min(n, 1) and not problems:
            break
        feedback = "\n\nYOUR PREVIOUS ANSWER WAS REJECTED because: " + "; ".join(problems or ["no shorts"]) + ". Write them again and fix exactly that."
    if not good:
        raise RuntimeError("the model produced no valid Short script")
    return good[:n]
