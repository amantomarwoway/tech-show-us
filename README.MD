# HEY DARKY — a weekly series show of horror / crime / thriller / suspense / mystery stories

Fully automatic. Every story is original fiction, narrated by several characters with their own voices
(female characters get female voices, male characters male voices), with scene-matched images, music and
sound effects. **A story is a series, not a movie**: it is released in parts, one part a week.

## 1. The show

**Three stories run in parallel.** Each owns one weekly slot for its whole life (US Eastern time, because
crime and horror viewers watch late at night — roughly 9 PM to midnight — and a fixed slot is the one
scheduling factor every study agrees on):

| Slot | Default time | Why |
|---|---|---|
| 0 | Wednesday 8 PM ET | mid-week night |
| 1 | Friday 8 PM ET | the weekend starts — stay-up-late night |
| 2 | Sunday 8 PM ET | relaxed Sunday evening |
| Shorts | every day 5 PM ET | on release days ~3 h *before* the episode, as its announcement |

Week 1 = Part 1 of three new stories. Week 2 = Part 2 of each. And so on. Per week: 3 long episodes
(15–20 min, YouTube + Facebook) and 7 Shorts, one a day (YouTube + Facebook + Instagram — Instagram gets
only the Shorts).

**The audience decides how long a story lives** (`src/series_planner.py`). A new story is planned for 3–7
parts, and after every part the bot reads that part's real YouTube numbers (retention + views relative to the
channel's normal video):

* **hit** → never ends early; at its planned end it is *extended* (2 more parts, up to 12);
* **average** → runs to its planned length, then ends;
* **flop** → wrapped up *now*: the next part is written as the finale — so an unloved story can end after
  2 parts;
* when a story ends, its slot starts a brand-new story.

**Every part must deliver** (written into the prompt *and* validated; a part missing any of it is rejected
and re-written with the exact reason):

| Emotion | What it means |
|---|---|
| **Fear** | a monster, an unknown presence, danger — and at least one **jumpscare** (silence, then a sudden sound) |
| **Curiosity** | what happened here? who is behind this? what is hiding? |
| **Suspense** | what happens next? approaching danger, the unexpected |
| **Excitement** | chases, escapes, survival, unexpected encounters |
| **Mystery** | hidden stories, clues, secrets, theories |

Plus: a **hook in the first 30 seconds** (the biggest moment first), a **"previously"** recap in every part
after the first, and a **cliffhanger** at the end of every part except the finale. The closing line tells
viewers when the next part arrives. Characters keep their **voices** and their **looks** (appearance text in
every image prompt) across parts.

## 2. Setting it up (fresh repo, or updating)

1. Copy **everything** in this folder into the repo root (keep the structure; `.github` is hidden).
   **Keep `data/words.db` if you already have one** — it migrates itself to the new tables.
2. Secrets (Settings → Secrets and variables → Actions): `GEMINI_API_KEY`, `YT_CLIENT_ID`,
   `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN`, `POLLINATIONS_API_KEY`, `PEXELS_API_KEY`, `PIXABAY_API_KEY`,
   `FREESOUND_API_KEY`, `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN` (free AI images — see section 5),
   `FB_PAGE_ID`, `FB_ACCESS_TOKEN`, `IG_USER_ID`, `HF_TOKEN` (optional).
   Variable `REVIEW_MODE`: the workflow's default is `0` = the fully automatic show; set the repo variable to `1`
   for review mode = everything uploaded private/unpublished immediately, nothing scheduled, Instagram skipped. **Note:** in review mode
   the series still advances (Part 1 is recorded, its slot is used), so publish those private videos yourself
   in Studio, or the story will have a private hole when you switch to `0`.
3. Actions → **HEY DARKY STORY BOT** → Run workflow → `build`, `force = true`. One run builds ONE episode
   (~30–60 min) and its Shorts. Run it three times to open the three stories.

## 3. A day in the life

```
06:00 UTC  build   -> is a weekly slot open in the next few days? if so: research -> write the episode
                      (bible + recap) -> voices -> images -> video -> music+SFX -> thumbnail (with PART N)
                      -> YouTube upload as private + publishAt = the slot (YouTube itself makes it public
                         at that exact moment) -> series/genre/all-episodes playlists
                      -> previous part's description gets a "Next part" link -> Facebook scheduled
                      -> 2-3 Shorts rendered and scheduled (YouTube + Facebook); Instagram queued
21:05/22:05 UTC queue -> posts the Instagram Reels that are due (5 PM ET in summer / winter)
02:30 UTC  analytics -> real retention / views from YouTube -> database -> the next decisions
```
`python main_story.py schedule` prints the slots, the stories on air and what is open.

