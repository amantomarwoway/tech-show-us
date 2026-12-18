"""
HEY DARKY story bot — the single entry point that wires every piece together.

    python main_story.py build [--force]   # fill the next open weekly slot: write, render, schedule, publish
    python main_story.py publish-queue     # post what is due (Instagram cannot be scheduled by API)
    python main_story.py schedule          # print the slots, the stories and what is planned

THE SHOW. Three stories run in parallel, each owning one weekly slot (src/schedule.py: Wednesday / Friday /
Sunday 8 PM Eastern by default, because crime and horror viewers watch late at night). Every week each story
gets its NEXT PART — a story is a series, not a movie. After each part the audience decides what happens next
(src/series_planner.py): a hit is extended, a flop is wrapped up as soon as possible, and a finished story's
slot is taken by a brand-new story. Every part must deliver fear, curiosity, suspense, excitement and mystery,
open with a 30-second hook and (except a finale) end on a cliffhanger.

ONE RUN builds ONE episode: the soonest open slot inside the lead window (BUILD_LEAD_DAYS), with its Shorts.
  * YouTube long: uploaded now, PRIVATE with `publishAt` = the slot, so YouTube itself makes it public at that
    exact moment (no job has to be awake then); added to the story's playlist; the previous part's description
    gets a "Next part" link.
  * Facebook long: scheduled for the same moment.
  * 2-3 Shorts (7 a week = one per day) take the next free daily 5 PM ET slots — the first one on release day,
    ~3 hours BEFORE the episode, as its announcement: YouTube + Facebook are
    scheduled the same way; Instagram has no scheduler, so its posts wait in the queue until due.
  * A "related video" checklist (data/related_video_checklist.md): the YouTube API cannot link a Short to its
    long video, so each Short is listed with the episode it should point to (set it in Studio — a minute each).
YouTube is the primary platform: if its long upload fails the run FAILS. Facebook / Instagram / playlist /
description problems are logged and never undo a successful YouTube publish.

REVIEW_MODE (repo variable REVIEW_MODE, default "1"): nothing is scheduled — everything is uploaded PRIVATE /
unpublished immediately and Instagram is skipped, so the first runs can be checked by hand. Set the variable
to 0 for the fully automatic show.
"""
import argparse
import json
import logging
import os
import shutil
import sys
import time
from datetime import datetime, timedelta, timezone

from src import facebook_publisher, instagram_publisher, schedule
from src.config import (
    AUTO_SLOT_SWAP,
    CHANNEL_NAME,
    OUTPUT_DIR,
    REVIEW_MODE,
    ROOT_DIR,
    SHORT_LEAD_HOURS,
    SHORTS_PER_EPISODE_BY_SLOT,
    DEFAULT_GENRE,
    STORY_GENRES,
    STORY_RESEARCH_QUERIES,
    STORY_YT_CATEGORY,
)
from src.database import (
    create_series,
    enqueue_publish,
    episodes_for_series,
    get_active_series,
    get_due_publish_items,
    get_playlist,
    get_slots,
    init_db,
    mark_publish_item,
    record_story_upload,
    set_playlist,
    update_series,
)
from src.packaging import choose_packaging, story_meta, thumb_text_for, title_for
from src.platform_metadata import build_long_posts, build_short_posts
from src.series_bible import new_bible, updated_bible
from src.series_planner import plan_for_slot
from src.story_pipeline import build_story_video
from src.story_shorts import build_scripted_shorts, build_story_shorts
from src.story_thumbnail import build_story_thumbnail
from src.strategy import performance_brief
from src.topic_ideas import pick_premise
from src.topic_research import research_niche
from src.youtube_uploader import add_to_playlist, append_to_description, ensure_playlist, upload_thumbnail, upload_video

from src import community
from src.config import AUTO_PUBLIC, PLAYLIST_DESCRIPTION, PLAYLIST_KEY, PLAYLIST_TITLE, YT_VISIBILITY
from src.database import last_long_video, unlisted_videos, update_video_fields
from src.database import mark_community_post_posted as db_mark_community_posted
from src.youtube_uploader import set_privacy

