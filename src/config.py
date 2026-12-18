"""
Central configuration for the HEY DARKY story bot.

Everything tunable lives here; secrets are NEVER stored in the repo — they are
read from environment variables (GitHub Actions secrets) at call time.
"""
import os
from pathlib import Path

# ---------------------------------------------------------------------------
# Paths (all created on import so no module ever has to mkdir)
# ---------------------------------------------------------------------------
ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
OUTPUT_DIR = ROOT_DIR / "output"
TEMP_DIR = ROOT_DIR / "temp"
SCENES_DIR = TEMP_DIR / "scenes"
LOG_DIR = ROOT_DIR / "logs"
ASSETS_DIR = ROOT_DIR / "assets"
MUSIC_DIR = ASSETS_DIR / "music"   # optional: your own CC0/royalty-free tracks (fallback)
SFX_DIR = ASSETS_DIR / "sfx"       # optional: your own CC0/royalty-free effects (fallback)
LUT_DIR = ASSETS_DIR / "luts"      # optional: a .cube colour grade
AUDIO_CACHE_DIR = ROOT_DIR / "audio_cache"
for _d in (DATA_DIR, OUTPUT_DIR, TEMP_DIR, SCENES_DIR, LOG_DIR, MUSIC_DIR, SFX_DIR, LUT_DIR, AUDIO_CACHE_DIR):
    _d.mkdir(parents=True, exist_ok=True)

DB_PATH = DATA_DIR / "words.db"   # committed back to git by the workflows

# ---------------------------------------------------------------------------
# Safety switch
# ---------------------------------------------------------------------------
# "1" (default): everything is uploaded PRIVATE / unpublished and Instagram is
# skipped, so you can review the first runs. "0": fully automatic public
# publishing. Set via the repo VARIABLE REVIEW_MODE (see the workflow).
REVIEW_MODE = os.getenv("REVIEW_MODE", "1") != "0"

# ---------------------------------------------------------------------------
# Video
# ---------------------------------------------------------------------------
FPS = 24                      # cinematic standard; ~20% less zoompan/encode work than 30
CRF = 20                      # final quality (lower = better/larger)
CLIP_PRESET = "veryfast"      # per-beat Ken Burns clips (re-encoded once more at the end)
FINAL_PRESET = "medium"       # the single final caption/LUT pass
LONG_WIDTH, LONG_HEIGHT = 1920, 1080
SHORT_WIDTH, SHORT_HEIGHT = 1080, 1920
SHORT_MIN_SEC, SHORT_MAX_SEC = 20, 35
DEFAULT_LUT = LUT_DIR / "cinematic.cube"   # applied only if the file exists
REQUEST_TIMEOUT_SEC = 30

# ---------------------------------------------------------------------------
# Gemini (story writing)
# ---------------------------------------------------------------------------
GEMINI_API_KEY_ENV = "GEMINI_API_KEY"
GEMINI_PRIMARY_MODEL = os.getenv("GEMINI_PRIMARY_MODEL", "gemini-3.6-flash")
GEMINI_FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.7-flash")
# A full 15-20 minute story as JSON is ~10k tokens; the API default output cap can be far lower
# "503 high demand" on Google's side often lasts several minutes: wait this many seconds between attempts on the SAME model (5 attempts,
# ~9 minutes in all) before trying the fallback model. A first production run gave up after 35 seconds.
GEMINI_OVERLOAD_WAITS = tuple(int(x) for x in os.getenv("GEMINI_OVERLOAD_WAITS", "20,45,90,150,240").split(",") if x.strip())
GEMINI_MAX_OUTPUT_TOKENS = int(os.getenv("GEMINI_MAX_OUTPUT_TOKENS", "32768"))

# ---------------------------------------------------------------------------
# Voice-over (Edge TTS primary, Piper offline fallback) + word alignment
# ---------------------------------------------------------------------------
EDGE_TTS_VOICE = os.getenv("EDGE_TTS_VOICE", "en-US-ChristopherNeural")
TTS_CHUNK_CHAR_LIMIT = 2500
PIPER_FALLBACK_MODEL = "en_US-lessac-medium"
PIPER_MODEL_DIR = DATA_DIR / "piper"
_PIPER_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium"
PIPER_MODEL_URL = f"{_PIPER_BASE}/{PIPER_FALLBACK_MODEL}.onnx"
PIPER_CONFIG_URL = f"{_PIPER_BASE}/{PIPER_FALLBACK_MODEL}.onnx.json"
WHISPER_MODEL_SIZE = os.getenv("WHISPER_MODEL_SIZE", "tiny.en")

