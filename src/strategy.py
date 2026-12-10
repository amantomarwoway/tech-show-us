"""
The channel's learning brain: it decides HOW each new video is packaged and what the writer is told, from what the
audience actually did with the previous videos. Nothing here is a guess about "what works on YouTube" — every
choice is either an experiment (an untried option is always tried) or a bet on the option with the best measured result.

PACKAGING DIMENSIONS (each video records the option it used; see database.story_videos):
    title_formula   rule | discovery | anomaly | confession       how the title is built
    thumb_style     cctv | poster | flashlight                    what the thumbnail looks like
    desc_variant    hook | question | teaser                      how the description opens
    tag_strategy    core | specific | mix                         which tags lead
    cta_variant     e0 .. e4                                      which closing call-to-action was spoken
HOW AN OPTION IS CHOSEN (choose_variant):
    1. an option that was never used is used next (niche research can say which to try first);
    2. an option used but with no results yet is not repeated until the others have caught up;
    3. once every option has a result: the best average result with probability 1 - EXPLORE_RATE, else another option.
THE RESULT (result_score) is one number from retention (do they stay?), CTR (do they click?), views per day against the
channel's other videos (does it travel?) and subscribers gained per 1,000 views (do they commit?) — never views alone.
"""
import logging
import random
import re
import statistics
from datetime import datetime, timezone

from src.config import (
    CRAZE_RETENTION_TARGET,
    CTR_TARGET,
    EXPLORE_RATE,
    GOAL_SUBSCRIBERS,
    GOAL_WATCH_HOURS,
    THUMB_STYLES,
)
from src.database import latest_goal_snapshot, long_videos, videos_by_variant

log = logging.getLogger(__name__)

CATALOG = {
    "title_formula": ("rule", "discovery", "anomaly", "confession"),
    "thumb_style": tuple(name for name, _ in THUMB_STYLES),
    "desc_variant": ("hook", "question", "teaser"),
    "tag_strategy": ("core", "specific", "mix"),
    "cta_variant": ("e0", "e1", "e2", "e3", "e4"),
}


def _clamp(x: float, hi: float = 1.0) -> float:
    return max(0.0, min(hi, x))


def _views_per_day(video: dict, now: datetime) -> float | None:
    if video.get("views") is None:
        return None
    try:
        age = (now - datetime.fromisoformat(video.get("publish_at") or video["uploaded_at"])).total_seconds() / 86400
    except (TypeError, ValueError, KeyError):
        return None
    return video["views"] / min(max(age, 1.0), 28.0)


def baseline_views_per_day(now: datetime | None = None, exclude: str | None = None) -> float | None:
    """The channel's typical views per day (median of its other long videos with data)."""
    now = now or datetime.now(timezone.utc)
    rates = [r for v in long_videos(now=now) if v["video_id"] != exclude and v.get("avg_view_percentage") is not None
             for r in [_views_per_day(v, now)] if r is not None]
    return statistics.median(rates) if rates else None


def result_score(video: dict, baseline: float | None = None, now: datetime | None = None) -> float | None:
    """One number (about 0..1; 1 is excellent) for how a video did, or None while there is no data. Uses retention, CTR
    (when the Analytics API provides it), views per day against `baseline` (the channel's median) and subscribers per
    1,000 views; missing parts are left out and the weights re-balanced."""
    now = now or datetime.now(timezone.utc)
    parts: list[tuple[float, float]] = []                                   # (weight, 0..1 value)
    if video.get("avg_view_percentage") is not None:
        parts.append((0.30 if video.get("ctr") is not None else 0.40, _clamp(video["avg_view_percentage"] / CRAZE_RETENTION_TARGET)))
    if video.get("ctr") is not None:
        parts.append((0.30, _clamp(video["ctr"] / (CTR_TARGET * 1.2))))
    rate = _views_per_day(video, now)
    if rate is not None and baseline:
        parts.append((0.25, _clamp(rate / (2 * baseline))))
    if video.get("subs_gained") is not None and video.get("views"):
        parts.append((0.15, _clamp(video["subs_gained"] / video["views"] * 1000 / 5.0)))
    if not parts:
        return None
    total = sum(w for w, _ in parts)
    return sum(w * v for w, v in parts) / total


def variant_table(dimension: str, now: datetime | None = None) -> dict:
    """{option: {"assigned": videos that used it, "scored": of those with results, "avg": mean result_score or None}}."""
    now = now or datetime.now(timezone.utc)
    table = {opt: {"assigned": 0, "scored": 0, "sum": 0.0} for opt in CATALOG[dimension]}
    base = baseline_views_per_day(now)
    for v in videos_by_variant(dimension):
        row = table.setdefault(v[dimension], {"assigned": 0, "scored": 0, "sum": 0.0})
        row["assigned"] += 1
        sc = result_score(v, base, now)
        if sc is not None:
            row["scored"] += 1
            row["sum"] += sc
    for row in table.values():
        row["avg"] = row.pop("sum") / row["scored"] if row["scored"] else None
    return table