log = logging.getLogger("main_story")
PENDING_DIR = ROOT_DIR / "pending"                    # Shorts waiting for their Instagram post (the workflow caches this)
CHECKLIST_PATH = ROOT_DIR / "data" / "related_video_checklist.md"
_t0 = time.monotonic()


def step(name: str) -> None:
    log.info("=== STEP: %s === [elapsed: %.0fs]", name, time.monotonic() - _t0)


def _safe(label: str, fn, *args, **kwargs):
    """Run a secondary call; ANY exception (an unexpected API shape, a network error) is logged and becomes
    None, so Facebook / Instagram / playlists can never stop the Shorts, the queue or the database update
    after YouTube succeeded."""
    try:
        return fn(*args, **kwargs)
    except Exception as e:
        log.error("%s failed: %s: %s", label, type(e).__name__, e)
        return None


def _research(genre: str) -> dict | None:
    """Real recent YouTube data for this genre's niche; never fatal."""
    query = STORY_RESEARCH_QUERIES.get(genre, f"{genre} story narration")
    try:
        research = research_niche(query)
        if not research:
            return None
        log.info("Niche research %r: sample_size=%s, top tags=%s",
                 query, research.get("sample_size"), research.get("suggested_tags", [])[:5])
        return research
    except Exception as e:
        log.warning("Niche research failed (%s) — writing the story without it", e)
        return None


def _publish_youtube(path, post: dict, review: bool) -> str:
    """Upload to YouTube — NOT scheduled. Private in REVIEW_MODE, otherwise YT_VISIBILITY (unlisted by default: reachable by link, not
    searchable, never recommended until it is made public: `python main_story.py make-public`). Raises on failure."""
    return upload_video(
        path, post["title"], post["description"], post["tags"],
        privacy_status="private" if review else YT_VISIBILITY, category_id=STORY_YT_CATEGORY,
    )


def _publish_short(path, posts: dict, review: bool, done: dict | None = None, only: set | None = None) -> dict:
    """Publish one Short. `only` limits the platforms attempted ({"youtube"} at build time; None = every configured platform, which is
    what the daily queue does for the Facebook Reel and the Instagram Reel). Platforms already present (truthy) in `done` are NOT re-posted
    (retry safety: a retry must never create duplicates). Nothing is scheduled with a platform's own scheduler. Returns {platform: id-or-None}."""
    res = dict(done or {})
    wants = lambda name: only is None or name in only
    if wants("youtube") and not res.get("youtube"):
        try:
            res["youtube"] = _publish_youtube(path, posts["youtube"], review)
        except Exception as e:
            log.error("YouTube Short upload failed: %s", e)
            res["youtube"], res["youtube_error"] = None, str(e)
    if wants("facebook") and not res.get("facebook") and facebook_publisher.is_configured():
        res["facebook"] = _safe("Facebook Reel", facebook_publisher.publish_reel, path, posts["facebook"]["description"], published=not review)
    if wants("instagram") and not res.get("instagram") and instagram_publisher.is_configured():
        if review:
            res["instagram"] = "skipped (REVIEW_MODE)"
        else:
            res["instagram"] = _safe("Instagram Reel", instagram_publisher.publish_reel, path, posts["instagram"]["caption"])
    return res


def _short_complete(res: dict) -> bool:
    """Every CONFIGURED platform has an id (or was deliberately skipped)."""
    if not res.get("youtube"):
        return False
    if facebook_publisher.is_configured() and not res.get("facebook"):
        return False
    if instagram_publisher.is_configured() and not res.get("instagram"):
        return False
    return True


def _append_checklist(entries: list[str]) -> None:
    """data/related_video_checklist.md — one line per Short. YouTube's API has no field for a Short's
    "Related video", so this is the to-do list for linking each Short to its full episode in Studio."""
    CHECKLIST_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not CHECKLIST_PATH.exists():
        CHECKLIST_PATH.write_text(
            "# Related-video checklist\n\nYouTube Studio -> Content -> Shorts -> open the Short -> Edit -> "
            "Related video -> pick the episode listed. Tick a line when done.\n\n", encoding="utf-8")
    existing = CHECKLIST_PATH.read_text(encoding="utf-8")
    new = [e for e in entries if e.split(" -> ")[0] not in existing]
    if new:
        CHECKLIST_PATH.write_text(existing.rstrip("\n") + "\n" + "\n".join(new) + "\n", encoding="utf-8")


