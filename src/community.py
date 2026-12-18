"""
YouTube Community-tab content (an image post, a poll, a question) — PLANNED, STORED and handed over as a ready-to-paste checklist.

WHY IT IS NOT POSTED BY THE BOT: the YouTube Data API has no endpoint for Community posts (there is nothing to call — checked
against Google's API reference and the developer forums), exactly as it has none for end screens, cards or a Short's "related
video". The only automation would be a browser robot logged into the channel, which YouTube's terms forbid and which risks the
channel. So the bot does everything up to the click: it writes each post (text, poll question and options), generates the image,
records them in the database (`community_posts`) and in `data/community_posts.md` with the day each should go out. Posting takes
one minute in Studio / the YouTube app; tick the box (or `python main_story.py community-done ID`) and the database remembers.
"""
import logging
import shutil
from datetime import date, timedelta

from src import database as db
from src.config import ROOT_DIR

log = logging.getLogger(__name__)
COMMUNITY_DIR = ROOT_DIR / "data" / "community"
COMMUNITY_MD = ROOT_DIR / "data" / "community_posts.md"


def plan_posts(story: dict, *, video_id: str, series_title: str, part_label: str, release: date) -> list[dict]:
    """The three posts around one episode: an image post on release day (a teaser still + the story's own question + the link), a poll
    the next day (opinions are cheap to give and the strongest signal a Community post can earn), a plain question two days later."""
    url = f"https://youtu.be/{video_id}"
    post = story.get("community_post") or {}
    poll = story.get("community_poll") or {}
    question = story.get("engagement_question") or poll.get("question") or "What would you have done?"
    return [
        {"kind": "image", "body": f"{post.get('text') or story.get('description_hook') or story.get('premise', '')}\n\n{series_title} — {part_label} is out now: {url}",
         "image_concept": post.get("image_concept") or story.get("thumbnail_concept") or story.get("premise") or story.get("title") or "",
         "post_on": release},
        {"kind": "poll", "body": poll.get("question") or question,
         "options": (list(poll.get("options") or []) if len(poll.get("options") or []) >= 2 else ["I'd run", "I'd investigate", "I'd call the police"])[:4],
         "post_on": release + timedelta(days=1)},
        {"kind": "question", "body": f"{question}\n\nTell me in the comments, then watch {part_label} here: {url}", "post_on": release + timedelta(days=2)},
    ]


def save_posts(posts: list[dict], video_id: str, header: str, *, make_image=None) -> list[int]:
    """Store the posts in the database and append them to data/community_posts.md. `make_image(concept, name) -> Path|None` renders the
    image post's picture (failures just leave that post text-only)."""
    ids, lines = [], [f"\n## {header} — https://youtu.be/{video_id}\n"]
    for p in posts:
        image = None
        if p["kind"] == "image" and p.get("image_concept") and make_image:
            try:
                src = make_image(p["image_concept"], f"community_{video_id}")
                if src:
                    COMMUNITY_DIR.mkdir(parents=True, exist_ok=True)
                    image = COMMUNITY_DIR / f"{video_id}.jpg"
                    shutil.copy(src, image)
            except Exception as e:
                log.warning("Community image failed: %s", e)
        pid = db.add_community_post(video_id, p["kind"], p["body"], options=p.get("options"),
                                    image_path=str(image.relative_to(ROOT_DIR)) if image else None, post_on=p["post_on"].isoformat())
        ids.append(pid)
        what = {"image": "IMAGE POST", "poll": "POLL", "question": "QUESTION POST"}[p["kind"]]
        lines.append(f"- [ ] **{what}** — post on {p['post_on']:%a %d %b} (id {pid})")
        lines.append("  " + p["body"].replace("\n", "\n  "))
        if p.get("options"):
            lines.append("  Options: " + " | ".join(p["options"]))
        if image:
            lines.append(f"  Image: {image.relative_to(ROOT_DIR)}")
    COMMUNITY_MD.parent.mkdir(parents=True, exist_ok=True)
    if not COMMUNITY_MD.exists():
        COMMUNITY_MD.write_text("# Community-tab posts to publish\n\nThe YouTube API cannot post to the Community tab, so each post is prepared here. "
                                "YouTube Studio / the YouTube app -> Create -> Create post. Tick the box when it is up.\n", encoding="utf-8")
    COMMUNITY_MD.write_text(COMMUNITY_MD.read_text(encoding="utf-8").rstrip("\n") + "\n" + "\n".join(lines) + "\n", encoding="utf-8")
    return ids


def end_screen_line(prev_id: str, prev_title: str, next_id: str, next_title: str) -> str:
    return (f"- [ ] End screen of https://youtu.be/{prev_id} ({prev_title}) -> add a Video element pointing to https://youtu.be/{next_id} ({next_title})")