def choose_variant(dimension: str, *, rng: random.Random | None = None, epsilon: float = EXPLORE_RATE,
                   priors: dict | None = None, now: datetime | None = None, exclude: tuple = ()) -> str:
    """The option to use for the next video (see the module docstring). `priors` ({option: weight}) only decides the ORDER in
    which never-used options are tried (e.g. the formula that dominates the niche's top videos first). `exclude` removes options
    (re-packaging never re-picks what a video already wore)."""
    rng = rng or random.Random()
    table = variant_table(dimension, now)
    options = [o for o in CATALOG[dimension] if o not in exclude] or list(CATALOG[dimension])
    priors = priors or {}
    never = [o for o in options if table[o]["assigned"] == 0]
    if never:
        return max(never, key=lambda o: (priors.get(o, 0), -CATALOG[dimension].index(o)))
    waiting = [o for o in options if table[o]["scored"] == 0]
    if waiting:                                                              # results still to come: spread, do not repeat
        return min(waiting, key=lambda o: (table[o]["assigned"], CATALOG[dimension].index(o)))
    best = max(options, key=lambda o: table[o]["avg"])
    others = [o for o in options if o != best]
    return rng.choice(others) if others and rng.random() < epsilon else best


# ------------------------------------------------------------------------------ what titles look like (niche research)
_PATTERNS = (
    ("rule", re.compile(r"\b(rules?|warning|instructions?|#\d|must not|do not|don'?t (open|look|break|go|answer|trust|call|enter|leave|follow))\b", re.I)),
    ("discovery", re.compile(r"\b(found|discover\w*|bought|inherited|unlisted|dashcam|footage|recording|tape|photo|video|diary|letter|storage unit)\b", re.I)),
    ("anomaly", re.compile(r"\b(caught|standing|outside|watching|followed|appeared|knows? my|didn'?t blink|three hours|3 hours|every night|at 3)\b", re.I)),
)


def classify_title(title: str) -> str:
    """Which of the four title formulas a (competitor's or our own) title uses."""
    for name, pat in _PATTERNS:
        if pat.search(title or ""):
            return name
    return "confession"


def formula_priors(titles: list[str]) -> dict:
    """{formula: share} of a list of titles — niche research's answer to "which pattern do the winners use?"."""
    counts = {f: 0 for f in CATALOG["title_formula"]}
    for t in titles or []:
        counts[classify_title(t)] += 1
    total = sum(counts.values()) or 1
    return {f: c / total for f, c in counts.items()}


# ------------------------------------------------------------------------------ the brief the writer receives
def performance_brief(now: datetime | None = None) -> str:
    """A short, factual paragraph for the story prompt: what the audience did with recent videos and what to change.
    Empty when there is no data yet (the prompt then relies on its own rules)."""
    now = now or datetime.now(timezone.utc)
    vids = [v for v in long_videos(now=now) if v.get("avg_view_percentage") is not None]
    snap = latest_goal_snapshot()
    lines = []
    if vids:
        recent = vids[-5:]
        base = baseline_views_per_day(now)
        scored = sorted(((result_score(v, base, now) or 0, v) for v in vids), key=lambda x: x[0], reverse=True)
        hooks = [v["ret_hook"] for v in recent if v.get("ret_hook") is not None]
        if hooks:
            h = sum(hooks) / len(hooks)
            lines.append(f"Only {h:.0%} of viewers are still watching after the first 30 seconds of recent parts."
                         + (" The opening is losing too many people: open on the single most shocking image or line, no scene-setting, "
                            "first sentence under 12 words." if h < 0.70 else " The openings are working; keep that intensity."))
        drops = [v["drop_at"] for v in recent if v.get("drop_at") is not None]
        if drops:
            d = sum(drops) / len(drops)
            lines.append(f"The biggest audience drop is around {d:.0%} of the video: put a reveal, a reversal or a raised stake just before that point.")
        ends = [v["ret_end"] for v in recent if v.get("ret_end") is not None]
        if ends and sum(ends) / len(ends) < 0.25:
            lines.append("Few viewers reach the end: plant a question in the first minute that is only answered in the last two.")
        best, worst = scored[0], scored[-1]
        if len(scored) >= 2:
            lines.append(f"Best-performing so far: \"{best[1]['title']}\". Weakest: \"{worst[1]['title']}\" — do not write that kind of story or opening again.")
        formulas = variant_table("title_formula", now)
        ranked = sorted(((r["avg"], f) for f, r in formulas.items() if r["avg"] is not None), reverse=True)
        if ranked:
            lines.append(f"The title formula with the best results is '{ranked[0][1]}' (average result {ranked[0][0]:.2f}).")
    if snap and snap.get("subscribers") is not None:
        lines.append(f"Channel goal: {GOAL_SUBSCRIBERS:,} subscribers and {GOAL_WATCH_HOURS:,} long-form watch hours; now {snap['subscribers']:,} "
                     f"subscribers and {snap.get('long_hours') or 0:,.0f} hours. Every part must give a reason to subscribe: characters "
                     f"worth following and an open question about them.")
    return " ".join(lines)