def _main_playlist() -> str | None:
    """The channel's ONE playlist: every long video joins it, in publishing order, so a viewer who finishes one video rolls into the next with
    autoplay instead of going back. Created on first use and remembered in the database."""
    pid = get_playlist(PLAYLIST_KEY)
    if not pid:
        pid = _safe("Playlist", ensure_playlist, PLAYLIST_TITLE, PLAYLIST_DESCRIPTION)
        if pid:
            set_playlist(PLAYLIST_KEY, pid)
    return pid


def _append_end_screen_checklist(line: str) -> None:
    """data/end_screen_checklist.md — YouTube's API cannot set end screens, so each new video adds one to-do: point the PREVIOUS video's end
    screen at this one (Studio -> Content -> the video -> Editor -> End screen -> Add element -> Video)."""
    path = ROOT_DIR / "data" / "end_screen_checklist.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text("# End-screen checklist\n\nThe YouTube API has no end screens. For each line: Studio -> Content -> open the FIRST video -> "
                        "Editor -> End screen -> Add element -> Video -> choose the second video. Tick the line when done.\n\n", encoding="utf-8")
    text = path.read_text(encoding="utf-8")
    if line.split(" -> ")[0] not in text:
        path.write_text(text.rstrip("\n") + "\n" + line + "\n", encoding="utf-8")


def _plan_community(story: dict, video_id: str, series_title: str, part_label: str, release: datetime) -> None:
    """Prepare the Community-tab posts for this episode (the API cannot post them — see src/community.py)."""
    from src.visual_generator import generate_scene_image
    posts = community.plan_posts(story, video_id=video_id, series_title=series_title, part_label=part_label, release=release.date())
    community.save_posts(posts, video_id, f"{series_title} — {part_label}", make_image=lambda concept, name: generate_scene_image(
        f"{concept}, grainy 35mm film photography, dark moody low-key lighting, no text", name, 1080, 1080))


