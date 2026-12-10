"""
Daily analytics job (.github/workflows/story-analytics.yml, 02:30 UTC): the half of the loop that LEARNS.

  1. for every video old enough to have stable numbers: views, retention, watch minutes, subscribers gained, and for long videos the
     click-through rate, the retention curve (hook / middle / end / biggest drop) and the share of views from YouTube search;
  2. re-package long videos that are not earning clicks (src/repackage.py);
  3. post the first discussion comment on new long videos;
  4. record progress toward the subscriber / watch-hour goals and log how each weekly slot performs.
Each step is independent and none can fail the job: analytics being unavailable (e.g. a token without the analytics scope) just means
the bot keeps writing with what it knows.
"""
import logging
import sys
from datetime import datetime, timezone

from src import database as db
from src import repackage, schedule
from src.youtube_analytics import (
    fetch_channel_goals,
    fetch_ctr_and_impressions,
    fetch_retention_curve,
    fetch_search_share,
    fetch_video_stats,
)

log = logging.getLogger(__name__)
WINDOW_DAYS = 28


def _guard(label, fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except Exception as e:
        log.error("%s failed: %s: %s", label, type(e).__name__, e)
        return None


def run_story_analytics_sync() -> int:
    """Returns how many videos got fresh numbers."""
    db.init_db()
    updated = 0
    for row in db.get_story_videos_for_stats():
        vid, is_long = row["video_id"], (row["kind"] or "long") == "long"
        stats = _guard(f"stats {vid}", fetch_video_stats, vid, days_back=WINDOW_DAYS)
        if not stats:
            continue
        db.update_story_performance(vid, avg_view_percentage=stats["averageViewPercentage"], views=stats["views"])
        db.update_video_fields(vid, watch_minutes=stats.get("minutesWatched"), subs_gained=stats.get("subscribersGained"))
        if is_long:
            ctr, impressions = _guard(f"ctr {vid}", fetch_ctr_and_impressions, vid, days_back=WINDOW_DAYS) or (None, None)
            db.update_video_fields(vid, ctr=ctr, impressions=impressions)
            curve = _guard(f"retention {vid}", fetch_retention_curve, vid)
            if curve:
                db.update_video_fields(vid, ret_hook=curve["hook"], ret_mid=curve["mid"], ret_end=curve["end"], drop_at=curve["drop_at"])
            db.update_video_fields(vid, search_share=_guard(f"search {vid}", fetch_search_share, vid, days_back=WINDOW_DAYS))
        updated += 1
        log.info("%s %s: %d views, %.0f%% retention%s", "long" if is_long else "short", vid, stats["views"],
                 stats["averageViewPercentage"] * 100, f", {stats['subscribersGained']} subs" if stats.get("subscribersGained") else "")
    now = datetime.now(timezone.utc)
    for action in _guard("re-packaging", repackage.run_repackaging, now) or []:
        log.info("Re-packaging: %s", action)
    n = _guard("first comments", repackage.run_first_comments, now)
    if n:
        log.info("Posted %d first comment(s)", n)
    _guard("goal snapshot", repackage.snapshot_goals, now, fetch=fetch_channel_goals)
    for r in _guard("slot report", schedule.slot_report) or []:
        log.info("Slot report — slot %d %s: %d episodes with data, avg views %.0f, avg retention %.2f",
                 r["slot_index"], r["when"], r["n"], r["avg_views"], r["avg_retention"])
    return updated


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", handlers=[logging.StreamHandler(sys.stdout)])
    try:
        n = run_story_analytics_sync()
        log.info("Story analytics sync done: %d videos updated", n)
    except Exception:
        log.exception("Story analytics sync failed")
        sys.exit(1)