## 4. What the bot does for reach — and what it cannot

Done automatically: fixed weekly slots at late-night US times (the analytics job logs how each slot performs;
the bot does **not** move slots on its own, because an episode's views depend on its story far more than on its
day, and with a few stories the two cannot be told apart — set `AUTO_SLOT_SWAP=1` if you want it to try anyway,
or edit `LONG_SLOTS_DEFAULT` yourself after a couple of months of data); titles `Hook (Part N) | Scary
Story`, a keyword-rich first description line, genre search phrases as the first tags (all accurate — never
"animated", never "true story"); thumbnails with at most 2 words and a PART badge; a hook in 30 seconds; every
video in 3 playlists (its series, its genre, all episodes); the Short→full-episode links in descriptions;
English declared as the language; Shorts at an evening slot with an end banner pointing at the full story.

Not possible through the API — **do these by hand**:
* **Related video on Shorts.** The YouTube API has no field for it. `data/related_video_checklist.md` lists
  every Short with the episode it should point to (Studio → Content → Shorts → Edit → Related video).
* **Reply to every comment in the first 48 hours** and pin a question — early engagement is the strongest
  signal for a new channel. Pinning is not available in the API.

## 4c. The bot learns: it analyses every video and upgrades the next one (and the live ones)

Goal the loop works toward: **5,000 subscribers and 8,000 long-form watch hours** (`GOAL_SUBSCRIBERS`, `GOAL_WATCH_HOURS`).
The daily analytics job (02:30 UTC) reads the channel's real numbers and everything below is driven by them.
**The refresh token needs these scopes:** `youtube.upload`, `youtube.force-ssl` and **`yt-analytics.readonly`** — without the last one
the bot still runs, the log says exactly what is missing, and it simply keeps writing with what it knows.

| What is measured (per video) | What it feeds |
|---|---|
| views, watch minutes, average view %, **subscribers gained** | the result score of every packaging option; goal progress |
| **CTR + impressions** (when the Analytics API provides them) | thumbnail + title decisions, re-packaging |
| **retention curve**: still watching at ~30 s / middle / end, and where the biggest drop is | the writer's brief ("only 55% pass the first 30 seconds: open on the most shocking image") |
| share of views from **YouTube search** | whether titles and tags are being found |

**Every new long video is an experiment** (`src/strategy.py`). Five things are chosen per video and recorded: the **title formula**
(rule / discovery / anomaly / confession — the writer supplies all four titles), the **thumbnail look** (CCTV / poster / flashlight)
and its **words**, the **description opening** (hook / question / teaser), the **tag order** (core / specific / mix) and the **closing
call-to-action** (5 variants). Untried options are tried first (niche research says which formula leads); then the best average
result wins, with 20% still exploring. The writer also receives a short factual **brief** about the last videos, so the story, the hook and
the ending change when the numbers say they should.

