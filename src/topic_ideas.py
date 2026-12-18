"""
Where a NEW story's premise comes from. The channel does not chase news ("trending" is meaningless for horror and crime:
yesterday's headline is a dead video tomorrow) — it gives viewers a FAMILIAR, proven fear in a new, specific story, and uses
live data only to steer which familiar fear to pick. The mix (config.TOPIC_MIX):

  70%  evergreen tropes     night shift at a gas station, driving alone at night, the unsolved small-town disappearance ...
  20%  live demand          (a) YouTube Autocomplete with gl=US — "alphabet soup": a seed phrase plus each letter, free, no
                                key — returns what US viewers are typing into the search box right now;
                            (b) OUTLIERS — the free channel RSS feeds (https://www.youtube.com/feeds/videos.xml?channel_id=...,
                                no API quota; each entry carries its view count) of the channels the niche research already
                                found: a video from the last 14 days with >= 3x its channel's median views is the algorithm
                                pushing that ANGLE right now.
  10%  seasonal             US weather and calendar: blizzard / snowed-in cabin in winter, summer camp in July ...

COPYRIGHT AND PLATFORM RULES, BUILT IN: nothing from another creator's story is ever read, kept or passed on — only a search
phrase or a title (a signal of demand), and the instruction to the writer says to copy no title, plot, setting or character.
Reddit is deliberately NOT a source: since 2026 it answers unauthenticated requests from datacenter IPs (GitHub Actions) with
403, and its data terms restrict commercial use. Every network read here is optional: any failure just falls back to an
evergreen trope.
"""
import logging
import random
import re
import statistics
import time
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timedelta, timezone

import requests

from src.config import (
    TOPIC_MAX_CHANNELS,
    TOPIC_MIX,
    TOPIC_OUTLIER_DAYS,
    TOPIC_OUTLIER_MIN_VIEWS,
    TOPIC_OUTLIER_RATIO,
)

log = logging.getLogger(__name__)
_UA = {"User-Agent": "Mozilla/5.0 (compatible; HeyDarkyBot/1.0)"}
AUTOCOMPLETE_URL = "https://suggestqueries.google.com/complete/search"
CHANNEL_FEED_URL = "https://www.youtube.com/feeds/videos.xml"
LETTERS = "abcdefghilmnoprstw"

PLACES = ("a gas station off Route 9 at 3 AM", "a 24-hour laundromat", "a school-bus stop on a foggy morning", "a roadside motel",
          "a grocery store after closing", "a hospital night ward", "an interstate rest stop", "a church basement",
          "a suburban cul-de-sac", "a small-town diner at closing time", "a self-storage facility", "a drive-through window at midnight",
          "a public library after hours", "a Little League field at dusk", "a bowling alley after close")
PEOPLE = ("the night-shift clerk", "the school-bus driver", "the mail carrier", "a night nurse", "the neighbor who waves every morning",
          "a babysitter", "a long-haul trucker", "a security guard", "a pizza delivery driver", "the town sheriff",
          "a substitute teacher", "a taxi driver")
IMPOSSIBLE = ("a customer who died last year keeps paying for coffee", "the same stranger is in every camera frame a minute before he arrives",
              "a voicemail arrives from tomorrow, in her own voice", "every clock stops at the same minute and something knocks",
              "the building has one more floor than it should", "the town's population sign changes by one every night",
              "someone has been living in the empty house across the street and knows her name", "a missing person's car idles outside with the radio on")


def familiar_triad(rng: random.Random) -> str:
    """A premise seed for the blended story: a FAMILIAR place + a FAMILIAR person + an IMPOSSIBLE event — what the viewer already
    knows in their gut, plus the one thing that cannot be true. Title, description, thumbnail and story all make this one promise."""
    return f"{rng.choice(PEOPLE).capitalize()} at {rng.choice(PLACES)}, where {rng.choice(IMPOSSIBLE)}"


