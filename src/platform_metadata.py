"""
Per-platform titles, descriptions, captions, tags and hashtags for one EPISODE (and its Shorts). Each platform gets text written
for ITS format, limits and audience — never one blob pasted three times:

  YouTube long   Title  "<hook> (Part N) | ASMR Scary Story": the hook earns the click, the trailing SEARCH ANCHOR is what a viewer
                         of ASMR / sleep stories types. Description: LINE 1 and LINE 2 are both stuffed with anchors (that is what
                         search results show), then the story, the links (previous part, playlist), the call to action, the
                         fiction disclosure and YouTube's own hashtag set. Tags: anchors first.
  Facebook long  A conversational title and a short, question-led description (no external links — Facebook de-ranks them),
                 <=5 Facebook hashtags, a "follow the Page" call to action.
  YouTube Short  "<hook> | ASMR Scary Story #Shorts", a description whose first two lines carry anchors and that links the FULL
                 episode (the related video), subscribe call to action.
  Facebook Reel  hook + "follow this Page for part N+1", Facebook hashtags.
  Instagram Reel caption: hook + anchor line + "follow for part N+1" + up to 12 Instagram hashtags (captions hold no live links).

Everything is English-only and every claim is accurate: non-ASCII or off-niche research tags are dropped, titles are stripped of
characters YouTube rejects, risky words never reach a title (src/safety_words.py), and no phrase calls the videos "animated" or "true".
"""
import re

from src.config import (
    ASMR_ANCHORS,
    CHANNEL_NAME,
    FB_MAX_HASHTAGS,
    IG_CAPTION_LIMIT,
    IG_MAX_HASHTAGS,
    PLATFORM_HASHTAGS,
    STORY_GENRE_HASHTAGS,
    STORY_SEARCH_KEYWORDS,
    STORY_TITLE_KEYWORD,
    YT_MAX_DESC_HASHTAGS,
    YT_TITLE_LIMIT,
)
from src.safety_words import safe_text


def _ascii(text: str) -> bool:
    return all(ord(ch) < 128 for ch in text)


def clean_title(text: str, limit: int = YT_TITLE_LIMIT) -> str:
    """No angle brackets (YouTube rejects them), single spaces, cut at a word boundary — never mid-word — to fit `limit`."""
    text = re.sub(r"[<>]", "", re.sub(r"\s+", " ", str(text or ""))).strip()
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-–—")
    return cut or text[:limit]


# A research tag is only reused if it is about THIS niche (a real run's research surfaced "movie explained in tamil"; it must
# never reach the channel's hashtags).
_NICHE_WORDS = (
    "horror", "scary", "creepy", "ghost", "haunted", "paranormal", "crime", "murder", "killer", "detective", "thriller", "suspense",
    "mystery", "story", "stories", "narration", "fiction", "nightmare", "unsolved", "investigation", "darky", "spooky", "twist",
    "asmr", "sleep", "bedtime", "soft spoken", "storytime",
)
_OTHER_LANGUAGES = ("tamil", "hindi", "telugu", "malayalam", "kannada", "urdu", "bangla", "dubbed", "movie", "explained", "review", "trailer")


def _relevant(tag: str) -> bool:
    t = str(tag).lower()
    return any(w in t for w in _NICHE_WORDS) and not any(w in t for w in _OTHER_LANGUAGES)


def _tagify(phrase: str) -> str | None:
    if not _ascii(phrase):
        return None
    words = re.findall(r"[A-Za-z0-9]+", phrase)
    tag = "".join(w[:1].upper() + w[1:] for w in words)
    return f"#{tag}" if 2 < len(tag) <= 28 and not tag.isdigit() else None