def _slot_labels(slot_index: int) -> tuple[str, str]:
    """("Friday night", "premieres Friday 8 PM ET") for the slot's weekday — the spoken closing line and the
    description's "Next:" line."""
    slot = next(s for s in get_slots() if s["slot_index"] == slot_index)
    day = schedule.WEEKDAYS[slot["weekday"]]
    return (f"{day} night" if slot["hour_local"] >= 17 else day,
            f"premieres {schedule.describe_slot(slot['weekday'], slot['hour_local'], slot['minute'])}")


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------
def run_build(force: bool = False) -> int:
    init_db()
    now = datetime.now(timezone.utc)
    swap = schedule.evaluate_slots()
    if swap and AUTO_SLOT_SWAP:
        schedule.apply_slot_swap(swap)
    elif swap:
        log.info("Slot report suggests a change (not applied — AUTO_SLOT_SWAP is off): %s", swap["reason"])
    target = schedule.next_open_long_slot(now, force=force)
    if target is None:
        log.info("No weekly slot is open inside the next days — nothing to build.")
        return 0
    slot_index, slot_time = target
    review = REVIEW_MODE
    plan = plan_for_slot(slot_index, now=now)
    series, part_no, mode = plan.series, plan.part_no, plan.mode
    genre = series["genre"] if series else (os.getenv("STORY_GENRE") or DEFAULT_GENRE)
    if genre not in STORY_GENRES:
        raise ValueError(f"STORY_GENRE={genre!r} is not one of {STORY_GENRES}")
    next_when, next_label = _slot_labels(slot_index)
    log.info("Building %s part %d (%s) for slot %d = %s UTC | REVIEW_MODE=%s | %s", genre, part_no, mode,
             slot_index, slot_time.strftime("%Y-%m-%d %H:%M"), review, plan.reason)

    step("Niche research")
    research = _research(genre)

    # A NEW story gets its premise from the 70/20/10 demand mix (evergreen tropes / live US demand / seasonal); STORY_PREMISE
    # overrides it. A continuation never picks a topic — its bible decides.
    premise = os.getenv("STORY_PREMISE", "")
    topic = None
    if series is None and not premise:
        topic = _safe("Topic selection", pick_premise, genre, research)
        if topic:
            premise = topic["premise"]
            log.info("Topic [%s]: %s", topic["source"], topic["signal"])

    # What the channel has learned so far: the packaging experiments to run on this video and what to tell the writer.
    variants = _safe("Packaging choice", choose_packaging, research) or {
        "title_formula": "confession", "thumb_style": "cctv", "desc_variant": "hook", "tag_strategy": "mix", "cta_variant": "e0"}
    brief = _safe("Performance brief", performance_brief) or ""
    log.info("Packaging for this video: %s", variants)

    step("Episode: story + voices + images + video + audio layering")
    result = build_story_video(
        None if series else genre, premise=premise, research=research,
        series=series, part_no=part_no, mode=mode, planned_parts=plan.planned_parts, next_label=next_when,
        brief=brief, cta_variant=variants["cta_variant"])
    story, assets, long_path = result["story"], result["assets"], result["long_video_path"]
    series_title = series["title"] if series else story["series"]["title"]
    meta_series = {"title": series_title}

    step("Playlist + thumbnail + per-platform metadata")
    playlist_id = _main_playlist()
    playlist_url = f"https://www.youtube.com/playlist?list={playlist_id}" if playlist_id else None
    previous = episodes_for_series(series["id"]) if series else []
    prev_id = previous[-1]["video_id"] if previous else None
    chosen_title = title_for(story, variants["title_formula"])
    thumb_text = thumb_text_for(story, chosen_title)
    thumb = build_story_thumbnail(story, style=variants["thumb_style"], text=thumb_text)
    prev_url = f"https://youtu.be/{prev_id}" if prev_id else None
    long_posts = build_long_posts(story, research, series=meta_series, part_no=part_no, mode=mode, prev_url=prev_url,
                                  playlist_url=playlist_url, next_label=next_label, formula=variants["title_formula"],
                                  desc_variant=variants["desc_variant"], tag_strategy=variants["tag_strategy"])

    step("Publish the episode: YouTube")
    yt_long = _publish_youtube(long_path, long_posts["youtube"], review)   # raises -> run fails (primary platform)
    if thumb:
        _safe("Thumbnail upload", upload_thumbnail, yt_long, thumb)

    # Only now — the upload succeeded — does the story become part of the show's database.
    if series is None:
        bible = new_bible(story)
        bible["voice_map"] = assets["voice_map"]
        series_id = create_series(series_title, genre, story["pillar"], story["series"]["planned_parts"], slot_index, bible)
        if playlist_id:
            update_series(series_id, playlist_id=playlist_id)
    else:
        series_id = series["id"]
        bible = updated_bible(series["bible"], story, assets["voice_map"])
    finished = mode == "finale"
    update_series(series_id, parts_done=part_no, bible=bible,
                  **({"status": "finished", "finished_at": datetime.now(timezone.utc).isoformat()} if finished else {}))
    record_story_upload(
        yt_long, long_posts["youtube"]["title"], story["pillar"], story.get("recurring_character_used", ""),
        kind="long", genre=genre, series_id=series_id, part_no=part_no, slot_index=slot_index,
        publish_at=slot_time.isoformat(), visibility="private" if review else YT_VISIBILITY,
        packaging={**variants, "thumb_text": thumb_text},
        meta=story_meta(story, series_title=series_title, part_no=part_no, mode=mode, prev_url=prev_url,
                        playlist_url=playlist_url, next_label=next_label))
    log.info("YouTube episode: https://youtu.be/%s (%s; slot %s UTC)", yt_long, "private (review)" if review else YT_VISIBILITY, f"{slot_time:%Y-%m-%d %H:%M}")
    if playlist_id:
        _safe("Add to playlist", add_to_playlist, playlist_id, yt_long)
    last = last_long_video(exclude=yt_long)
    if last:                                   # the previous long video: tell viewers (and the end-screen to-do) where to go next
        _safe("Previous video's 'Next video' link", append_to_description, last["video_id"], f"▶ Next video: https://youtu.be/{yt_long}")
        _safe("End-screen checklist", _append_end_screen_checklist, community.end_screen_line(
            last["video_id"], last.get("title") or "", yt_long, long_posts["youtube"]["title"]))

    step("Publish the episode: Facebook")
    fb_long = _safe("Facebook long video", facebook_publisher.publish_long_video, long_path,
                    long_posts["facebook"]["title"], long_posts["facebook"]["description"],
                    published=not review)

    step("Shorts: render")
    want = SHORTS_PER_EPISODE_BY_SLOT[slot_index] if slot_index < len(SHORTS_PER_EPISODE_BY_SLOT) else 2
    part_label = "FINAL PART" if finished else f"PART {part_no}"
    # one banner for every platform: "related video" exists only on YouTube, so it points at the channel instead
    banner = f"FULL STORY: {part_label} ON YOUTUBE — {CHANNEL_NAME.upper()}"
    # Shorts have their OWN script (hook, loop, follow call) — see src/shorts_writer.py. Cutting them from the episode is the fallback.
    shorts = _safe("Scripted Shorts", build_scripted_shorts, assets, story, want, banner, series_title=series_title,
                   part_label=part_label.title(), part_no=part_no, finale=finished, brief=brief) or []
    if not shorts:
        log.warning("Scripted Shorts unavailable — cutting the Shorts from the episode instead")
        shorts = build_story_shorts(assets, want, cta_text=banner, cta_seed=f"{series_id}|{part_no}", finale=finished, part_no=part_no)
    if not shorts:
        log.error("No Short could be rendered for this episode — the long video is already scheduled")
    short_times = schedule.next_short_slots(slot_time - timedelta(hours=SHORT_LEAD_HOURS), len(shorts), now=now)
    summary = {"series": series_title, "part": part_no, "mode": mode, "genre": genre, "pillar": story["pillar"],
               "title": long_posts["youtube"]["title"], "packaging": variants, "youtube_long": yt_long, "facebook_long": fb_long,
               "goes_public": slot_time.isoformat(), "review_mode": review,
               "topic": {"source": topic["source"], "signal": topic["signal"]} if topic else None, "shorts": []}
    checklist = []

    for k, (short, when) in enumerate(zip(shorts, short_times)):
        posts = build_short_posts(story, research, short, yt_long, series=meta_series, part_no=part_no, mode=mode,
                                  playlist_url=playlist_url)
        step(f"Shorts: upload #{k + 1} to YouTube ({'private' if review else YT_VISIBILITY}); Facebook + Instagram go out {when:%a %d %b %H:%M} UTC")
        res = _publish_short(short["path"], posts, review, only={"youtube"})
        if res.get("youtube"):
            record_story_upload(
                res["youtube"], posts["youtube"]["title"], story["pillar"], story.get("recurring_character_used", ""),
                kind="short", parent_video_id=yt_long, genre=genre, series_id=series_id, part_no=part_no,
                slot_index=slot_index, publish_at=when.isoformat(), visibility="private" if review else YT_VISIBILITY)
            checklist.append(f"- [ ] https://youtu.be/{res['youtube']} -> https://youtu.be/{yt_long} ({series_title}, {part_label.title()})")
        entry = {"n": k + 1, "goes_public": when.isoformat(), "published": res}
        if not review:
            PENDING_DIR.mkdir(parents=True, exist_ok=True)
            queued = PENDING_DIR / f"s{series_id}-p{part_no}-short{k + 1}.mp4"      # unique per story+part, never title-based
            shutil.copy(short["path"], queued)
            entry["queued_id"] = enqueue_publish(when.isoformat(), str(queued.relative_to(ROOT_DIR)), {"posts": posts}, result=res)
        summary["shorts"].append(entry)

    _safe("Related-video checklist", _append_checklist, checklist)
    _safe("Community posts", _plan_community, story, yt_long, series_title, part_label.title(), slot_time)
    (OUTPUT_DIR / "last_run.json").write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    log.info("RUN COMPLETE: %s", json.dumps(summary, default=str))
    return 0