EVERGREEN = {
    "horror": [
        "a night shift at a remote gas station where the regular customers are not what they seem",
        "a security guard alone in a closed building who realizes the cameras show a floor that does not exist",
        "a night nurse on a quiet hospital ward and a patient who knows things about her",
        "a forest ranger alone at a remote station and the radio calls that should be impossible",
        "driving alone at night on an empty interstate and the car that keeps appearing behind",
        "an interstate rest stop at 3 AM and the stranger who knows the driver's name",
        "a babysitter and the phone call from inside the house",
        "a storage unit nobody has opened since 1998 and what is locked inside",
        "a used car with a dashcam video the previous owner left behind",
        "a new job that comes with a list of rules and one rule that must never be broken",
    ],
    "crime": [
        "a small-town disappearance that the whole town agrees to stop talking about",
        "a police interrogation in which the suspect's story slowly stops adding up",
        "a cold case reopened because of one detail in an old photograph",
        "a witness whose statement changes every time she is asked again",
        "a neighbour who knew too much about the night the family vanished",
        "a night-shift dispatcher who recognizes a voice on an emergency call",
    ],
    "thriller": [
        "a stranded driver in a storm who realizes the passing headlights are circling back",
        "an escape from a place that was supposed to be safe, with only one night to do it",
        "a survival night in the mountains where someone else is clearly following the tracks",
        "a hostage-style standoff at a closing diner where nobody is who they said they were",
        "a chase through an empty small town while the power goes out street by street",
    ],
    "suspense": [
        "five people trapped overnight and the creeping suspicion that one of them is lying",
        "a countdown that starts after an unknown number calls a quiet household",
        "a house-sitting job in a remote area and the house's strange habits",
        "a road trip where the passenger knows the route a little too well",
        "waiting for a rescue that is taking too long, and the radio that goes silent",
    ],
    "mystery": [
        "a diary found in a rented lake house and the pages that were written after it was abandoned",
        "a locked room in a small-town library with a single unexplained clue",
        "strange signals on an old radio and the name they repeat",
        "a hiker's last photos and the figure that appears in the background of each one",
        "a letter that arrives every year on the same date from someone who died decades ago",
    ],
}
SEASONAL = {
    (12, 1, 2): ("US winter", [
        "a family snowed in at a remote cabin after the power and the phone line go dead",
        "a blizzard on a frozen highway and the stranded car that is already there",
        "a night shift on the coldest night of the year when the only customer arrives on foot",
        "a frozen lake, a fishing hut and something moving under the ice",
    ]),
    (3, 4, 5): ("US spring", [
        "a flooded small town after the thaw and what the water uncovered",
        "a tornado warning and the neighbours who are not in the shelter",
        "a hiking trail reopening after winter and the footprints that were there before the snow melted",
    ]),
    (6, 7, 8): ("US summer", [
        "a summer camp counsellor and the game the campers say they play after lights out",
        "a county fair after closing time and the ride that is still running",
        "a lake house vacation where a neighbour's boat is anchored in the same place every morning",
        "a road trip across a desert highway and the diner that is open all night",
    ]),
    (9, 10, 11): ("US autumn", [
        "a small town in hunting season and the hunter who walks out of the woods alone",
        "a corn maze at night and the path that was not there this afternoon",
        "an early-dark November evening in a town where everyone locks their doors by five",
        "the week before Thanksgiving, a relative who arrives early and will not say where he has been",
    ]),
}
_SEED_PHRASES = {
    "blend": ["asmr scary stories", "scary stories to fall asleep to", "true crime horror story"],
    "horror": ["true scary stories", "scary stories to tell", "rules for surviving"],
    "crime": ["police interrogation", "unsolved disappearance", "true crime stories"],
    "thriller": ["survival thriller", "stranded at night", "escape story"],
    "suspense": ["suspense stories", "trapped overnight", "edge of your seat story"],
    "mystery": ["unsolved mystery", "strange signals", "mysterious disappearance"],
}
# a signal of demand must not be somebody else's property
_NOT_ORIGINAL = ("netflix", "movie", "trailer", "episode", "season", "game", "roblox", "minecraft", "fnaf", "five nights",
                 "cartoon", "anime", "asmr", "full film", "reaction", "creepypasta wiki", "scp", "marvel", "disney")


def seasonal_tropes(now: datetime) -> tuple[str, list[str]]:
    for months, value in SEASONAL.items():
        if now.month in months:
            return value
    return "the season", []


# --------------------------------------------------------------------------------------- live demand (a): Autocomplete
def _clean_phrase(text: str, seed: str) -> str | None:
    text = re.sub(r"\s+", " ", str(text or "")).strip().lower()
    if not (8 <= len(text) <= 70) or text == seed.lower() or not text.isascii():
        return None
    return None if any(w in text for w in _NOT_ORIGINAL) else text


def autocomplete_demand(genre: str, *, letters: str = LETTERS, delay: float = 0.4, max_failures: int = 3) -> list[str]:
    """What US viewers are typing into YouTube search right now, most-suggested first. For each seed phrase of the genre:
    the seed itself and the seed + each letter ("alphabet soup"), country US. Free, no key. Stops quietly after
    `max_failures` failed requests in a row (blocked / offline) and returns what it has."""
    counts: Counter = Counter()
    failures = 0
    for seed in _SEED_PHRASES.get(genre, _SEED_PHRASES["horror"]):
        for query in [seed] + [f"{seed} {c}" for c in letters]:
            try:
                resp = requests.get(AUTOCOMPLETE_URL, params={"client": "firefox", "ds": "yt", "hl": "en", "gl": "us", "q": query},
                                    headers=_UA, timeout=10)
                suggestions = resp.json()[1]
                failures = 0
            except Exception as e:
                failures += 1
                if failures >= max_failures:
                    log.info("Autocomplete unavailable (%s) — continuing with what was found", e)
                    return [p for p, _ in counts.most_common(30)]
                continue
            for raw in suggestions or []:
                phrase = _clean_phrase(raw, seed)
                if phrase:
                    counts[phrase] += 1
            time.sleep(delay)
    return [p for p, _ in counts.most_common(30)]


