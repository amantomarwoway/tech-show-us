"""
The HOOK doctor. The first sentence decides whether a viewer stays, so after the story is written a second, focused pass reads ONLY
the opening and tries to beat it. The model writes several alternative first two beats with named, proven patterns, scores each
(and the current opening) against a rubric, and the highest score wins — the current opening wins ties. The replacement is
accepted only if it is a clean, short, safe opening; any failure keeps the original, so this pass can never break an episode.
"""
import logging
import re

from src.llm_client import generate_json
from src.safety_words import safe_text
from src.style_guard import cliche_hits

log = logging.getLogger(__name__)
MAX_HOOK_WORDS = 14

_PROMPT = """You write the first five seconds of soft-spoken scary stories for a late-night audience that listens with headphones.
Nothing matters more than the first sentence: if it does not stop the scroll, the story is never heard.

THE STORY'S PROMISE (every opening must keep it): familiar place: {place}; familiar person: {person}; impossible event: {incident}.

THE CURRENT OPENING:
  beat 1: {beat1}
  beat 2: {beat2}

Write {n} ALTERNATIVE openings (beat 1 + beat 2), each using a different proven pattern: (a) the impossible fact stated as plain truth;
(b) a specific, familiar detail that suddenly goes wrong; (c) a reversal ("I locked the door. It was already open."); (d) a countdown
or a deadline; (e) the narrator confessing something; (f) a rule that was broken.
Rules: beat 1 is ONE sentence of at most 10 words, a statement not a question, no scene-setting, no greeting, no cliché ("a shiver ran
down", "it was a dark night"), and it names the familiar place or person; beat 2 adds a second impossible detail or the question the
viewer needs answered, at most 22 words.
Then SCORE the current opening and every alternative from 1 to 10 on: pattern interrupt, familiarity, curiosity gap, brevity, spoken
rhythm. Return ONLY this JSON:
{{"current_score": 6, "candidates": [{{"pattern": "a", "beat1": "...", "beat2": "...", "score": 8}}]}}"""


def _ok(text: str, limit: int) -> bool:
    words = text.split()
    return 2 <= len(words) <= limit and not cliche_hits(text)


def polish_hook(story: dict, *, candidates: int = 5) -> bool:
    """Replace the first two narration beats' text with a stronger opening when the model finds one that scores higher. Returns True
    when something was replaced. Never raises."""
    try:
        beats = [b for b in story.get("beats", []) if not b.get("cta")][:2]
        if len(beats) < 2:
            return False
        promise = story.get("promise") or {}
        data = generate_json(_PROMPT.format(place=promise.get("place") or "?", person=promise.get("person") or "?",
                                            incident=promise.get("incident") or "?", beat1=beats[0]["text"], beat2=beats[1]["text"],
                                            n=candidates), temperature=0.9)
        if not isinstance(data, dict):
            return False
        best, best_score = None, float(data.get("current_score") or 0)
        for c in data.get("candidates") or []:
            try:
                score, b1, b2 = float(c["score"]), re.sub(r"\s+", " ", str(c["beat1"])).strip(), re.sub(r"\s+", " ", str(c["beat2"])).strip()
            except (KeyError, TypeError, ValueError):
                continue
            if score > best_score and _ok(b1, 10) and _ok(b2, 22) and not b1.endswith("?"):
                best, best_score = (safe_text(b1), safe_text(b2)), score
        if not best:
            return False
        log.info("Hook replaced (score %.0f): %r", best_score, best[0])
        beats[0]["text"], beats[1]["text"] = best
        story["hook"] = best[0]
        return True
    except Exception as e:
        log.info("Hook polish skipped: %s", e)
        return False