**Live videos are re-packaged** (`src/repackage.py`): a long video that is 3-45 days old and whose CTR is under 5% (or, with no CTR, that
gets very few views a day) gets a new thumbnail (attempt 1), then a new title formula + description opening + tag order (attempt 2), then
both (attempt 3) — each change is measured for 3 days before the next, nothing is ever repeated, a working packaging is left alone, and after
the last attempt the best variant seen is put back. Every step is stored in `packaging_history`. One discussion-starting **first comment** is
posted on each new long video (the story's own question; replying to viewers stays yours). Progress toward the goals is logged daily.

**Calls to action, in the script itself** (`src/cta_library.py`, rotated so they never sound canned): long videos get a "stay until the end" line
after the hook, a like + comment ask ~40% in, and a closing subscribe + like + share + "part N+1 arrives ..." ask; every Short ends with a
spoken follow / full-story-on-the-channel / share line plus the on-screen banner. **Writing**: the prompt makes the model plan first (opening
image, central question, midpoint reversal, last line), write like a person (specific American detail, imperfect dialogue, no stock
horror phrases) and a style guard re-asks if a draft leans on clichés or opens every beat the same way.
**VFX** (all with switches in `config.py`): jumpscare punch (zoom + white flash + colour split + shake) timed to the sound effect, a faint flicker on
frightening beats, a fade-up when the scene changes, a vignette and a handheld sway on every shot, a found-footage look (colour split,
scanlines, grain) on CCTV thumbnails.

## 4b. What the bot now does about views, retention and CTR (and what it deliberately does NOT)

**Where a new story comes from** (`src/topic_ideas.py`) — not from "trending news" (horror/crime has no trend: yesterday's
headline is a dead video tomorrow). A 70 / 20 / 10 mix: **70%** proven evergreen tropes (night shift, driving alone at night,
the unsolved small-town disappearance...), **20%** live demand — what US viewers are typing into YouTube search right now
(free Autocomplete, `gl=US`, "alphabet soup") or a video from the last 14 days that has 3x its own channel's normal views
(free channel RSS feeds, found from the niche research itself, no API quota) — and **10%** US seasonal hooks (snowed-in
cabin / blizzard in winter, summer camp in July). The writer is told to copy no title, plot, setting or character: a search
phrase or a title is only a signal of demand. **Reddit is not used**: since 2026 it answers GitHub-Actions IPs with 403 and
its data terms restrict commercial use.

**Packaging**: first-person titles of at most 55 characters (a phone cuts them there) with the hook first; risky words
(murder, kill, dead body, blood, suicide...) are swapped for neutral ones in titles, Short titles and thumbnail text — the story
itself stays dark; the thumbnail has 2-3 words that never repeat a word of the title; its look rotates between a CCTV frame
(with a red REC dot and a 01-04 AM timestamp), a lone silhouette and a flashlight face; one fixed film-photography style is
added to every image prompt (no anime/3D drift) and extreme face close-ups are avoided (generators distort them most).

**Pacing and sound**: the first 60 seconds change picture on every beat; later, scenes share a picture and every shot has its
own zoom direction and a faint handheld sway. Narration slows down and lowers on frightening lines and speeds up on action
and panic; the final voice chain cuts sub-bass, adds chest warmth and softens "s"/"t" for earbuds. A vignette darkens the
edges (`FILM_LOOK=0` switches the film look off). **Film grain is OFF** (`FILM_GRAIN=3` to enable): measured on realistic
frames it multiplied a 2 MB clip by 91 and the render time by 2.8 — a 17-minute episode would have been ~9 GB. The final encode
is also capped at 10 Mbit/s so no filter can ever balloon a file.

**Not taken from the advice I was given, on purpose**: Reddit RSS (blocked, see above); `yt-dlp` (the channel RSS already
carries view counts); Piper-specific flags (Piper is only the offline fallback — the real voices are Edge TTS, and the same
idea is done with Edge rate/pitch per beat); random "thunder every 90-140 s" ambience and dust/VHS overlays (need assets);
removing the burned-in captions (kept: they help retention on phones; say so if you want clean long videos).

**The risk no code removes**: YouTube's monetization rules target mass-produced, repetitive content. AI voices over generated
pictures are allowed when the story is original and adds real value — which is what a series with its own characters, recaps
and cliffhangers is — but publishing many near-identical, low-effort uploads is what gets channels rejected.

## 5. Things you must know

* **First real run: 26 minutes, YouTube + Instagram worked** (YouTube published public — no API-audit lock on
  this project). Facebook failed with a permission error — see below.
* **Images — free, open-source FLUX.1-schnell.** Stock photos never match the scene or the characters, so the bot
  generates every scene with AI. Order tried: **Pollinations** (needs a key AND balance: 401 = key rejected,
  **402 = no pollen** — top up at enter.pollinations.ai) -> **Cloudflare Workers AI running FLUX.1 [schnell]**
  (Apache-2.0 open model, **free: 10,000 neurons a day, no credit card**) -> **AI Horde** (free community Stable Diffusion, anonymous,
  no signup, ~50 s an image, 576x576 max; optional free key in `AI_HORDE_API_KEY` for priority) -> Pexels -> Pixabay. Hugging Face
  Inference is NOT used: since 7 Oct 2026 free accounts get no credits.
  *One-time Cloudflare setup (5 minutes):* make a free account at dash.cloudflare.com -> copy your **Account ID**
  (right side of the dashboard home) -> *My Profile -> API Tokens -> Create Token -> template "Workers AI"* -> copy
  the token. Add two repo secrets: `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN`.
  *Why the bot is careful with images:* one FLUX image costs ~173 neurons, so the free pool is ~57 images a day.
  The bot therefore makes **one image per scene** (up to 3 beats share it; the Ken Burns zoom alternates), caps an
  episode at 45 images (+1 thumbnail ≈ 8,000 neurons), and cuts its **Shorts from the long video's pictures**
  (re-framed to 9:16 from the uncropped originals) instead of generating new ones. **Do not run two builds on the
  same day** — the second would find the allowance used up (the log says so and stock photos take over). The
  allowance resets at 00:00 UTC. Character looks come from the series bible and are added to every image prompt.
* **Facebook needs a PAGE access token** (`pages_show_list`, `pages_read_engagement`, `pages_manage_posts`,
  `publish_video`; `FB_PAGE_ID` = the Page's own id). The bot derives the Page token from a user token if it
  can, and logs exactly what to fix otherwise. Facebook/Instagram failures never undo a YouTube publish.
* **YouTube is primary**: if its long upload fails the run fails (nothing is recorded; the slot stays open and
  the next daily run retries it).
* **Audit lock**: videos uploaded by an *unverified* Google Cloud project are forced private; the uploader logs
  `audit lock` if a requested-public upload comes back private. (Scheduled videos are private until their slot
  by design — that is not the lock.)
* **Targeting**: YouTube/Instagram have no organic audience-targeting API (English is declared on YouTube;
  Facebook gets English-locale targeting where Meta allows it). Research is requested in English and
  non-English results are discarded.
* **Music**: Pixabay has no music API; music and SFX come from Freesound (CC0) with query fallbacks, then your
  `assets/` files, then a synthesized drone. Check Freesound's API terms if the channel is monetized.
* **Cost**: ~15 builds a month × 30–60 min plus ~60 short daily jobs ≈ well under 2000 free private-repo
  minutes; a public repo has no limit. Not verifiable without your keys: Gemini's story quality over a whole
  series, and Meta behaviour beyond what the first run showed.

## 6. Safety nets (run before every bot run)

```
python tools/wiring_audit.py                             # imports, orphans, secrets, workflow YAML
python -m unittest discover -s tests -p "test_*.py" -v   # 200+ tests, incl. injected failures and a learning-loop simulation
python tests/e2e_story_render.py                         # slow, by hand: 2 episodes rendered for real
# (the fast suite also runs tests/test_show_simulation.py: 8 weeks of the show on a fake clock, DST included)
```

## 7. Troubleshooting

| You see | Cause | Do |
|---|---|---|
| `No weekly slot is open` | the next slots are already filled | normal; use `force` to look 2 weeks ahead |
| `audit lock` | unverified API project | apply for the YouTube API audit |
| `Pollinations unavailable: HTTP 402` | no pollen balance | top up at enter.pollinations.ai, or rely on Cloudflare FLUX (free) |
| `Cloudflare FLUX unavailable: ... allowance` | the free 10,000 neurons are used up | wait for 00:00 UTC; one build a day fits |
| `Cloudflare FLUX unavailable: HTTP 403` | token missing Workers AI permission | recreate the token from the "Workers AI" template |
| `FACEBOOK PERMISSION PROBLEM` | token cannot publish to the Page | see section 5 |
| `these required emotions are missing` | the model skipped a required element | automatic retry with that feedback |
| `quotaExceeded` (YouTube) | one episode with its Shorts costs ~6.7k of the 10k daily API units | never run two builds on the same day |
| `quota exhausted` (gemini) | free tier ~20 requests/day/model | wait; the fallback model is tried |
| `Failed to generate a valid ... story` | two attempts failed validation | rerun; the log names the missing item |

## 8. Layout

```
main_story.py                       entry point: build | publish-queue | schedule
src/config.py                       every setting (slots, series rules, emotions, keywords...)
src/schedule.py                     weekly slots (US Eastern, DST-safe), daily Short slots, slot learning
src/series_planner.py               which story gets the next part; hit / average / flop decisions
src/series_bible.py                 cast, voices, looks, rolling recap, open threads
src/story_writer.py                 writes one episode (validated: 5 emotions, jumpscare, hook)
src/story_pipeline.py / story_shorts.py / story_thumbnail.py / video_builder.py / audio_*.py
src/visual_generator.py             Pollinations -> Cloudflare FLUX -> Pexels -> Pixabay; scene images + 9:16 re-framing
src/platform_metadata.py            titles, descriptions, tags, hashtags per platform
src/youtube_uploader.py / youtube_analytics.py / facebook_publisher.py / instagram_publisher.py
src/strategy.py / packaging.py / repackage.py   the learning loop: choose, measure, re-package, goals, first comment
src/cta_library.py / style_guard.py / safety_words.py   spoken calls to action, human-voice guard, monetization-safe wording
src/topic_ideas.py                  the 70/20/10 topic mix (evergreen / live US demand / seasonal)
src/database.py                     series, episodes + real numbers, slots, playlists, publish queue
src/topic_research.py / node_bridge.py / pattern_analytics.py / story_analytics_sync.py
tools/wiring_audit.py   tests/   .github/workflows/run-story-bot.yml, story-analytics.yml
data/related_video_checklist.md     created by the bot: Shorts to link to their episode in Studio
```