# ---------------------------------------------------------------------------
# Images (Cloudflare FLUX -> AI Horde -> Pexels -> Pixabay)
# ---------------------------------------------------------------------------
# Cloudflare Workers AI — FLUX.1 [schnell] (Apache-2.0 open model) on Cloudflare's free tier: 10,000 neurons/day,
# no credit card (it resets at 00:00 UTC). One default 1024x1024 image costs ~173 neurons => ~57 images a day, which
# is why the bot reuses one image for every beat of a scene (IMAGE_REUSE_MAX_BEATS) and caps an episode's pictures
# (IMAGE_BUDGET_PER_EPISODE). Needs two secrets: CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN
# (a token with Workers AI permission).
CLOUDFLARE_ACCOUNT_ID_ENV = "CLOUDFLARE_ACCOUNT_ID"
CLOUDFLARE_API_TOKEN_ENV = "CLOUDFLARE_API_TOKEN"
CLOUDFLARE_IMAGE_MODEL = os.getenv("CLOUDFLARE_IMAGE_MODEL", "@cf/black-forest-labs/flux-1-schnell")
CLOUDFLARE_API_BASE = "https://api.cloudflare.com/client/v4/accounts"
CLOUDFLARE_STEPS = 4                # flux-1-schnell: 4 steps is the default and the quality/price sweet spot (max 8)
CLOUDFLARE_NEURONS_PER_IMAGE = 173  # measured for a default 1024x1024 image; used only for the log line
CLOUDFLARE_DAILY_NEURONS = 10_000
CLOUDFLARE_SLEEP_SEC = 1.0
CLOUDFLARE_TIMEOUT_SEC = 90
# AI Horde (aihorde.net) — a free, non-profit, community-run cluster of volunteers' GPUs running OPEN Stable Diffusion models.
# NO signup and NO secret: the anonymous key "0000000000" works (lowest queue priority). Measured in Sept 2026: ~50 s per
# 512x512 image including the queue; anonymous requests are limited to 580x580, so a 576x576 square is requested and
# cropped like the Cloudflare one. A free registered key (aihorde.net/register) in AI_HORDE_API_KEY gives better priority.
AI_HORDE_API_KEY_ENV = "AI_HORDE_API_KEY"
AI_HORDE_ANON_KEY = "0000000000"
AI_HORDE_BASE = "https://aihorde.net/api/v2"
AI_HORDE_SIZE = 512
AI_HORDE_STEPS = 20
AI_HORDE_POLL_SEC = 5
AI_HORDE_MAX_ETA_SEC = 90            # refuse a job whose ESTIMATED wait is longer (anonymous queues can be 300 jobs deep)
AI_HORDE_MAX_WAIT_SEC = 120          # give up on ONE image after this long in the queue (the request is cancelled)
AI_HORDE_MAX_TOTAL_SEC = 3000        # ...and stop using the Horde for the run after ~50 minutes of waiting in total
AI_HORDE_MAX_FAILURES = 2            # ...or after this many failed images in a row
AI_HORDE_NEGATIVE = "text, watermark, signature, blurry, lowres, deformed, extra fingers, cartoon, anime, illustration"
IMAGE_REUSE_MAX_BEATS = 3           # at most this many consecutive beats of ONE scene share one image
IMAGE_BUDGET_PER_EPISODE = 40       # hard cap on generated images per episode (+1 thumbnail): 46 x ~173 = ~8,000 of the
                                    # 10,000 free Cloudflare neurons a day. Over the cap, neighbouring scenes are merged.
PEXELS_API_KEY_ENV = "PEXELS_API_KEY"
PEXELS_SEARCH_URL = "https://api.pexels.com/v1/search"
PIXABAY_API_KEY_ENV = "PIXABAY_API_KEY"
PIXABAY_SEARCH_URL = "https://pixabay.com/api/"
PIXABAY_SLEEP_SEC = 0.6       # polite spacing between Pixabay calls

# ---------------------------------------------------------------------------
# YouTube
# ---------------------------------------------------------------------------
YT_CLIENT_ID_ENV = "YT_CLIENT_ID"
YT_CLIENT_SECRET_ENV = "YT_CLIENT_SECRET"
YT_REFRESH_TOKEN_ENV = "YT_REFRESH_TOKEN"
YT_TOKEN_URI = "https://oauth2.googleapis.com/token"
YT_UPLOAD_CHUNK_BYTES = 8 * 1024 * 1024
YT_MAX_DESC_HASHTAGS = 5
YT_TITLE_LIMIT = 100