def run_make_public(only_due: bool = False) -> int:
    """Flip every video the bot uploaded as UNLISTED to public (all of them, or with `only_due` those whose slot time has passed). Unlisted
    videos are not searchable or recommended, so nothing is discovered until this runs: Actions -> Run workflow -> command make-public, or
    AUTO_PUBLIC=1 to let the queue job do it at each slot."""
    init_db()
    done = 0
    for v in unlisted_videos(datetime.now(timezone.utc) if only_due else None):
        if set_privacy(v["video_id"], "public"):
            update_video_fields(v["video_id"], visibility="public")
            done += 1
            log.info("Made public: https://youtu.be/%s (%s)", v["video_id"], v.get("title"))
    log.info("make-public: %d video(s) are now public", done)
    return 0


def run_publish_queue() -> int:
    """Post what is due: the Facebook Reel and the Instagram Reel of each Short (the YouTube Short was uploaded when the episode was built),
    one a day at its slot time; with AUTO_PUBLIC the videos whose slot has passed are also made public."""
    init_db()
    if AUTO_PUBLIC:
        _safe("Auto-public", run_make_public, True)
    items = get_due_publish_items()
    if not items:
        log.info("Publish queue: nothing due.")
        return 0
    review = REVIEW_MODE
    for item in items:
        path = ROOT_DIR / item["file_path"]
        if not path.exists():
            log.error("Queued file is missing (%s) — likely a workflow-cache miss; marking failed.", path)
            mark_publish_item(item["id"], "failed", {"error": "file missing"})
            continue
        previous = json.loads(item["result"]) if item.get("result") else {}
        step(f"Publish queued Short #{item['id']}")
        res = _publish_short(path, item["payload"]["posts"], review, done=previous)
        complete = _short_complete(res)
        mark_publish_item(item["id"], "done" if complete else "pending", res)
        log.info("Queued Short #%s: %s -> %s", item["id"], "DONE" if complete else "partial (will retry)", res)
        if complete:
            path.unlink(missing_ok=True)
    return 0


