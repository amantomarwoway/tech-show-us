"""
Real performance numbers from the YouTube Analytics API (v2) — the raw material of the bot's learning loop
(src/story_analytics_sync.py -> src/strategy.py -> src/repackage.py).

What is read (all for the channel's OWN videos; needs the yt-analytics.readonly scope on the refresh token):
  * fetch_video_stats       views, watch minutes, average view duration / percentage, subscribers gained
  * fetch_ctr               thumbnail impressions + click-through rate for any date window (best effort: Google added the
                            metrics in 2026 and behaviour has been inconsistent, so a failure returns None and the
                            learning continues on views and retention)
  * fetch_retention_curve   how much of the audience is still watching at ~30 s, the middle and the end, and where the
                            biggest drop is — the number that says whether a HOOK works
  * fetch_search_share      the share of views that came from YouTube search — whether titles/tags are found
  * fetch_channel_goals     subscribers + watch hours of the last 365 days, long-form and Shorts apart (the two YPP numbers)
Every function returns None instead of raising: analytics being unavailable must never stop a run.
"""
import logging
from datetime import date, timedelta

from src.youtube_uploader import _get_credentials, _get_youtube_client

log = logging.getLogger(__name__)
_scope_hint_shown = False


def _analytics_client():
    from googleapiclient.discovery import build

    return build("youtubeAnalytics", "v2", credentials=_get_credentials(), cache_discovery=False)


def _hint(exc: Exception) -> None:
    """403 'insufficient permissions' = the refresh token was minted without the analytics scope. Say so ONCE, clearly."""
    global _scope_hint_shown
    text = str(exc).lower()
    if not _scope_hint_shown and ("insufficient" in text or "forbidden" in text or "403" in text):
        _scope_hint_shown = True
        log.error("YouTube Analytics refused the request (%s). The refresh token needs the scope "
                  "https://www.googleapis.com/auth/yt-analytics.readonly — create a new token with it (plus youtube.upload and "
                  "youtube.force-ssl) and update the YT_REFRESH_TOKEN secret.", str(exc)[:120])


def _report(metrics: str, *, start: date, end: date, filters: str | None = None, dimensions: str | None = None) -> list:
    kwargs = dict(ids="channel==MINE", startDate=start.isoformat(), endDate=end.isoformat(), metrics=metrics)
    if filters:
        kwargs["filters"] = filters
    if dimensions:
        kwargs["dimensions"] = dimensions
    return _analytics_client().reports().query(**kwargs).execute().get("rows") or []


def _query(video_id: str, metrics: str, days_back: int = 28, *, start: date | None = None, end: date | None = None) -> list | None:
    end = end or date.today()
    start = start or (end - timedelta(days=days_back))
    rows = _report(metrics, start=start, end=end, filters=f"video=={video_id}")
    return rows[0] if rows else None


def fetch_video_stats(video_id: str, days_back: int = 28, *, start: date | None = None, end: date | None = None) -> dict | None:
    """{"views", "averageViewDuration", "averageViewPercentage" (a FRACTION: 0.62 = 62%), "minutesWatched",
    "subscribersGained"} or None when there is no data yet."""
    try:
        row = _query(video_id, "views,averageViewDuration,averageViewPercentage,estimatedMinutesWatched,subscribersGained",
                     days_back, start=start, end=end)
    except Exception as e:
        _hint(e)
        log.warning("Analytics stats failed for %s: %s", video_id, e)
        return None
    if not row:
        return None
    views, avg_dur, avg_pct = row[0], row[1], row[2]
    return {"views": int(views or 0), "averageViewDuration": float(avg_dur or 0), "averageViewPercentage": float(avg_pct or 0) / 100.0,
            "minutesWatched": float(row[3]) if len(row) > 3 and row[3] is not None else None,
            "subscribersGained": int(row[4]) if len(row) > 4 and row[4] is not None else None}