# ---------------------------------------------------------------------------
# Channel identity
# ---------------------------------------------------------------------------
CHANNEL_NAME = os.getenv("CHANNEL_NAME", "Hey Darky")
STORY_LANGUAGE = "en"  # every title/description/tag/caption and the narration are English-only
STORY_CHANNEL_HASHTAGS = ("#HeyDarky", "#Horror", "#Mystery", "#Thriller", "#Suspense", "#CrimeStory")
# ONE story, five genres. Since this version every story is a single blended story — crime, horror, mystery-solving, suspense
# and thriller in turn — built around ONE promise a viewer already finds familiar: a familiar PLACE, a familiar PERSON and an
# IMPOSSIBLE event. The title, description and thumbnail all make that one promise; the genres live inside the story and the
# story switches genre every 45-60 seconds (a fresh jolt for the viewer's attention, announced by a sound and a visual cut).
# The five old single genres stay valid so that stories already on air keep going.
STORY_GENRES = ("blend", "crime", "thriller", "suspense", "mystery", "horror")
DEFAULT_GENRE = "blend"
GENRE_MODES = ("horror", "crime", "mystery", "suspense", "thriller")
MODE_MAX_WORDS = 170                # at ~130 words a minute that is ~75 s: a genre must change before this many words
MODE_TARGET_WORDS = (95, 145)       # the brief to the writer: 45-67 seconds per genre
MIN_DISTINCT_MODES = 4              # an episode visits at least this many of the five genres
STORY_GENRE_HASHTAGS = {
    "blend": ("#ScaryStories", "#ASMRStories"),
    "horror": ("#HorrorStories", "#ScaryStories"),
    "crime": ("#CrimeStory", "#CrimeFiction"),
    "thriller": ("#ThrillerStory", "#Thriller"),
    "suspense": ("#Suspense", "#SuspenseStory"),
    "mystery": ("#MysteryStory", "#Mystery"),
}
# Search anchors. The audience this channel serves — people who put on an ASMR / sleep-story video with headphones — types
# these phrases into YouTube. A new channel has no watch history, so YouTube matches it to searches through its TEXT: the
# anchors go in the title, in the first TWO lines of the description, in the first tags, and are SPOKEN in the first 30
# seconds (YouTube indexes the transcript). They are only accurate if the video really is soft-spoken, ambient storytelling —
# so the narrator is soft and every episode keeps an ambient sound bed (see ASMR_VOICE and the story prompt). Never claim
# "animated" or "true story".
ASMR_ANCHORS = ("asmr scary stories", "scary stories to fall asleep to", "soft spoken scary story", "asmr horror story",
                "creepy asmr storytime", "asmr true crime story", "bedtime scary stories", "sleep story horror")
STORY_TITLE_KEYWORD = {
    "blend": "ASMR Scary Story", "horror": "ASMR Scary Story", "crime": "ASMR Crime Story", "thriller": "ASMR Thriller Story",
    "suspense": "ASMR Suspense Story", "mystery": "ASMR Mystery Story",
}
STORY_SEARCH_KEYWORDS = {
    "blend": ("asmr scary stories", "scary stories to fall asleep to", "soft spoken scary stories", "asmr horror story",
              "creepy asmr storytime", "asmr true crime story", "scary story narration"),
    "horror": ("asmr scary stories", "scary stories to fall asleep to", "horror stories", "creepypasta", "scary story narration",
               "scary stories to tell in the dark"),
    "crime": ("asmr true crime story", "true crime fiction", "crime stories", "fictional crime story", "crime story narration",
              "detective story"),
    "thriller": ("asmr thriller story", "thriller stories", "psychological thriller", "thriller story narration", "survival thriller"),
    "suspense": ("asmr suspense story", "suspense stories", "suspense story narration", "edge of your seat story"),
    "mystery": ("asmr mystery story", "mystery stories", "murder mystery", "unsolved mystery fiction", "detective mystery story"),
}
STORY_RESEARCH_QUERIES = {
    "blend": "asmr scary story narration",
    "crime": "fictional crime story narration",
    "thriller": "thriller story narration",
    "suspense": "suspense story narration",
    "mystery": "mystery story narration",
    "horror": "scary horror story narration",
}
# Each platform gets its OWN hashtags (they are read differently): YouTube shows the first three above the title and wants
# few; Facebook wants 3-5; Instagram rewards 10-15 niche tags.
PLATFORM_HASHTAGS = {
    "youtube": ("#ASMR", "#ScaryStories", "#ScaryStoriesToFallAsleepTo", "#SoftSpoken", "#Storytime"),
    "facebook": ("#ScaryStories", "#ASMRStories", "#HorrorStory", "#CreepyStories", "#Storytime"),
    "instagram": ("#asmr", "#asmrstories", "#scarystories", "#horrorstories", "#creepystories", "#storytime", "#asmrsleep",
                  "#scarystorytime", "#horrorcommunity", "#crimestories", "#mysterystories", "#fyp"),
}