# --------------------------------------------------------------------------------------- live demand (b): RSS outliers
_NS = {"a": "http://www.w3.org/2005/Atom", "media": "http://search.yahoo.com/mrss/"}


def parse_channel_feed(xml_text: str) -> list[dict]:
    """[{"title", "published" (datetime), "views" (int)}] from a channel's public Atom feed (its latest ~15 videos)."""
    out = []
    root = ET.fromstring(xml_text)
    for entry in root.findall("a:entry", _NS):
        title = (entry.findtext("a:title", default="", namespaces=_NS) or "").strip()
        published = entry.findtext("a:published", default="", namespaces=_NS)
        stats = entry.find("media:group/media:community/media:statistics", _NS)
        try:
            when = datetime.fromisoformat(published.replace("Z", "+00:00"))
            views = int(stats.get("views")) if stats is not None else None
        except (ValueError, TypeError, AttributeError):
            continue
        if title and views is not None:
            out.append({"title": title, "published": when, "views": views})
    return out


def competitor_outliers(channel_ids: list[str], *, now: datetime | None = None, max_channels: int = TOPIC_MAX_CHANNELS) -> list[dict]:
    """Videos beating their own channel RIGHT NOW: published in the last TOPIC_OUTLIER_DAYS days with at least
    TOPIC_OUTLIER_RATIO x the median views of the channel's other recent videos (and at least TOPIC_OUTLIER_MIN_VIEWS).
    Sorted by ratio. A channel whose feed cannot be read is skipped."""
    now = now or datetime.now(timezone.utc)
    found = []
    for cid in list(dict.fromkeys(channel_ids))[:max_channels]:
        try:
            resp = requests.get(CHANNEL_FEED_URL, params={"channel_id": cid}, headers=_UA, timeout=15)
            if resp.status_code != 200:
                continue
            entries = parse_channel_feed(resp.text)
        except Exception as e:
            log.info("Channel feed %s skipped: %s", cid, e)
            continue
        for e in entries:
            others = [o["views"] for o in entries if o is not e]
            if len(others) < 5 or now - e["published"] > timedelta(days=TOPIC_OUTLIER_DAYS):
                continue
            median = statistics.median(others)
            if median > 0 and e["views"] >= TOPIC_OUTLIER_MIN_VIEWS and e["views"] / median >= TOPIC_OUTLIER_RATIO:
                found.append({"title": e["title"], "views": e["views"], "ratio": round(e["views"] / median, 1), "channel_id": cid})
    return sorted(found, key=lambda x: x["ratio"], reverse=True)


# --------------------------------------------------------------------------------------- the choice
_ORIGINAL = ("Write an ORIGINAL story built on a FAMILIAR place, a FAMILIAR person and an IMPOSSIBLE event: "
             "copy no existing title, plot, setting or character.")


def pick_premise(genre: str, research: dict | None = None, *, now: datetime | None = None,
                 rng: random.Random | None = None, demand=autocomplete_demand, outliers=competitor_outliers) -> dict:
    """{"premise": str, "source": "evergreen"|"demand"|"outlier"|"seasonal", "signal": str} for a new story of `genre`.
    Never raises: every live read is optional, and a failure falls back to an evergreen trope."""
    rng = rng or random.Random()
    now = now or datetime.now(timezone.utc)
    evergreen = EVERGREEN.get(genre) or EVERGREEN["horror"]            # ("blend" builds a familiar-triad premise instead)

    def from_evergreen() -> dict:
        trope = familiar_triad(rng) if genre == "blend" else rng.choice(evergreen)
        return {"premise": f"{trope}. A familiar fear, told as one specific, realistic story with a twist the viewer will not "
                           f"predict. {_ORIGINAL}", "source": "evergreen", "signal": trope}

    roll = rng.random()
    live, seasonal = TOPIC_MIX[1], TOPIC_MIX[2]
    try:
        if roll < 1 - live - seasonal:
            return from_evergreen()
        if roll < 1 - seasonal:
            hits = outliers((research or {}).get("channel_ids") or [], now=now)
            if hits and rng.random() < 0.5:
                top = hits[0]
                return {"premise": f"A video titled '{top['title']}' is getting {top['ratio']}x its channel's usual views this week: "
                                   f"its ANGLE is what viewers want right now. Use a similar kind of hook with a completely "
                                   f"different plot, setting and characters. {_ORIGINAL}", "source": "outlier",
                        "signal": f"{top['title']} ({top['ratio']}x)"}
            phrases = demand(genre)
            if phrases:
                phrase = rng.choice(phrases[:10])
                return {"premise": f"US viewers are searching YouTube for \"{phrase}\" right now. Write a story that satisfies "
                                   f"that search intent. {_ORIGINAL}", "source": "demand", "signal": phrase}
            return from_evergreen()
        season, tropes = seasonal_tropes(now)
        if tropes:
            trope = rng.choice(tropes)
            return {"premise": f"It is {season}. {trope}. {_ORIGINAL}", "source": "seasonal", "signal": f"{season}: {trope}"}
    except Exception as e:
        log.warning("Topic selection fell back to an evergreen trope: %s", e)
    return from_evergreen()
