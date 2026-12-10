"""
Re-packaging: a published video whose thumbnail + title are not earning clicks is changed — new thumbnail, then a new title, then
both — and each change is MEASURED before the next one, until the result is good or the attempts run out (then the best variant seen
is put back). This is the "thumbnail / title / tags / description keep upgrading until the result comes" loop, for videos already live.

The cycle for one long video (REPACK_MIN_AGE_DAYS..REPACK_MAX_AGE_DAYS old, REPACK_GAP_DAYS between steps):
    measure the packaging it wears now since it was applied    CTR (>= CTR_TARGET is good) when the Analytics API gives it, else
                                                               views per day against the channel's other videos / a floor
    good  -> stop, keep it                                     unknown -> wait for more data
    bad   -> attempt 1: new thumbnail look + new words    attempt 2: new title formula + new description opening + new tag order
             attempt 3: new thumbnail AND new title    (after attempt 3's window: restore the best variant measured)
Every step is recorded in packaging_history, so nothing is repeated and the results are visible. All network and image work is injected
(`analytics`, `apply`) so the whole policy is testable without YouTube.
"""
import logging
from datetime import datetime, timedelta, timezone

from src import database as db
from src.config import (
    AUTO_FIRST_COMMENT,
    CTR_TARGET,
    GOAL_SUBSCRIBERS,
    GOAL_WATCH_HOURS,
    REPACK_GAP_DAYS,
    REPACK_MAX_AGE_DAYS,
    REPACK_MAX_ATTEMPTS,
    REPACK_MIN_AGE_DAYS,
    REPACK_MIN_IMPRESSIONS,
    REPACK_MIN_VIEWS_PER_DAY,
    REPACK_PER_RUN,
)
from src.strategy import baseline_views_per_day, choose_variant

log = logging.getLogger(__name__)
DONE = 99                                              # repack_attempts value meaning "finished with this video"


def _dt(text: str) -> datetime:
    d = datetime.fromisoformat(text)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def window_metrics(video_id: str, start: datetime, now: datetime, analytics) -> dict:
    """What one packaging achieved between `start` and `now`: CTR + impressions (when available), views, views per day, retention."""
    ctr, impressions = analytics.fetch_ctr_and_impressions(video_id, start=start.date(), end=now.date())
    stats = analytics.fetch_video_stats(video_id, start=start.date(), end=now.date())
    days = max((now - start).total_seconds() / 86400, 1.0)
    return {"ctr": ctr, "impressions": impressions, "views": stats["views"] if stats else None,
            "views_per_day": (stats["views"] / days) if stats else None,
            "retention": stats["averageViewPercentage"] if stats else None, "days": round(days, 1)}


def verdict(m: dict, baseline: float | None) -> str:
    """good | bad | unknown for a packaging window. CTR decides when it is reliable (enough impressions); otherwise views per day:
    below max(floor, half the channel's typical) is weak, above 80% of the channel's typical (or 3x the floor on a channel with
    nothing to compare against) is fine, in between waits for more data."""
    if m.get("ctr") is not None and (m.get("impressions") or 0) >= REPACK_MIN_IMPRESSIONS:
        return "good" if m["ctr"] >= CTR_TARGET else "bad"
    vpd = m.get("views_per_day")
    if vpd is None:
        return "unknown"
    if vpd < max(REPACK_MIN_VIEWS_PER_DAY, 0.5 * (baseline or 0)):
        return "bad"
    if (baseline and vpd >= 0.8 * baseline) or (not baseline and vpd >= 3 * REPACK_MIN_VIEWS_PER_DAY):
        return "good"
    return "unknown"


def _score(row: dict):
    m = row.get("metrics_after") or {}
    return m.get("ctr") if m.get("ctr") is not None and (m.get("impressions") or 0) >= REPACK_MIN_IMPRESSIONS else None, m.get("views_per_day") or 0.0


def best_row(rows: list[dict]) -> dict:
    """The packaging with the best measured result: by CTR when every measured row has one, else by views per day."""
    measured = [r for r in rows if r.get("metrics_after")]
    if not measured:
        return rows[0]
    if all(_score(r)[0] is not None for r in measured):
        return max(measured, key=lambda r: _score(r)[0])
    return max(measured, key=lambda r: _score(r)[1])