# ---------------------------------------------------------------------------
# Publishing
# ---------------------------------------------------------------------------
# YouTube videos are uploaded UNLISTED and are NOT scheduled. Unlisted means: anyone with the link can watch, but the video is
# not searchable and is never recommended — so nothing is discovered until it is made public. `python main_story.py make-public`
# (Actions -> Run workflow -> command make-public) flips every unlisted video the bot uploaded to public in one go; with
# AUTO_PUBLIC=1 the queue job does it by itself at each video's slot time. YT_VISIBILITY=public uploads public at once.
YT_VISIBILITY = os.getenv("YT_VISIBILITY", "unlisted")
AUTO_PUBLIC = os.getenv("AUTO_PUBLIC", "0") == "1"
# ONE playlist for all long videos, in the order they were published: with autoplay a viewer rolls into the next video without
# going back. (End screens and the Community tab have no public API — see README: the bot writes checklists for them.)
PLAYLIST_KEY = "main"
PLAYLIST_TITLE = "Hey Darky — ASMR Scary Stories (Watch In Order)"
PLAYLIST_DESCRIPTION = "Soft-spoken scary stories to fall asleep to: crime, horror, mystery and suspense in one story. Headphones recommended."

# ---------------------------------------------------------------------------
# Story writing
# ---------------------------------------------------------------------------
STORY_MIN_MINUTES, STORY_MAX_MINUTES = 15, 20
STORY_MIN_WORDS = STORY_MIN_MINUTES * 130     # ~130 words per minute of narration
STORY_MAX_WORDS = STORY_MAX_MINUTES * 130
STORY_MIN_SCENES, STORY_MAX_SCENES = 40, 70   # many SHORT beats = a new image every ~12 s
STORY_MAX_BEAT_WORDS = 34        # the prompt asks for narration beats of at most this many words
STORY_SPLIT_ABOVE_WORDS = 44     # safety net: a longer narration beat is split at sentence boundaries
STORY_MIN_CHARACTERS, STORY_MAX_CHARACTERS = 2, 5
STORY_MAX_BGM_KEYWORDS = 6    # distinct music moods per story (keeps API hits low)
STORY_MAX_PAUSE_SEC = 4.0     # longest dramatic pause the writer may request

# The recurring fictional town + cast ("Anthology Brand": one continuous world).
STORY_UNIVERSE_TOWN = os.getenv("STORY_UNIVERSE_TOWN", "Blackwood Pines, Oregon")
STORY_RECURRING_CHARACTERS = (
    {"name": "Detective Sarah Miller", "gender": "female",
     "note": "recurring investigator — sharp, guarded, carries old unsolved cases personally"},
    {"name": "Sheriff Tom Garrett", "gender": "male",
     "note": "recurring local law enforcement — weary, knows the town's secrets, slow to trust outsiders"},
)
STORY_RECURRING_CHARACTER_RATE = 0.4   # ~40% of stories feature one of them

# Content pillars (the recurring categories a story falls into; the bot learns
# from real analytics which ones this audience prefers).
STORY_PILLARS = (
    "unsolved_mystery",
    "locked_room",
    "psychological_thriller",
    "detective_mystery",
    "twist_crime",
)
STORY_PILLAR_LABELS = {
    "unsolved_mystery": "Unsolved-style fictional mystery",
    "locked_room": "Locked-room crime",
    "psychological_thriller": "Psychological thriller",
    "detective_mystery": "Detective mystery",
    "twist_crime": "Unexpected-twist crime story",
}
STORY_LOCALE_NOTE = (
    "Setting: small-town or rural America (Pacific Northwest / New England "
    "/ Midwest flavor). Use Western character names (e.g. John, Sarah, "
    "Detective Miller, Sheriff Tom). Use American terminology: a police "
    "station is a 'precinct', the local police chief is 'Sheriff', a small "
    "porch/balcony is a 'porch' or 'deck'. Use American English idioms "
    "throughout, not British/Indian/international English phrasing."
)
# Western-culture visuals: appended to EVERY image prompt (kept at the END so the
# Pexels/Pixabay fallbacks, which search on the first few words, are unaffected).
STORY_VISUAL_STYLE_SUFFIX = (
    ", set in the United States: authentic Western (American) people, clothing, "
    "homes, cars, objects and everyday life, American small-town and suburban "
    "architecture and landscapes, cinematic low-key lighting, deep shadows, grainy 35mm film photography, "
    "desaturated cold blue and amber tones, photorealistic (not anime, not a 3D render, not an illustration), "
    "medium or wide shot, no extreme close-up of faces, no text, no watermark"
)
# One locked look for every image (the model otherwise drifts between anime / 3D / painting) and no face close-ups:
# generators distort faces and hands most in close-up, and grain + shadow hide the small flaws that remain.
IMAGE_HOOK_SECONDS = 60             # the first minute changes picture EVERY beat; scenes may share a picture after it

