"""
Packaging of ONE video: which title formula, thumbnail look, description opening, tag order and closing call-to-action it goes out
with — chosen by the learning loop (src/strategy.py), then turned into the concrete title / thumbnail text from the options the
writer produced. Everything needed to RE-package the video later (src/repackage.py) is saved with it (`story_meta`).
"""
import random

from src.safety_words import thumbnail_text
from src.strategy import choose_variant, formula_priors

DIMENSIONS = ("title_formula", "thumb_style", "desc_variant", "tag_strategy", "cta_variant")


def choose_packaging(research: dict | None = None, *, rng: random.Random | None = None, now=None) -> dict:
    """{dimension: option} for the next long video. The niche research only decides which UNTRIED title formula goes first (the
    one most of the niche's top videos use); after that the channel's own results decide."""
    priors = formula_priors([v.get("title", "") for v in (research or {}).get("top_videos", [])]) if research else {}
    out = {}
    for dim in DIMENSIONS:
        out[dim] = choose_variant(dim, rng=rng, now=now, priors=priors if dim == "title_formula" else None)
    return out


def title_for(story: dict, formula: str | None) -> str:
    """The hook title for a formula: the writer's version of it, else its default title."""
    return (story.get("title_options") or {}).get(formula) or story.get("title_long") or story.get("title") or ""


def thumb_text_for(story: dict, title: str, *, offset: int = 0) -> str:
    """Thumbnail text from the writer's options: rotated by `offset` (re-packaging tries the next one), safe, at most 3 words and
    never repeating a word of the title."""
    options = [t for t in (story.get("thumbnail_texts") or []) if t] or [story.get("thumbnail_text", "")]
    raw = options[(sum(map(ord, title)) + offset) % len(options)]
    return thumbnail_text(raw, title, seed=title + str(offset))


def story_meta(story: dict, *, series_title: str | None, part_no: int, mode: str, prev_url: str | None, playlist_url: str | None,
               next_label: str) -> dict:
    """Everything needed to rebuild this video's title, thumbnail, description and tags later, as plain JSON."""
    keep = ("genre", "universe_town", "title", "title_long", "title_options", "thumbnail_concept", "thumbnail_texts", "thumbnail_text",
            "description", "description_hook", "engagement_question", "premise", "tags", "search_keywords", "hook", "pillar")
    return {"story": {k: story.get(k) for k in keep}, "series_title": series_title, "part_no": part_no, "mode": mode,
            "prev_url": prev_url, "playlist_url": playlist_url, "next_label": next_label,
            "engagement_question": story.get("engagement_question")}