def _plan_attempt(video: dict, hist: list[dict], n: int) -> dict:
    """What attempt n changes. Options a video has already worn are excluded, so nothing is repeated."""
    used_styles = tuple({h["thumb_style"] for h in hist if h.get("thumb_style")})
    used_formulas = tuple({h["title_formula"] for h in hist if h.get("title_formula")})
    change: dict = {}
    if n in (1, 3):
        change["style"] = choose_variant("thumb_style", exclude=used_styles)
        change["text_offset"] = n
    if n in (2, 3):
        change["formula"] = choose_variant("title_formula", exclude=used_formulas)
    if n == 2:
        change["desc_variant"] = choose_variant("desc_variant", exclude=(video.get("desc_variant") or "",))
        change["tag_strategy"] = choose_variant("tag_strategy", exclude=(video.get("tag_strategy") or "",))
    return change


def _apply_live(video: dict, change: dict) -> dict | None:
    """Do the change on YouTube: regenerate the thumbnail (new look / new words), rebuild title + description + tags from the stored
    story data, upload them. Returns {"title", "thumb_style", "thumb_text", "title_formula"} or None if nothing could be applied."""
    from src.packaging import thumb_text_for, title_for
    from src.platform_metadata import build_long_posts
    from src.story_thumbnail import build_story_thumbnail
    from src.youtube_uploader import update_video, upload_thumbnail

    meta = video.get("meta") or {}
    story = dict(meta.get("story") or {})
    if not story:
        return None
    series = {"title": meta["series_title"]} if meta.get("series_title") else None
    formula = change.get("formula") or video.get("title_formula") or "confession"
    posts = build_long_posts(story, None, series=series, part_no=meta.get("part_no"), mode=meta.get("mode"), prev_url=meta.get("prev_url"),
                             playlist_url=meta.get("playlist_url"), next_label=meta.get("next_label") or "", formula=formula,
                             desc_variant=change.get("desc_variant") or video.get("desc_variant") or "hook",
                             tag_strategy=change.get("tag_strategy") or video.get("tag_strategy") or "mix")
    result = {"title": posts["youtube"]["title"], "title_formula": formula, "thumb_style": video.get("thumb_style"), "thumb_text": video.get("thumb_text")}
    ok = False
    if "style" in change or "text" in change or "text_offset" in change:
        text = change["text"] if "text" in change else thumb_text_for(story, title_for(story, formula), offset=change.get("text_offset", 0))
        thumb_story = {**story, "part_no": meta.get("part_no"), "mode": meta.get("mode"), "series": series}
        thumb = build_story_thumbnail(thumb_story, style=change.get("style") or video.get("thumb_style"), text=text)
        if thumb is not None:
            upload_thumbnail(video["video_id"], thumb)
            result.update(thumb_style=change.get("style") or video.get("thumb_style"), thumb_text=text)
            ok = True
    if {"formula", "desc_variant", "tag_strategy"} & set(change):
        ok = update_video(video["video_id"], title=posts["youtube"]["title"], description=posts["youtube"]["description"],
                          tags=posts["youtube"]["tags"]) or ok
    return result if ok else None