# Thumbnails: three elements only (dark background + one subject + 2-3 words). The visual alternates between the three
# looks that currently earn clicks; the "CCTV" look gets a REC / timestamp overlay.
THUMB_STYLES = (
    ("cctv", "grainy security camera footage at 3 AM, high contrast, night-vision green-black tint, a faint shadowy figure "
             "that should not be there, dark empty space, eerie, no text"),
    ("poster", "movie poster composition, lone silhouette against a single light source, dark blue and grey tones with one "
               "small red-amber accent, eerie, no text"),
    ("flashlight", "a frightened person's half-lit face in the beam of a flashlight in total darkness, wide eyes, "
                   "high contrast, eerie, no text"),
    ("glitch", "a corrupted found-footage still with a digital glitch tear across it, a lone figure standing where nobody should be, "
               "high contrast, eerie, no text"),
    ("spotlight", "a single harsh spotlight on one ordinary object or person in total darkness, everything else pitch black, eerie, no text"),
)
# Every look carries a VISUAL DISRUPTION (src/story_thumbnail.py): a feed of dark thumbnails is scrolled past on autopilot, so each one
# breaks the pattern with one unexpected element — a colour split, a glitch tear, a single lit spot ringed in red.
THUMB_REC_OVERLAY = True

# ---------------------------------------------------------------------------
# The learning loop (src/strategy.py, src/repackage.py): the channel's goals and how aggressively it experiments
# ---------------------------------------------------------------------------
GOAL_SUBSCRIBERS = int(os.getenv("GOAL_SUBSCRIBERS", "5000"))
GOAL_WATCH_HOURS = int(os.getenv("GOAL_WATCH_HOURS", "8000"))      # long-form watch hours (the Partner Programme counts these)
EXPLORE_RATE = 0.2                  # once every option has data, this share of videos still tries a non-leading option
CTR_TARGET = 0.05                   # a thumbnail+title pair under this click-through rate gets re-packaged (5% is a healthy floor)
REPACK_MIN_AGE_DAYS = 3             # judge a video's packaging only after this long...
REPACK_MAX_AGE_DAYS = 45            # ...and stop touching it after this long
REPACK_MAX_ATTEMPTS = 3             # new packaging tried at most this many times per video, then the best variant is kept
REPACK_GAP_DAYS = 3                 # days between two changes (each needs a clean measurement window)
REPACK_MIN_IMPRESSIONS = 300        # a CTR from fewer impressions than this is noise
REPACK_MIN_VIEWS_PER_DAY = 20       # with no CTR and no other videos to compare with: under this many views a day after the wait = weak
REPACK_PER_RUN = 2                  # videos re-packaged per analytics run (each costs ~100 API units + one image)
AUTO_FIRST_COMMENT = os.getenv("AUTO_FIRST_COMMENT", "1") == "1"   # post one discussion-starting comment on each new long video

# ---------------------------------------------------------------------------
# Where a NEW story comes from (src/topic_ideas.py): the 70 / 20 / 10 demand mix
#   70% proven evergreen tropes (safe views and watch time)
#   20% live demand: what US viewers type into YouTube right now (free Autocomplete) or a video that is beating its own
#       channel's normal views this week (free channel RSS feeds)
#   10% US seasonal hooks (winter blizzard / snowed-in cabin in Nov-Feb, summer camp in Jun-Aug ...)
# The fiction is always ORIGINAL: a search phrase or a competitor's title is only a signal of what people want.
# ---------------------------------------------------------------------------
TOPIC_MIX = (0.70, 0.20, 0.10)
HOOK_DOCTOR = os.getenv("HOOK_DOCTOR", "1") == "1"   # a second, focused LLM pass that tries to beat the story's opening
TOPIC_OUTLIER_RATIO = 3.0           # a video this many times its channel's median views counts as an outlier
TOPIC_OUTLIER_DAYS = 14             # ...if it is this recent
TOPIC_OUTLIER_MIN_VIEWS = 1000
TOPIC_MAX_CHANNELS = 12             # channel RSS feeds read per run (each is one small request)

