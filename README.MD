# HEY DARKY — a weekly series show of ASMR-style scary stories (crime + horror + mystery + suspense in ONE story)

Fully automatic. Every story is original fiction, narrated by several characters with their own voices (female characters get
female voices, male characters male voices), with scene-matched images, music, sound effects and a soft, ASMR-style narration for people who
listen with headphones at night. **A story is a series, not a movie**: it is released in parts, one part a week.

## 1. The show

**Three stories run in parallel**, each with its own weekly slot (US Eastern time, because this audience listens late at night):

| Slot | Default time | Why |
|---|---|---|
| 0 | Wednesday 8 PM ET | mid-week night |
| 1 | Friday 8 PM ET | the weekend starts |
| 2 | Sunday 8 PM ET | relaxed Sunday evening |
| Shorts | every day 5 PM ET (Facebook + Instagram reels) | one a day, never dumped together |

**ONE story, five genres.** There are no longer separate crime, horror and mystery stories. Every story is a single story that is, in turn,
*horror* (the impossible intrudes), *crime* (police, evidence, a motive), *mystery* (clues the viewer can solve), *suspense* (a ticking
clock) and *thriller* (a chase) — and it **changes genre every 45–60 seconds** so the viewer's attention resets. A change is *felt*: a low
cinematic hit lands on the first word and the picture flash-cuts. The model must visit at least four genres per part and may never stay in one for
more than ~75 seconds (checked; a draft that breaks this is re-written with the exact reason).

**One promise.** Each story is built on a **familiar place + a familiar person + an impossible event** (the night clerk at a gas station off
Route 9, where the customer who died last year keeps paying for coffee). The title, the description, the thumbnail and the first 30 seconds make
that one promise; the genres live inside the story.