def build_hashtags(story: dict, research: dict | None, limit: int, lead: tuple = (), platform: str = "youtube") -> list[str]:
    """A platform's OWN hashtags. Priority: the caller's lead tags, then that platform's set (PLATFORM_HASHTAGS), the genre's tags,
    real research tags (not on Facebook, which wants a small curated set), capped. Case-insensitive de-dupe."""
    candidates = list(lead) + list(PLATFORM_HASHTAGS.get(platform, ()))[: max(limit, 3)]
    candidates += list(STORY_GENRE_HASHTAGS.get(story.get("genre", ""), ()))
    if platform != "facebook":
        for t in ((research or {}).get("suggested_tags") or [])[:20]:
            tag = _tagify(t) if _relevant(t) else None
            if tag:
                candidates.append(tag)
    candidates += list(PLATFORM_HASHTAGS.get(platform, ()))
    seen, out = set(), []
    for tag in candidates:
        key = tag.lower()
        if key not in seen:
            seen.add(key)
            out.append(tag)
        if len(out) >= limit:
            break
    return out


def build_tags(story: dict, research: dict | None, budget: int = 450, strategy: str = "mix") -> list[str]:
    """YouTube search tags within ~500 characters, ASCII only, the SEARCH ANCHORS (what an ASMR / sleep-story viewer types) first. The order after
    that is the experiment (tag_strategy):
      core      the genre's search phrases, then the story's own tags (also what "mix" does)
      specific  the story's own keywords and title words first, then the search phrases
    Niche-relevant research tags always follow."""
    genre = story.get("genre", "")
    anchors = list(ASMR_ANCHORS[:5])
    core = [CHANNEL_NAME.lower()] + list(STORY_SEARCH_KEYWORDS.get(genre, ())) + [f"{genre} story", "story narration"]
    own = list(story.get("tags") or []) + list(story.get("search_keywords") or [])
    if strategy == "specific":
        stop = ("that", "with", "this", "they", "have", "were", "from")
        title_words = [w.lower() for w in re.findall(r"[A-Za-z]{4,}", story.get("title_long") or "") if w.lower() not in stop]
        raw = anchors[:2] + [CHANNEL_NAME.lower()] + own + title_words[:6] + anchors[2:] + core[1:]
    else:
        raw = anchors + core + own
    raw += [t for t in ((research or {}).get("suggested_tags") or [])[:20] if _relevant(t)]
    tags, seen, used = [], set(), 0
    for t in raw:
        t = re.sub(r"[<>#]", "", str(t)).strip().lower()
        if not t or not _ascii(t) or t in seen:
            continue
        cost = len(t) + (2 if " " in t else 0) + 1
        if used + cost > budget:
            break
        seen.add(t)
        tags.append(t)
        used += cost
    return tags


def _disclosure(story: dict, short: bool = False) -> str:
    town = story.get("universe_town", "")
    if short:
        return "Fictional story. AI-narrated."
    return (f"This is a work of fiction. All characters, events and places"
            f"{f' (including {town})' if town else ''} are fictional. Narration is AI-generated.")


def _first_para(text: str, limit: int = 600) -> str:
    return re.sub(r"[<>]", "", str(text or "").strip())[:limit].strip()


def _sentence(text: str, limit: int = 200) -> str:
    """The first sentence of a text, safe-worded and capped."""
    first = re.split(r"(?<=[.!?])\s", _first_para(safe_text(text), 400), 1)[0]
    return first[:limit].rstrip(" ,;:")


def _part_tag(part_no: int | None, mode: str | None) -> str:
    if not part_no:
        return ""
    return "(Final Part)" if mode == "finale" else f"(Part {part_no})"


def _t(keyword: str) -> str:
    """Title-case a search phrase but keep ASMR in capitals."""
    return keyword.title().replace("Asmr", "ASMR")


def _anchor(story: dict) -> str:
    return STORY_TITLE_KEYWORD.get(story.get("genre", ""), "ASMR Scary Story")