def run_repackaging(now: datetime | None = None, *, analytics=None, apply=None, limit: int = REPACK_PER_RUN) -> list[dict]:
    """One pass over the live long videos (see the module docstring). Returns what was done: [{"video_id", "action", ...}]."""
    if analytics is None:
        from src import youtube_analytics as analytics
    apply = apply or _apply_live
    now = now or datetime.now(timezone.utc)
    baseline = baseline_views_per_day(now)
    actions: list[dict] = []
    for video in db.long_videos(REPACK_MIN_AGE_DAYS, REPACK_MAX_AGE_DAYS, now):
        if len(actions) >= limit:
            break
        vid = video["video_id"]
        if (video.get("repack_attempts") or 0) >= DONE or not (video.get("meta") or {}).get("story"):
            continue
        hist = db.history_for(vid)
        if not hist:
            db.add_packaging_history(vid, 0, video.get("title") or "", video.get("title_formula"), video.get("thumb_style"), video.get("thumb_text"),
                                     applied_at=now.isoformat())
            hist = db.history_for(vid)
        cur = hist[-1]
        start = _dt(video["publish_at"] or video["uploaded_at"]) if cur["attempt"] == 0 else _dt(cur["applied_at"])
        if now - start < timedelta(days=REPACK_GAP_DAYS):
            continue                                                     # not enough time for a clean measurement
        m = window_metrics(vid, start, now, analytics)
        db.update_packaging_history(cur["id"], metrics_after=m)
        hist = db.history_for(vid)
        v = verdict(m, baseline)
        if v == "unknown":
            continue
        if v == "good":
            db.update_packaging_history(cur["id"], outcome="good")
            db.update_video_fields(vid, repack_attempts=DONE)
            log.info("Packaging of %s is working (%s) — keeping it", vid, _describe(m))
            actions.append({"video_id": vid, "action": "keep", "metrics": m})
            continue
        attempts = video.get("repack_attempts") or 0
        if attempts >= REPACK_MAX_ATTEMPTS:                              # every idea tried: put the best one back
            best = best_row(hist)
            if best["id"] != cur["id"]:
                res = apply(video, {"formula": best.get("title_formula"), "style": best.get("thumb_style"), "text": best.get("thumb_text")})
                db.update_packaging_history(best["id"], outcome="restored")
                log.info("Packaging of %s: restored the best variant seen (attempt %s)", vid, best["attempt"])
                actions.append({"video_id": vid, "action": "restore", "attempt": best["attempt"], "applied": bool(res)})
            db.update_video_fields(vid, repack_attempts=DONE)
            continue
        n = attempts + 1
        change = _plan_attempt(video, hist, n)
        res = apply(video, change)
        if not res:
            log.warning("Re-packaging attempt %d of %s could not be applied", n, vid)
            continue
        db.update_packaging_history(cur["id"], outcome="tested")
        db.add_packaging_history(vid, n, res["title"], res.get("title_formula"), res.get("thumb_style"), res.get("thumb_text"), metrics_before=m,
                                 applied_at=now.isoformat())
        db.update_video_fields(vid, title=res["title"], title_formula=res.get("title_formula"), thumb_style=res.get("thumb_style"),
                               thumb_text=res.get("thumb_text"), desc_variant=change.get("desc_variant"), tag_strategy=change.get("tag_strategy"),
                               repack_attempts=n, last_repack_at=now.isoformat())
        log.info("Re-packaged %s (attempt %d, %s): %s", vid, n, _describe(m), {k: v2 for k, v2 in change.items()})
        actions.append({"video_id": vid, "action": "repackage", "attempt": n, "change": change, "before": m})
    return actions


def _describe(m: dict) -> str:
    return (f"CTR {m['ctr']:.1%} on {m.get('impressions')} impressions" if m.get("ctr") is not None else
            f"{(m.get('views_per_day') or 0):.0f} views/day")


# --------------------------------------------------------------------------------------- the first comment
def run_first_comments(now: datetime | None = None, *, post=None, limit: int = 3) -> int:
    """One discussion-starting comment (the story's own engagement question) on each new long video, once it is public. Comments
    are the strongest cheap engagement signal for a new channel, and the question is the first thing a viewer sees below the video.
    Replying to viewers stays human (automated replies read as spam)."""
    if not AUTO_FIRST_COMMENT:
        return 0
    if post is None:
        from src.youtube_uploader import post_comment as post
    now = now or datetime.now(timezone.utc)
    done = 0
    for v in db.long_videos(0, 7, now):
        if done >= limit:
            break
        question = (v.get("meta") or {}).get("engagement_question")
        public_since = _dt(v["publish_at"] or v["uploaded_at"])
        if v.get("comment_posted") or not question or now - public_since < timedelta(minutes=30):
            continue
        if post(v["video_id"], question):
            db.update_video_fields(v["video_id"], comment_posted=1)
            done += 1
    return done


# --------------------------------------------------------------------------------------- the goal
def snapshot_goals(now: datetime | None = None, *, fetch=None) -> dict | None:
    """Record where the channel stands against its two targets and log the progress."""
    if fetch is None:
        from src.youtube_analytics import fetch_channel_goals as fetch
    now = now or datetime.now(timezone.utc)
    g = fetch()
    if not g:
        return None
    db.save_goal_snapshot(now.date().isoformat(), g.get("subscribers"), g.get("long_hours"), g.get("short_hours"), g.get("views_28d"))
    subs, hours = g.get("subscribers"), g.get("long_hours")
    log.info("GOAL PROGRESS — subscribers: %s / %s (%s) | long-form watch hours (last 365 days): %s / %s (%s) | Shorts hours: %s | views (28 d): %s",
             f"{subs:,}" if subs is not None else "?", f"{GOAL_SUBSCRIBERS:,}", f"{subs / GOAL_SUBSCRIBERS:.0%}" if subs is not None else "?",
             f"{hours:,.0f}" if hours is not None else "?", f"{GOAL_WATCH_HOURS:,}", f"{hours / GOAL_WATCH_HOURS:.0%}" if hours is not None else "?",
             f"{g['short_hours']:,.0f}" if g.get("short_hours") is not None else "?", g.get("views_28d"))
    return g