def run_schedule() -> int:
    """Print the slots, what they have achieved, and the stories on air."""
    init_db()
    now = datetime.now(timezone.utc)
    print("WEEKLY SLOTS (US Eastern):")
    for row in schedule.slot_report():
        print(f"  slot {row['slot_index']}: {row['when']:<22} episodes with data: {row['n']}  avg views: {row['avg_views']:.0f}")
    print("\nSTORIES ON AIR:")
    for s in get_active_series() or []:
        print(f"  #{s['id']} {s['title']!r} [{s['genre']}] slot {s['slot_index']}: {s['parts_done']}/{s['planned_parts']} parts")
    print("\nOPEN SLOTS in the next days:")
    for idx, t in schedule.open_long_slots(now):
        print(f"  slot {idx}: {t:%a %Y-%m-%d %H:%M} UTC")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Hey Darky story bot")
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build", help="fill the next open weekly slot (one episode + its Shorts)")
    b.add_argument("--force", action="store_true", help="look two weeks ahead instead of the usual lead window")
    sub.add_parser("publish-queue", help="post what is due (Instagram)")
    sub.add_parser("schedule", help="print the slots, the stories and what is open")
    sub.add_parser("make-public", help="make every unlisted video the bot uploaded public")
    cd = sub.add_parser("community-done", help="mark a prepared Community post as posted")
    cd.add_argument("post_id", type=int)
    args = parser.parse_args(argv)
    if args.command == "build":
        return run_build(args.force)
    if args.command == "make-public":
        return run_make_public()
    if args.command == "community-done":
        init_db()
        db_mark_community_posted(args.post_id)
        return 0
    return run_publish_queue() if args.command == "publish-queue" else run_schedule()


if __name__ == "__main__":
    (ROOT_DIR / "logs").mkdir(exist_ok=True)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.StreamHandler(sys.stdout), logging.FileHandler(ROOT_DIR / "logs" / "story_bot.log")],
    )
    try:
        sys.exit(main())
    except Exception:
        log.exception("Story bot run failed")
        sys.exit(1)
