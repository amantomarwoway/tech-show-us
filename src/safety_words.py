"""
Monetization-safe wording for the two places viewers AND YouTube's classifiers read first: the video title and the
thumbnail text. Words like "murder" or "dead body" in a title get a video limited ads (the "yellow dollar") or less
reach; the story itself may still be dark — only the packaging is softened. A fixed dictionary (not an LLM) so the
result is predictable and testable. Also builds the thumbnail text rules: at most 3 words, never a word of the title.
"""
import re

# longest phrases first so "dead body" wins over any single word
_REPLACEMENTS = (
    ("dead bodies", "missing people"), ("dead body", "missing person"), ("self-harm", "disappearance"),
    ("murderer", "stranger"), ("murdered", "vanished"), ("murder", "incident"), ("killer", "stranger"),
    ("killed", "vanished"), ("killing", "hurting"), ("kill", "hurt"), ("suicide", "disappearance"),
    ("stabbed", "attacked"), ("slaughter", "incident"), ("corpses", "remains"), ("corpse", "remains"),
    ("bloody", "stained"), ("blood", "red stains"), ("gory", "disturbing"), ("gore", "evidence"),
)
_PATTERN = re.compile(r"\b(" + "|".join(re.escape(k) for k, _ in _REPLACEMENTS) + r")\b", re.I)
_MAP = {k: v for k, v in _REPLACEMENTS}
_STOP = {"a", "an", "the", "i", "my", "me", "is", "was", "it", "in", "on", "of", "to", "and", "at", "for", "that", "this", "you", "he", "she", "they", "not", "no", "do", "did"}
FALLBACK_THUMBNAIL_TEXTS = ("DON'T LOOK", "IT WASN'T HIM", "RULE #4", "STILL THERE", "NOT ALONE", "WHO WAS THAT", "IT KNEW")


def safe_text(text: str) -> str:
    """Replace monetization-risk words with neutral ones, keeping the first letter's case."""
    def swap(m):
        new = _MAP[m.group(1).lower()]
        return new.capitalize() if m.group(1)[:1].isupper() else new
    return _PATTERN.sub(swap, str(text or ""))


def shorten_title(text: str, limit: int = 58) -> str:
    """A title that survives a phone screen (they cut at ~55-60 characters): keep a whole first sentence if one fits,
    else cut at a word boundary — never mid-word."""
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(text) <= limit:
        return text
    first = re.match(r"^(.{15,%d}?[.!?])(\s|$)" % limit, text)
    if first:
        return first.group(1)
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-–—")
    return cut or text[:limit]


def thumbnail_text(raw: str, title: str, seed: str = "") -> str:
    """At most 3 words, UPPER CASE, safe wording, and NEVER repeating a (meaningful) word of the title — the
    thumbnail must add a reason to click (a reaction, a creepy clue), not echo the title. An empty result gets a
    stock curiosity-gap line, chosen deterministically from `seed`."""
    title_words = {w for w in re.findall(r"[a-z0-9']+", str(title).lower()) if w not in _STOP}
    words = [w for w in safe_text(raw).upper().split()
             if re.sub(r"[^A-Z0-9']", "", w).lower() not in title_words]
    out = " ".join(words[:3])[:26].strip()
    if out:
        return out
    return FALLBACK_THUMBNAIL_TEXTS[sum(map(ord, seed or title)) % len(FALLBACK_THUMBNAIL_TEXTS)]