# ---------------------------------------------------------------------------
# Film look (applied once, in the final video pass): a vignette and a faint handheld breathing on every shot make clean
# digital AI frames feel like footage and avoid a "slideshow" feel. The sway is free; the vignette is a pre-rendered gradient
# multiplied onto the frame's luma (ffmpeg's own `vignette` filter cost 2.2x the render time in a measurement; this costs ~+15%).
# FILM GRAIN IS OFF BY DEFAULT, and the reason is a measurement: on smooth, photo-like frames, ffmpeg's temporal grain
# (noise=...:allf=t) turned a 2 MB clip into 185 MB (74 Mbit/s) and rendering 2.8x slower — a 17-minute episode would
# have been ~9 GB. Set FILM_GRAIN=3 (subtle) only if you want it; FINAL_MAXRATE below still caps the file either way.
# FILM_LOOK=0 switches the whole look off.
# ---------------------------------------------------------------------------
FILM_LOOK = os.getenv("FILM_LOOK", "1") == "1"
FILM_GRAIN = int(os.getenv("FILM_GRAIN", "0"))        # ffmpeg noise strength (alls); 0 = no grain, 2-4 subtle
VFX_JUMPSCARE = os.getenv("VFX_JUMPSCARE", "1") == "1"   # zoom punch + white flash + colour split + shake on the jumpscare beat
VFX_FLICKER = os.getenv("VFX_FLICKER", "1") == "1"       # a faint light flicker on frightening / suspenseful beats
VFX_SCENE_FADE = os.getenv("VFX_SCENE_FADE", "1") == "1" # a short fade-in from black when the picture changes to a new scene
FILM_VIGNETTE_CORNER = 0.47                           # brightness at the frame corners (1.0 = no vignette), 0.47 = noticeably dark edges
FINAL_MAXRATE, FINAL_BUFSIZE = "10M", "20M"           # CRF quality, but never more than 10 Mbit/s (~1.3 GB per 17 minutes)
HANDHELD_SHAKE_PX = 5               # peak sway in pixels of the 2x working canvas; 0 = a perfectly steady camera

# ---------------------------------------------------------------------------
# Character voices (verified Edge TTS neural voices)
# ---------------------------------------------------------------------------
STORY_NARRATOR_VOICE = "en-US-ChristopherNeural"   # "Reliable, Authority"
# Slightly slower + lower for an ominous narrator read. `rate` does most of the
# work; some edge-tts versions give `pitch` little effect.
# Delivery changes with the beat (like a real narrator): tense/frightening lines are slower and lower, action/panic
# lines faster, everything else the base read. Rate/pitch are Edge TTS strings.
NARRATOR_TENSE_RATE, NARRATOR_TENSE_PITCH = "-15%", "-7Hz"
NARRATOR_ACTION_RATE, NARRATOR_ACTION_PITCH = "+4%", "-3Hz"
DIALOGUE_TENSE_RATE, DIALOGUE_TENSE_PITCH = "-7%", "-2Hz"
DIALOGUE_ACTION_RATE, DIALOGUE_ACTION_PITCH = "+8%", "+1Hz"
# Voice chain in the final mix (src/audio_mixer.py), tuned for close-mic ASMR listening on earbuds and small TV speakers: sub-bass cut
# (a steep 4-pole cut at 85 Hz, so a TV speaker does not boom), +3.5 dB of warm chest around 150 Hz, a DE-ESSER that takes the sting out of "s" and
# "t", a SOFT compressor (2.4:1, slow-ish attack) so whispers and normal lines sit at one comfortable level, a gentle shelf above 4.5 kHz,
# and a very small, very short room echo that gives the voice an intimate "depth" without washing it out.
STORY_VOICE_CHAIN = ("highpass=f=85,highpass=f=85,equalizer=f=150:t=q:w=0.9:g=3.5,deesser=i=0.35:m=0.5:f=0.5:s=o,"
                     "acompressor=threshold=-21dB:ratio=2.4:attack=12:release=180:makeup=2:knee=6,highshelf=f=4500:g=-2,"
                     "aecho=0.85:0.9:38|71:0.10|0.06")