def episode_title(story: dict, part_no: int | None = None, mode: str | None = None, formula: str | None = None) -> str:
    """"<hook> (Part N) | ASMR Scary Story" within 100 characters. When it does not fit, the anchor is dropped first, then the hook
    is trimmed at a word boundary — the part tag is never cut."""
    chosen = (story.get("title_options") or {}).get(formula) if formula else None
    hook = clean_title(safe_text(chosen or story.get("title_long") or story.get("title") or "A story from Blackwood Pines"), 90)
    tag = _part_tag(part_no, mode)
    kw = _anchor(story)
    for suffix in (f" | {kw}" if kw else "", ""):
        title = " ".join(x for x in (hook, tag) if x) + suffix
        if len(title) <= YT_TITLE_LIMIT:
            return title
    room = YT_TITLE_LIMIT - len(tag) - 1
    return " ".join(x for x in (clean_title(hook, max(room, 10)), tag) if x)


def _anchor_lines(story: dict, label: str, hook: str) -> list[str]:
    """The FIRST TWO LINES of a YouTube description — what search results and the 'more' fold show — both carrying anchors an
    ASMR / sleep-story viewer searches: line 1 names the series and part with the two strongest phrases, line 2 says what it is
    ('soft spoken ... creepy ASMR storytime ... headphones') and gives the hook."""
    kw = [_t(k) for k in STORY_SEARCH_KEYWORDS.get(story.get("genre", ""), ASMR_ANCHORS)[:2]]
    line1 = " | ".join(x for x in (label, *kw) if x)
    line2 = "Soft Spoken Horror Story | Creepy ASMR Storytime | Headphones Recommended" + (f" — {hook}" if hook else "")
    return [line1, line2]


def build_long_posts(story: dict, research: dict | None, *, series: dict | None = None,
                     part_no: int | None = None, mode: str | None = None, prev_url: str | None = None,
                     playlist_url: str | None = None, next_label: str = "", formula: str | None = None,
                     desc_variant: str = "hook", tag_strategy: str = "mix") -> dict:
    """YouTube and Facebook text for one long episode (the same video file goes to both; the words differ)."""
    title = episode_title(story, part_no if series else None, mode, formula)
    body = _first_para(safe_text(story.get("description") or story.get("premise") or story.get("hook")))
    # how the description opens after the anchor lines is an experiment (desc_variant)
    opener = {"question": _first_para(story.get("engagement_question"), 300),
              "teaser": (f"In this part: {_first_para(safe_text(story.get('premise')), 300)}" if story.get("premise") else ""),
              }.get(desc_variant) or _first_para(safe_text(story.get("description_hook")), 300)
    if opener and opener not in body:
        body = f"{opener}\n\n{body}".strip()
    hook = _sentence(story.get("description_hook") or story.get("description") or story.get("hook"), 160)
    label = (f"{series['title']} — " + ("Final Part" if mode == "finale" else f"Part {part_no}")) if series else ""
    yt_tags = build_hashtags(story, research, YT_MAX_DESC_HASHTAGS, platform="youtube")
    fb_tags = build_hashtags(story, research, FB_MAX_HASHTAGS, platform="facebook")

    lines = _anchor_lines(story, label, hook) + ["", body, ""]
    if prev_url:
        lines.append(f"▶ Previous part: {prev_url}")
    if playlist_url:
        lines.append(f"▶ All episodes, in order (it plays the next one by itself): {playlist_url}")
    if mode != "finale" and next_label and series:
        lines.append(f"▶ Next: Part {part_no + 1} {next_label}")
    lines += ["", f"Subscribe to {CHANNEL_NAME} — new parts every week. Like the video if it got to you, and tell me in the comments what you would have done.",
              "", _disclosure(story), "", " ".join(yt_tags)]

    fb_title = clean_title(f"{safe_text(story.get('title_long') or story.get('title') or '')} — a soft-spoken scary story (ASMR)", YT_TITLE_LIMIT)
    fb_lines = [f"ASMR scary story: {hook}".strip(), f"Soft-spoken, headphones on, lights off{f' — {label}' if label else ''}.", "",
                _first_para(story.get("engagement_question"), 300) or "What would you have done?", "",
                f"Follow {CHANNEL_NAME} so you do not miss {'the next part' if mode != 'finale' else 'the next story'}.", "", " ".join(fb_tags)]
    return {
        "youtube": {"title": title, "description": "\n".join(lines).replace("\n\n\n", "\n\n").strip(),
                    "tags": build_tags(story, research, strategy=tag_strategy)},
        "facebook": {"title": fb_title, "description": "\n".join(fb_lines).strip()},
    }


