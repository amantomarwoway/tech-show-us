"""
A guard for the one thing that makes synthetic stories feel synthetic: the same stock phrases and the same rhythm every time.
It flags a draft that leans on the clichés an AI writer reaches for ("a shiver ran down her spine", "little did he know", "the
silence was deafening") or opens most beats the same way, and the writer is re-asked with the exact phrases to remove — the
same feedback mechanism as the emotion checks. Thresholds are deliberately loose: a few stock phrases are normal, a pile of
them is the tell.
"""
import re
from collections import Counter

CLICHES = (
    "little did", "unbeknownst", "shiver down", "shivers down", "shiver ran", "chill ran", "sent a chill", "chill down",
    "blood ran cold", "blood turned to ice", "heart pounded in", "heart hammered", "heart skipped", "the air grew", "air was thick",
    "eerie silence", "unnatural silence", "silence was deafening", "deafening silence", "in the heart of", "whispers of the past",
    "ancient evil", "dark secret", "something sinister", "sinister presence", "as if on cue", "a sense of dread", "palpable",
    "time seemed to slow", "seemed to stretch", "couldn't shake the feeling", "could not shake the feeling", "tapestry",
    "a testament to", "shadows danced", "danced across", "sent shivers", "icy grip", "grip of fear", "washed over",
    "cold dread", "pit of my stomach", "pit of her stomach", "pit of his stomach", "only the sound of", "mind raced",
)
MAX_CLICHES = 8
MAX_SUDDENLY = 3
MAX_SAME_OPENER = 0.45


def cliche_hits(text: str) -> list[str]:
    low = text.lower()
    return [c for c in CLICHES if c in low]


def check_style(beats: list[dict]) -> str | None:
    """None when the draft reads like a person; otherwise one sentence naming what to fix (fed back to the writer)."""
    text = " ".join(str(b.get("text", "")) for b in beats)
    hits = Counter()
    low = text.lower()
    for c in CLICHES:
        n = low.count(c)
        if n:
            hits[c] = n
    if sum(hits.values()) > MAX_CLICHES:
        worst = ", ".join(f'"{c}"' for c, _ in hits.most_common(6))
        return (f"it leans on stock horror phrases ({sum(hits.values())} of them, e.g. {worst}); replace each with a specific, "
                f"concrete detail that only THIS story could contain")
    if len(re.findall(r"\bsuddenly\b", low)) > MAX_SUDDENLY:
        return "it overuses 'suddenly'; show the change with a concrete action or sound instead"
    narration = [str(b.get("text", "")).split()[:1] for b in beats if b.get("type") == "narration" and not b.get("cta")]
    openers = Counter(w[0].lower() for w in narration if w)
    if openers and len(narration) >= 12:
        word, count = openers.most_common(1)[0]
        if count / len(narration) > MAX_SAME_OPENER:
            return f"{count} of {len(narration)} narration beats start with \"{word}\"; vary how sentences begin"
    return None