ROOM_TONE_DB = -46                  # a constant, barely audible room tone under the whole mix: a pause is never dead silence
VOICE_ACTOR = os.getenv("VOICE_ACTOR", "1") == "1"        # phrase-by-phrase delivery, breaths, whispers (src/voice_actor.py)
STORY_NARRATOR_RATE = os.getenv("STORY_NARRATOR_RATE", "-8%")
STORY_NARRATOR_PITCH = os.getenv("STORY_NARRATOR_PITCH", "-5Hz")
STORY_MALE_VOICES = (
    "en-US-GuyNeural", "en-US-EricNeural", "en-US-RogerNeural",
    "en-US-AndrewNeural", "en-US-BrianNeural",
)
STORY_FEMALE_VOICES = (
    "en-US-JennyNeural", "en-US-AriaNeural", "en-US-MichelleNeural",
    "en-US-AnaNeural", "en-US-EmmaNeural",
)

# ---------------------------------------------------------------------------
# Audio layering (src/audio_fetcher.py + src/audio_mixer.py)
# ---------------------------------------------------------------------------
# VERIFIED: Pixabay's official API only searches IMAGES and VIDEOS (no music
# endpoint), so music AND sound effects both come from Freesound (CC0 only),
# with local assets/ and a synthesized ambient drone as fallbacks.
FREESOUND_SEARCH_URL = "https://freesound.org/apiv2/search/"
FREESOUND_API_KEY_ENV = "FREESOUND_API_KEY"
AUDIO_REQUEST_MIN_GAP_SEC = 2.0   # strict spacing between ANY two Freesound requests
AUDIO_429_COOLDOWN_SEC = 60       # linear backoff: 60s, 120s, ... on HTTP 429
AUDIO_MAX_RETRIES = 3
FREESOUND_LICENSE_FILTER = 'license:"Creative Commons 0"'
FREESOUND_BGM_DURATION_FILTER = "duration:[60 TO 600]"
FREESOUND_SFX_DURATION_FILTER = "duration:[0.5 TO 10.0]"
# dB relative to the voice-over (the 0 dB reference); assets are peak-normalized first.
STORY_BGM_DB = -22.0
STORY_BGM_PAUSE_DB = -12.0
STORY_PAUSE_MIN_SEC = 2.0
STORY_AMBIENT_DB = -26.0
STORY_ACTION_DB = -8.0
STORY_BGM_CROSSFADE_SEC = 1.0

# ---------------------------------------------------------------------------
# Cadence + publishing (YouTube / Facebook / Instagram)
# ---------------------------------------------------------------------------
STORY_YT_CATEGORY = "24"            # Entertainment (fiction)
SERIES_ACTIVE = 3                   # stories running in parallel: one new PART of each per week
SERIES_PARTS_RANGE = (3, 7)         # planned length of a brand-new series
SERIES_MIN_PARTS = 2                # a series always gets at least this many parts...
SERIES_MAX_PARTS = 12               # ...and a runaway hit may be extended up to this many
BUILD_LEAD_DAYS = 4                 # an episode is produced when its weekly slot is within this many days
SLOT_MIN_LEAD_MINUTES = 180         # never schedule a slot closer than this: a build (~1-1.5 h) + uploads must fit before it
# One Short per day: the three weekly episodes feed 3 + 2 + 2 = 7 Shorts.
SHORTS_PER_EPISODE_BY_SLOT = (3, 2, 2)
# Shorts have their OWN script (src/shorts_writer.py): short, standalone, written for a loop and for follows.
SHORT_SCRIPT_WORDS = (50, 90)       # spoken words per Short (~22-35 s at a hushed pace)
SHORT_SCRIPT_BEATS = (4, 8)
SHORT_IMAGES_PER_SHORT = 3