def build_short_posts(story: dict, research: dict | None, short: dict, long_video_id: str | None, *,
                      series: dict | None = None, part_no: int | None = None, mode: str | None = None,
                      playlist_url: str | None = None) -> dict:
    """Text for ONE Short on all three platforms. Each Short has its own script (src/shorts_writer.py), so `short["hook"]` is its
    own first line. Every Short points at the full episode (the 'related video') and asks for the follow that matters on that platform:
    a subscribe on YouTube, a Page follow on Facebook, a follow on Instagram."""
    hook = re.sub(r"[<>]", "", safe_text(short.get("hook") or story.get("hook") or story.get("title") or "")).strip()
    hook = hook or "A story from Blackwood Pines"
    link = f"https://youtu.be/{long_video_id}" if long_video_id else None
    nxt = "the next part" if mode != "finale" else "the next story"
    anchor = _anchor(story)
    yt_tags = build_hashtags(story, research, YT_MAX_DESC_HASHTAGS, lead=("#Shorts",), platform="youtube")
    fb_tags = build_hashtags(story, research, FB_MAX_HASHTAGS, platform="facebook")
    ig_tags = build_hashtags(story, research, IG_MAX_HASHTAGS, platform="instagram")
    title = clean_title(f"{hook} | {anchor}", YT_TITLE_LIMIT - len(" #Shorts")) + " #Shorts"
    which = (f"{series['title']} — " if series else "") + ("Final Part" if mode == "finale" else f"Part {part_no}" if part_no else "")
    which = which.rstrip(" —")
    full = f"▶ Full story{f' ({which})' if which else ''}: {link}\n" if link else ""
    pl = f"▶ All episodes, in order: {playlist_url}\n" if playlist_url else ""
    kw = " | ".join(_t(k) for k in STORY_SEARCH_KEYWORDS.get(story.get("genre", ""), ASMR_ANCHORS)[:2])
    yt_desc = (f"{hook} | {kw}\nSoft spoken scary story to fall asleep to — creepy ASMR storytime, headphones recommended.\n\n"
               f"{full}{pl}Tap the related video below to watch the full story.\n"
               f"Subscribe to {CHANNEL_NAME} for {nxt} — new stories every week.\n\n{_disclosure(story, short=True)}\n\n{' '.join(yt_tags)}")
    ig = (f"{hook}\n\nASMR scary story — soft spoken, headphones on. Follow for {nxt}; the full story is on YouTube (link in bio: "
          f"search \"{CHANNEL_NAME}\").\n\n{_disclosure(story, short=True)}\n\n{' '.join(ig_tags)}")
    if len(ig) > IG_CAPTION_LIMIT:
        ig = ig[: IG_CAPTION_LIMIT - 1].rsplit(" ", 1)[0]
    tags = build_tags(story, research)
    return {
        "youtube": {"title": title, "description": yt_desc, "tags": tags if "shorts" in tags else tags + ["shorts"]},
        "facebook": {"description": f"{hook}\n\nASMR scary story, soft-spoken. Follow {CHANNEL_NAME} so you do not miss {nxt}.\n"
                                    f"The full story is on our YouTube channel{f' ({which})' if which else ''}.\n\n{' '.join(fb_tags)}"},
        "instagram": {"caption": ig},
    }