def fetch_ctr_and_impressions(video_id: str, days_back: int = 28, *, start: date | None = None,
                              end: date | None = None) -> tuple[float | None, int | None]:
    """(click-through rate as a fraction, impressions) for the window, or (None, None) when unavailable."""
    try:
        row = _query(video_id, "videoThumbnailImpressions,videoThumbnailImpressionsClickRate", days_back, start=start, end=end)
    except Exception as e:
        _hint(e)
        log.info("CTR not available for %s (%s) — learning continues on views and retention", video_id, e)
        return None, None
    if not row or len(row) < 2 or row[1] is None:
        return None, None
    ctr = float(row[1])
    return (ctr / 100.0 if ctr > 1 else ctr), (int(row[0]) if row[0] is not None else None)


def fetch_ctr(video_id: str, days_back: int = 28, *, start: date | None = None, end: date | None = None) -> float | None:
    return fetch_ctr_and_impressions(video_id, days_back, start=start, end=end)[0]


def fetch_retention_curve(video_id: str, days_back: int = 120) -> dict | None:
    """{"hook", "mid", "end", "drop_at"}: the audience-retention report has 100 points (elapsedVideoTimeRatio 0.01..1.0 with
    audienceWatchRatio = the share still watching). hook = the point at ~30 seconds of a 17-minute video (3%), mid = 50%,
    end = 95%, drop_at = where (0-1) the single biggest fall happens after the first 2%."""
    end = date.today()
    try:
        rows = _report("audienceWatchRatio", start=end - timedelta(days=days_back), end=end,
                       filters=f"video=={video_id}", dimensions="elapsedVideoTimeRatio")
    except Exception as e:
        _hint(e)
        log.info("Retention curve not available for %s (%s)", video_id, e)
        return None
    pts = sorted((float(r[0]), float(r[1])) for r in rows if len(r) >= 2 and r[1] is not None)
    if len(pts) < 10:
        return None

    def at(ratio: float) -> float:
        return min(pts, key=lambda p: abs(p[0] - ratio))[1]

    drops = [(pts[i][1] - pts[i + 1][1], pts[i + 1][0]) for i in range(1, len(pts) - 1)]
    return {"hook": at(0.03), "mid": at(0.50), "end": at(0.95), "drop_at": max(drops)[1] if drops else None}


def fetch_search_share(video_id: str, days_back: int = 28) -> float | None:
    """Share (0-1) of the video's views that came from YouTube search."""
    end = date.today()
    try:
        rows = _report("views", start=end - timedelta(days=days_back), end=end, filters=f"video=={video_id}",
                       dimensions="insightTrafficSourceType")
    except Exception as e:
        _hint(e)
        return None
    total = sum(float(r[1]) for r in rows if len(r) >= 2 and r[1] is not None)
    if total <= 0:
        return None
    return sum(float(r[1]) for r in rows if r[0] == "YT_SEARCH") / total


def fetch_channel_goals() -> dict | None:
    """{"subscribers", "long_hours", "short_hours", "views_28d"} — the two YouTube Partner Programme numbers: subscribers
    and watch hours of the last 365 days (long-form and Shorts apart). Missing parts are None."""
    out = {"subscribers": None, "long_hours": None, "short_hours": None, "views_28d": None}
    try:
        items = _get_youtube_client().channels().list(part="statistics", mine=True).execute().get("items", [])
        if items:
            out["subscribers"] = int(items[0]["statistics"].get("subscriberCount", 0))
    except Exception as e:
        log.info("Subscriber count unavailable: %s", e)
    end = date.today()
    try:
        rows = _report("estimatedMinutesWatched,views", start=end - timedelta(days=365), end=end, dimensions="creatorContentType")
        for r in rows:
            hours = float(r[1]) / 60.0
            if r[0] == "VIDEO_ON_DEMAND":
                out["long_hours"] = (out["long_hours"] or 0) + hours
            elif r[0] == "SHORTS":
                out["short_hours"] = (out["short_hours"] or 0) + hours
    except Exception as e:
        _hint(e)
        log.info("Watch-hour totals unavailable: %s", e)
    try:
        rows = _report("views", start=end - timedelta(days=28), end=end)
        out["views_28d"] = int(rows[0][0]) if rows else 0
    except Exception as e:
        log.info("28-day views unavailable: %s", e)
    return out if any(v is not None for v in out.values()) else None