# ---------------------------------------------------------------------------
# WHEN to publish. Slots are defined in US EASTERN local time (SLOT_TIMEZONE) so "Friday 8 PM"
# stays Friday 8 PM across daylight-saving changes; they are converted to UTC when scheduled.
#
# Evidence and reasoning:
#  * Crime/horror/fiction audiences watch LATE at night — roughly 9 PM to midnight US time — and
#    weekend nights (no work next day) are the loosest viewing time. A video must be INDEXED before
#    the audience arrives, so episodes go live about an hour before that window opens: 8 PM ET
#    (= 5 PM Pacific, still inside the West-coast evening).
#  * General 2026 studies (Buffer 1.8M videos, SocialPilot 301K) disagree on the best weekday for
#    long-form (Sunday morning / weekday 2-4 PM); they agree that a FIXED weekly slot ("TV schedule")
#    and a US-wide window matter most. Late-night horror is the stronger niche-specific signal, so
#    that is the default — and the bot then LEARNS from the channel's own numbers (src/schedule.py).
#   index 0  Wednesday 8 PM ET  (mid-week night)
#   index 1  Friday    8 PM ET  (the weekend starts: stay-up-late night)
#   index 2  Sunday    8 PM ET  (relaxed Sunday evening before the week)
# weekday: Monday=0 ... Sunday=6.
# Shorts: one every day at 5 PM ET. On a release day that is ~3 hours BEFORE the episode (2026 growth guides: a
# Short is the best way to announce a long-form release a few hours before it goes live), and it keeps the long
# episode's own first hour free of other uploads. SHORT_LEAD_HOURS is how far before the episode a release-day
# Short may be placed.
# ---------------------------------------------------------------------------
SLOT_TIMEZONE = "America/New_York"
LONG_SLOTS_DEFAULT = ((2, 20, 0), (4, 20, 0), (6, 20, 0))      # (weekday, hour ET, minute)
LONG_SLOT_CANDIDATES = (                                       # explored when a slot underperforms
    (5, 20, 0), (1, 20, 0), (3, 20, 0), (4, 21, 0), (5, 21, 0), (0, 20, 0),
)
SHORT_SLOT_HOUR, SHORT_SLOT_MINUTE = 17, 0                     # every day, Eastern time
SHORT_LEAD_HOURS = 4
# Slot learning is REPORT-ONLY by default. An episode's views depend on its STORY far more than on its time, and a
# story keeps one slot for its whole life, so with a handful of stories the two cannot be separated: an 8-week
# simulation showed a slot being condemned only because a flop story happened to sit in it. Set AUTO_SLOT_SWAP=1
# to let the bot swap the worst slot anyway (after SLOT_MIN_SAMPLES episodes in EVERY slot).
AUTO_SLOT_SWAP = os.getenv("AUTO_SLOT_SWAP", "0") == "1"
SLOT_MIN_SAMPLES = 4                # episodes with data needed before a slot may be judged
SLOT_SWAP_BELOW = 0.6               # a slot whose average is under 60% of the best slot is swapped

# ---------------------------------------------------------------------------
# What every episode must deliver (the five emotions the audience comes for)
# ---------------------------------------------------------------------------
STORY_ELEMENTS = {
    "fear": "FEAR (dar): a monster, an unknown presence, danger, jumpscares",
    "curiosity": "CURIOSITY: what happened here? who is behind this? what is hiding?",
    "suspense": "SUSPENSE: what happens next? uncertainty, approaching danger, unexpected events",
    "excitement": "EXCITEMENT (adrenaline): chases, escapes, survival, unexpected encounters",
    "mystery": "MYSTERY (raaz): hidden stories, clues, secrets and theories",
}
ELEMENT_MIN_BEATS = 2               # every element must be delivered in at least this many beats
MIN_JUMPSCARES = 1                  # at least this many beats flagged jumpscare per episode

# ---------------------------------------------------------------------------
# "Is this story a hit?" — decides continue / extend / wrap up (src/series_planner.py)
# ---------------------------------------------------------------------------
CRAZE_RETENTION_TARGET = 0.55       # average view percentage that counts as excellent for a 15-20 min video
CRAZE_HOT, CRAZE_COLD = 0.70, 0.40  # score >= HOT: extend the series; score < COLD: wrap it up now
CRAZE_MIN_AGE_HOURS = 48            # an episode needs this much age before its numbers are trusted

FB_PAGE_ID_ENV = "FB_PAGE_ID"
FB_ACCESS_TOKEN_ENV = "FB_ACCESS_TOKEN"
IG_USER_ID_ENV = "IG_USER_ID"
GRAPH_API_VERSION = os.getenv("GRAPH_API_VERSION", "v23.0")
# Facebook is the ONLY platform here with an official organic-audience control
# (Page-post `targeting` / `feed_targeting`). English-locale keys are resolved
# live from Meta's adlocale search. YouTube / Instagram have no such API.
FB_TARGET_LOCALE_QUERY = "English"
FB_HARD_TARGETING = os.getenv("FB_HARD_TARGETING", "1") != "0"
FB_TARGET_COUNTRIES = tuple(
    c.strip().upper() for c in os.getenv("FB_TARGET_COUNTRIES", "").split(",") if c.strip()
)  # empty = worldwide English-locale audience
FB_MAX_HASHTAGS = 5
IG_MAX_HASHTAGS = 8
IG_CAPTION_LIMIT = 2200