**The hook.** The first sentence is a statement of at most 10 words that names the familiar place or person and an impossible fact. After the story
is written a second, focused pass (`src/hooks.py`) writes five alternative openings with different proven patterns, scores them and the current one,
and keeps the best. Right after the two hook beats the narrator says one short line with the words this audience searches for ("a soft-spoken scary
story, best with headphones, to fall asleep to") — inside the first 30 seconds, because YouTube indexes the spoken transcript.

**Every part must deliver** fear (with at least one jumpscare), curiosity, suspense, excitement and mystery, a "previously" recap, a cliffhanger
(except the finale), and **spoken calls to action** (stay to the end; like + comment mid-way; subscribe + like + share + when the next part arrives).
The audience decides how long a story lives (`src/series_planner.py`): a hit is extended (up to 12 parts), a flop is wrapped up, and a finished
story's slot starts a new one.

## 2. Setting it up (fresh repo, or updating)

1. Copy **everything** in this folder into the repo root (keep the structure; `.github` is hidden). **Keep `data/words.db`** — it migrates itself.
2. Secrets (Settings → Secrets and variables → Actions): `GEMINI_API_KEY`, `YT_CLIENT_ID`, `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN`
   (**scopes: `youtube.upload`, `youtube.force-ssl`, `yt-analytics.readonly`**), `PEXELS_API_KEY`, `PIXABAY_API_KEY`, `FREESOUND_API_KEY`,
   `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN` (free AI images — section 5), `FB_PAGE_ID`, `FB_ACCESS_TOKEN`, `IG_USER_ID`; optional:
   `AI_HORDE_API_KEY`, `HF_TOKEN`. (`POLLINATIONS_API_KEY` is no longer used — Pollinations was removed everywhere.)
   Repo **variables** (all optional): `REVIEW_MODE` (default `0`; `1` = everything private, Instagram skipped), `YT_VISIBILITY` (default `unlisted`; `public`
   uploads public at once), `AUTO_PUBLIC` (`1` = the queue job makes each unlisted video public at its slot time).
3. Actions → **HEY DARKY STORY BOT** → Run workflow → `build`, `force = true`. One run builds ONE episode (~40–70 min) and its Shorts.

## 3. A day in the life

```
06:00 UTC  build   -> is a slot open in the next few days? research -> write the blended story (promise, genre modes, hook) -> hook doctor -> voices
                      (phrase by phrase: pauses, breaths, whispers) -> images -> video (VFX) -> music + SFX + room tone -> thumbnail
                      -> YouTube long video UNLISTED (nothing is scheduled) + Facebook long video now -> the channel's ONE playlist
                      -> the PREVIOUS video's description gets "Next video: <this one>" -> Community-tab posts + end-screen to-do written to data/
                      -> 2-3 Shorts, EACH WITH ITS OWN SCRIPT -> YouTube Shorts unlisted; their Facebook + Instagram reels queued
21:05/22:05 UTC queue -> the reels that are due (one a day): Facebook Reel + Instagram Reel (+ makes due videos public if AUTO_PUBLIC=1)
02:30 UTC  analytics -> real numbers -> learning -> re-packaging of weak videos -> first comments -> goal progress
by hand    make-public -> Actions -> Run workflow -> make-public: every unlisted video becomes public
```
`python main_story.py schedule` prints the slots, the stories on air and what is open.

**Unlisted means hidden from discovery.** An unlisted video can be opened by anyone with the link, but it is **not searchable and never recommended**, so
no new viewer finds it until it is public. That is why `make-public` exists (and `AUTO_PUBLIC`). Subscribers, watch hours and every number the learning loop
uses only start to move once videos are public.

## 4. Per-platform text, Shorts, voice and the things the API cannot do

**Each platform gets its own title / description / tags / hashtags** (`src/platform_metadata.py`), with **search anchors** for an ASMR / sleep-story audience:
* **YouTube long:** title `<hook> (Part N) | ASMR Scary Story`; **description lines 1 and 2 both carry anchors** ("ASMR Scary Stories | Scary Stories To Fall
  Asleep To", "Soft Spoken Horror Story | Creepy ASMR Storytime | Headphones Recommended"); tags start with the anchors; 5 YouTube hashtags.
* **Facebook long** (the same video file): a conversational title, a short question-led description, no links, 5 Facebook hashtags, a "follow the Page" ask.
* **Shorts:** YouTube (anchored title + `#Shorts`, description linking the full episode), Facebook Reel (follow the Page) and Instagram Reel (caption + 12 hashtags,
  "follow for part N+1") each have separate text.
* Honesty: the anchors are only accurate because the narration really is soft-spoken and every episode has an ambient sound bed. "ASMR" in a title for a
  loud video would be misleading metadata. Do not change the narrator to a loud one without removing the anchors.

**Shorts have their own script** (`src/shorts_writer.py`): a standalone mini-story in the same world and on the same promise, written for the **hook** (one sentence,
at most 9 words), the **loop** (the last line is left unfinished so the Short repeats into its first line), and the **follow** (one spoken call to action placed where
it works best — after the first tension spike, never as the last line). Each Short has its own voice and pictures (at most 3). If the model fails, the Shorts are cut from
the episode instead. Every Short's description links the full episode.

**Voice** (`src/voice_actor.py`, `src/spoken_numbers.py`): numbers and symbols are spoken as words ("3:14 AM" → "three fourteen A M"); each beat is spoken phrase by phrase
with its own pitch and pace (a sentence end drops and slows, a question lifts, an ellipsis sinks), hesitations ("I... I don't"), one slowed-down emphasis word in tense
beats, soft synthesized breaths, jittered pauses filled with room tone (never dead silence), and **whispers** (about 12% of beats) that crossfade in and out and stay
clear. The final mix adds a de-esser, warm chest EQ, soft compression, a tiny room echo and a constant room-tone bed. `VOICE_ACTOR=0` switches the phrase-level voice off.

**Thumbnails** rotate over five looks (CCTV with a REC timestamp, poster silhouette, flashlight, **glitch tear**, **single red-ringed spotlight**) — each breaks the
pattern of a feed of dark thumbnails — and the learning loop picks the look that earns clicks.

**VFX:** jumpscare punch (zoom, flash, colour split, shake), a flash-cut on every genre change, a faint flicker on frightening beats, a fade-up on new scenes, a vignette and
handheld sway. Film grain is off by default (it multiplied file size ~90× in a measurement); `FILM_GRAIN=3` turns it on, the final encode is capped at 10 Mbit/s.

**One playlist** for all long videos, in order (autoplay rolls into the next video). Every new video also appends "▶ Next video: <url>" to the previous video's description.

**Not possible through the YouTube API — the bot prepares it, you click (1 minute each):**
* **Community-tab posts (image, poll, question).** The API has no endpoint. `data/community_posts.md` lists, for each episode, three ready posts with the day to publish
  (an image post on release day, a poll the next day, a question after that); the text, the poll options and the picture (`data/community/`) are also stored in the database
  (`community_posts`). Tick them off, or `python main_story.py community-done <id>`.
* **End screens (the next video).** No API either. `data/end_screen_checklist.md` gets one line per new video: "End screen of <previous> → add a Video element pointing to <new>".
  The playlist's autoplay and the "Next video" description link cover the same need without a click.
* **Related video on Shorts.** `data/related_video_checklist.md` lists every Short with the episode it should point to.
* **"Altered content" disclosure:** every upload (long and Short) is declared as synthetic/altered media through the API. Facebook and Instagram have no API field for it.
* **Reply to comments yourself** in the first 48 hours; pinning is not in the API.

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

* **Images — free, open-source FLUX.1-schnell on Cloudflare, then AI Horde, then stock.** Stock photos never match the scene or the characters, so the bot generates
  every scene with AI: **Cloudflare Workers AI** (the open FLUX.1 [schnell] model; free: 10,000 neurons a day, no credit card; needs `CLOUDFLARE_ACCOUNT_ID` +
  `CLOUDFLARE_API_TOKEN`) → **AI Horde** (free community GPUs, anonymous, 512×512, 20 steps; an optional free key in `AI_HORDE_API_KEY` gets better priority;
  anonymous queues can be hundreds of jobs deep, so a job whose estimated wait is over 90 s is cancelled at once and two failures in a row switch it off for the run) →
  Pexels → Pixabay. Pollinations and Hugging Face are not used.
  *Cloudflare setup (5 minutes):* dash.cloudflare.com → copy the **Account ID** (a 32-character code of letters a–f and digits) → My Profile → API Tokens → Create Token →
  template **"Workers AI"** → copy the token (about 40 characters). A `HTTP 401` in the log is a wrong Account ID or a token without Workers AI permission; the log now says which.
  *Budget:* one FLUX image costs ~173 neurons, so the free pool is ~57 images a day: a long video uses up to 40 (one per scene), each Short up to 3, plus 1 thumbnail and 1
  community picture. **Do not run two builds on the same day.**
* **Facebook needs a PAGE access token** (`pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `publish_video`; `FB_PAGE_ID` = the Page's own id).
  Facebook/Instagram failures never undo a YouTube publish.
* **YouTube is primary**: if its long upload fails the run fails (nothing is recorded; the slot stays open and the next daily run retries it).
* **Gemini overload (503)** is temporary on Google's side; the bot retries and falls back to the second model, and the next day's run tries again.
* **The risk no code removes:** YouTube's monetization rules target mass-produced, repetitive content. AI narration over generated pictures is allowed when the story is
  original and adds real value (characters, recaps, cliffhangers), but many near-identical low-effort uploads is what gets channels rejected.

## 6. Safety nets (run before every bot run)

```
python tools/wiring_audit.py                             # every module imported, every secret wired, workflows valid
python -m unittest discover -s tests -p "test_*.py" -v   # 250+ tests, incl. injected failures, real-ffmpeg audio/video checks and a learning-loop simulation
python tests/e2e_story_render.py                         # slow, by hand: 2 episodes rendered for real (unlisted, Shorts scripts, queue, make-public)
```

## 7. Troubleshooting

| You see | Cause | Do |
|---|---|---|
| `No weekly slot is open` | the next slots are already filled | normal; use `force` to look 2 weeks ahead |
| `Cloudflare FLUX unavailable: HTTP 401 ... VALID but ... refuses Workers AI` | the token has no Workers AI permission, or the Account ID is another account's | edit the token: Account → Workers AI → Read; check the Account ID |
| `Cloudflare FLUX not used: CLOUDFLARE_ACCOUNT_ID must be the 32-character ...` | wrong value in the secret | copy the Account ID again |
| `Cloudflare FLUX unavailable: ... allowance` | the free 10,000 neurons are used up | wait for 00:00 UTC; one build a day fits |
| `AI Horde ... estimated wait` / `AI Horde unavailable: 2 failed images` | the anonymous queue is long | normal; get a free key at aihorde.net and set `AI_HORDE_API_KEY` |
| `FACEBOOK PERMISSION PROBLEM` | token cannot publish to the Page | see section 5 |
| `Gemini ... overloaded (503)` | Google's model is busy | automatic retry + fallback model; the next run tries again |
| `these required emotions are missing` / `stock horror phrases` / `genre runs for over` | the model's draft broke a rule | automatic retry with that feedback |
| `quotaExceeded` (YouTube) | one episode with its Shorts costs most of the 10k daily API units | never run two builds on the same day |
| `YouTube Analytics refused ... yt-analytics.readonly` | the refresh token lacks the analytics scope | make a new token with that scope |
| videos are not found by anyone | they are still unlisted | run `make-public` (or set `AUTO_PUBLIC=1`) |

## 8. Layout

```
main_story.py                       entry point: build | publish-queue | make-public | community-done | schedule
src/config.py                       every setting (slots, series rules, emotions, keywords...)
src/schedule.py                     weekly slots (US Eastern, DST-safe), daily Short slots, slot learning
src/series_planner.py               which story gets the next part; hit / average / flop decisions
src/series_bible.py                 cast, voices, looks, rolling recap, open threads
src/story_writer.py                 writes one blended episode (validated: 5 emotions, jumpscare, hook, genre shifts, promise)
src/hooks.py / shorts_writer.py     the hook doctor; the Shorts' own scripts (hook, loop, follow)
src/voice_actor.py / spoken_numbers.py   phrase-level voice (pauses, breaths, whispers) and numbers spoken as words
src/community.py                    Community-tab posts + end-screen to-do (prepared; the API cannot post them)
src/story_pipeline.py / story_shorts.py / story_thumbnail.py / video_builder.py / audio_*.py
src/visual_generator.py             Cloudflare FLUX -> AI Horde -> Pexels -> Pixabay; scene images + 9:16 re-framing
src/platform_metadata.py            titles, descriptions, tags, hashtags per platform
src/youtube_uploader.py / youtube_analytics.py / facebook_publisher.py / instagram_publisher.py
src/strategy.py / packaging.py / repackage.py   the learning loop: choose, measure, re-package, goals, first comment
src/cta_library.py / style_guard.py / safety_words.py   spoken calls to action, human-voice guard, monetization-safe wording
src/topic_ideas.py                  the 70/20/10 topic mix (evergreen / live US demand / seasonal)
src/database.py                     series, episodes + real numbers, slots, playlists, publish queue
src/topic_research.py / node_bridge.py / pattern_analytics.py / story_analytics_sync.py
tools/wiring_audit.py   tests/   .github/workflows/run-story-bot.yml, story-analytics.yml
data/related_video_checklist.md     created by the bot: Shorts to link to their episode in Studio
data/community_posts.md, data/community/   created by the bot: Community-tab posts (text, poll, image) to publish
data/end_screen_checklist.md        created by the bot: which video's end screen should point to which
```
