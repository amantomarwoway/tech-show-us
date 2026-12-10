"""
One image per scene: Pollinations (AI) -> Cloudflare Workers AI FLUX.1-schnell (AI, free tier) -> AI Horde (AI,
free, no signup) -> Pexels (stock) -> Pixabay (stock).

PRODUCTION LESSONS built in:
  * Pollinations moved to gen.pollinations.ai: an API key is REQUIRED (anonymous
    requests return 401) and each image spends pollen balance (HTTP 402 when empty).
    A first real run showed 401/402 on every scene and all images came from stock
    photos — hence the per-run circuit breaker below.
  * Pexels intermittently 403s; Pixabay is the dependable stock fallback and is
    spaced by PIXABAY_SLEEP_SEC to respect its rate limit.
  * The stock fallbacks search on the FIRST few words of the prompt, which is why
    the Western-culture suffix is appended at the END (see story_pipeline).
  * Cloudflare Workers AI runs the open FLUX.1 [schnell] model free (10,000 neurons/day, ~57 full-size images),
    needs CLOUDFLARE_ACCOUNT_ID + CLOUDFLARE_API_TOKEN, and always returns a 1024x1024 image — cover-cropped here to
    the video's aspect ratio. Its daily allowance running out (or a rejected token) switches it OFF for the run and
    the stock fallbacks take over. (Hugging Face Inference is NOT used: since 7 Oct 2026 free accounts get no credits.)
  * AI Horde is the zero-setup AI fallback: community GPUs running open Stable Diffusion, anonymous key, ~50 s an image,
    576x576 at most. It is used only when Pollinations and Cloudflare produced nothing; a job that waits too long is
    cancelled, 3 failures in a row (or ~50 minutes of total waiting) switch it OFF for the run, and a "censored"
    result (its NSFW filter) counts as a failed image so the next source answers.
  * Pollinations' keyless classic URL is NOT used: an independent Sept-2026 test got one watermarked image and then a
    payment request. Free Pollinations pollen now only comes from Quests at enter.pollinations.ai.
Every image is cover-cropped to EXACTLY width x height so ffmpeg never sees a surprise size; the uncropped original
is kept next to it as sceneN_src.jpg so Shorts can be re-framed to 9:16 from the full picture (reframe_image).
Raises only if every source fails.
"""
import base64
import io
import logging
import os
import random
import re
import time
from pathlib import Path
from urllib.parse import quote

import requests
from PIL import Image, ImageFilter

from src.config import (
    AI_HORDE_ANON_KEY,
    AI_HORDE_API_KEY_ENV,
    AI_HORDE_BASE,
    AI_HORDE_MAX_FAILURES,
    AI_HORDE_MAX_TOTAL_SEC,
    AI_HORDE_MAX_WAIT_SEC,
    AI_HORDE_NEGATIVE,
    AI_HORDE_POLL_SEC,
    AI_HORDE_SIZE,
    AI_HORDE_STEPS,
    CLOUDFLARE_ACCOUNT_ID_ENV,
    CLOUDFLARE_API_BASE,
    CLOUDFLARE_API_TOKEN_ENV,
    CLOUDFLARE_DAILY_NEURONS,
    CLOUDFLARE_IMAGE_MODEL,
    CLOUDFLARE_NEURONS_PER_IMAGE,
    CLOUDFLARE_SLEEP_SEC,
    CLOUDFLARE_STEPS,
    CLOUDFLARE_TIMEOUT_SEC,
    PEXELS_API_KEY_ENV,
    PEXELS_SEARCH_URL,
    PIXABAY_API_KEY_ENV,
    PIXABAY_SEARCH_URL,
    PIXABAY_SLEEP_SEC,
    POLLINATIONS_API_KEY_ENV,
    POLLINATIONS_BALANCE_URL,
    POLLINATIONS_BASE,
    POLLINATIONS_MODELS,
    POLLINATIONS_SLEEP_SEC,
    POLLINATIONS_TIMEOUT_SEC,
    REQUEST_TIMEOUT_SEC,
    SCENES_DIR,
)

log = logging.getLogger(__name__)

_STOPWORDS = {
    "a", "an", "the", "of", "in", "on", "at", "and", "with", "to", "from", "by", "for", "is", "are", "was",
    "his", "her", "their", "its", "as", "into", "over", "under", "near", "while", "who", "that", "this",
    "very", "cinematic", "photorealistic", "dark", "moody", "lighting", "shot", "close", "wide", "up",
}
MAX_PROMPT_CHARS = 900


def _keywords(prompt: str, n: int = 6) -> str:
    words = [w for w in re.findall(r"[A-Za-z]+", prompt.lower()) if w not in _STOPWORDS and len(w) > 2]
    return " ".join(words[:n]) or "dark night"


def _fit(img: Image.Image, width: int, height: int) -> Image.Image:
    """Cover-crop to exactly width x height."""
    img = img.convert("RGB")
    scale = max(width / img.width, height / img.height)
    img = img.resize((max(int(img.width * scale + 0.5), width), max(int(img.height * scale + 0.5), height)))
    left, top = (img.width - width) // 2, (img.height - height) // 2
    return img.crop((left, top, left + width, top + height))


def _decode(content: bytes) -> Image.Image | None:
    if len(content) < 5_000:
        return None
    try:
        img = Image.open(io.BytesIO(content))
        img.load()
        return img
    except Exception:
        return None


_pollinations_off_reason: str | None = None   # circuit breaker, per run
_pollinations_notes_shown: set[str] = set()


def _note_once(key: str, level, msg: str, *args) -> None:
    if key not in _pollinations_notes_shown:
        _pollinations_notes_shown.add(key)
        log.log(level, msg, *args)


def _log_pollinations_balance(api_key: str) -> None:
    """One INFO line with the account balance so a 402 is diagnosable from the log."""
    if "balance" in _pollinations_notes_shown:
        return
    _pollinations_notes_shown.add("balance")
    try:
        resp = requests.get(POLLINATIONS_BALANCE_URL, headers={"Authorization": f"Bearer {api_key}"}, timeout=15)
        log.info("Pollinations account balance (HTTP %s): %s", resp.status_code, resp.text[:160])
    except Exception as e:                      # purely informational — never let it break a run
        log.info("Pollinations balance lookup failed: %s", e)


def _pollinations(prompt: str, width: int, height: int) -> Image.Image | None:
    """AI image from Pollinations. An API key is REQUIRED (anonymous requests get
    401). Each model in POLLINATIONS_MODELS is tried in order. When every model
    answers 401/402 the source is switched OFF for the rest of the run — no point
    sending 70 more doomed requests — and the stock-photo fallbacks take over."""
    global _pollinations_off_reason
    key = os.environ.get(POLLINATIONS_API_KEY_ENV)
    if not key:
        _note_once("nokey", logging.WARNING, "%s is not set — Pollinations skipped, using stock photos", POLLINATIONS_API_KEY_ENV)
        return None
    if _pollinations_off_reason:
        return None
    _log_pollinations_balance(key)
    url = f"{POLLINATIONS_BASE}{quote(prompt[:MAX_PROMPT_CHARS], safe='')}"
    headers = {"Authorization": f"Bearer {key}"}
    statuses = []
    for model in POLLINATIONS_MODELS:
        for attempt in (1, 2):                     # a 429 gets exactly one retry of the SAME model
            time.sleep(POLLINATIONS_SLEEP_SEC)
            params = {"width": width, "height": height, "model": model, "nologo": "true", "seed": random.randint(1, 10_000_000)}
            try:
                resp = requests.get(url, params=params, headers=headers, timeout=POLLINATIONS_TIMEOUT_SEC)
            except requests.RequestException as e:
                log.warning("Pollinations (%s) request error: %s", model, e)
                break
            if resp.status_code == 200:
                img = _decode(resp.content)
                if img is not None:
                    return img
                log.warning("Pollinations (%s) returned a non-image / tiny response", model)
                break
            if resp.status_code == 429 and attempt == 1:
                retry_after = str((getattr(resp, "headers", None) or {}).get("Retry-After", "10"))
                wait = min(int(retry_after) if retry_after.isdigit() else 10, 30)
                log.warning("Pollinations (%s) rate-limited (429) — pausing %ds, then one retry", model, wait)
                time.sleep(wait)
                continue
            statuses.append(resp.status_code)
            log.warning("Pollinations (%s) HTTP %s", model, resp.status_code)
            break
        if 401 in statuses:
            break                                  # a bad key fails for every model
    if statuses and all(c in (401, 402) for c in statuses):
        _pollinations_off_reason = "HTTP 401 (key rejected)" if 401 in statuses else "HTTP 402 (no pollen balance)"
        log.error("Pollinations unavailable: %s — using Pexels/Pixabay stock photos for the rest of this run. "
                  "Top up / check the balance at enter.pollinations.ai to get AI-generated scenes.", _pollinations_off_reason)
    return None


_cloudflare_off_reason: str | None = None     # circuit breaker, per run
_cloudflare_images = 0
_DAILY_LIMIT_WORDS = ("allocation", "neurons", "4006", "daily")


def _cf_error_text(resp) -> str:
    try:
        body = resp.json()
        errors = body.get("errors") or []
        text = "; ".join(f"{e.get('code')}: {e.get('message')}" for e in errors if isinstance(e, dict))
        return text or str(body)[:200]
    except Exception:
        return str(getattr(resp, "text", "") or "")[:200]


def _cf_image(resp) -> Image.Image | None:
    """Workers AI answers FLUX with JSON {"result": {"image": "<base64>"}}; some models answer raw image bytes."""
    ctype = str((getattr(resp, "headers", None) or {}).get("Content-Type", "")).lower()
    if ctype.startswith("image/"):
        return _decode(resp.content)
    try:
        body = resp.json()
    except Exception:
        return _decode(resp.content)
    result = body.get("result") if isinstance(body, dict) else None
    b64 = result.get("image") if isinstance(result, dict) else result if isinstance(result, str) else None
    b64 = b64 or (body.get("image") if isinstance(body, dict) else None)
    if not b64:
        return None
    try:
        return _decode(base64.b64decode(b64))
    except Exception:
        return None


def _cloudflare(prompt: str, width: int, height: int) -> Image.Image | None:
    """AI image from the open FLUX.1-schnell model on Cloudflare Workers AI (free: 10,000 neurons/day, no card).
    The model returns a fixed-size square, so `width`/`height` are not sent — _fit() crops it afterwards. A rejected
    token (401/403) or the daily allowance running out switches the source OFF for the rest of the run."""
    global _cloudflare_off_reason, _cloudflare_images
    account, token = os.environ.get(CLOUDFLARE_ACCOUNT_ID_ENV), os.environ.get(CLOUDFLARE_API_TOKEN_ENV)
    if not (account and token):
        _note_once("cf-nokey", logging.INFO, "Cloudflare FLUX not configured (%s / %s) — skipped",
                   CLOUDFLARE_ACCOUNT_ID_ENV, CLOUDFLARE_API_TOKEN_ENV)
        return None
    if _cloudflare_off_reason:
        return None
    url = f"{CLOUDFLARE_API_BASE}/{account}/ai/run/{CLOUDFLARE_IMAGE_MODEL}"
    headers = {"Authorization": f"Bearer {token}"}
    for attempt in (1, 2):
        time.sleep(CLOUDFLARE_SLEEP_SEC)
        try:
            resp = requests.post(url, headers=headers, json={"prompt": prompt[:2000], "steps": CLOUDFLARE_STEPS},
                                 timeout=CLOUDFLARE_TIMEOUT_SEC)
        except requests.RequestException as e:
            log.warning("Cloudflare FLUX request error: %s", e)
            return None
        if resp.status_code == 200:
            img = _cf_image(resp)
            if img is not None:
                _cloudflare_images += 1
                used = _cloudflare_images * CLOUDFLARE_NEURONS_PER_IMAGE
                log.info("Cloudflare FLUX image #%d (~%d of %d free neurons used this run)", _cloudflare_images, used, CLOUDFLARE_DAILY_NEURONS)
                return img
            log.warning("Cloudflare FLUX returned no usable image: %s", str(getattr(resp, "text", ""))[:120])
            return None
        detail = _cf_error_text(resp)
        if resp.status_code in (401, 403):
            _cloudflare_off_reason = f"HTTP {resp.status_code} (token rejected or without Workers AI permission)"
        elif any(w in detail.lower() for w in _DAILY_LIMIT_WORDS):
            _cloudflare_off_reason = "the free daily allowance (10,000 neurons) is used up — it resets at 00:00 UTC"
        elif resp.status_code == 429 and attempt == 1:
            retry_after = str((getattr(resp, "headers", None) or {}).get("Retry-After", "10"))
            wait = min(int(retry_after) if retry_after.isdigit() else 10, 30)
            log.warning("Cloudflare FLUX rate-limited (429) — pausing %ds, then one retry", wait)
            time.sleep(wait)
            continue
        else:
            log.warning("Cloudflare FLUX HTTP %s: %s", resp.status_code, detail)
            return None
        log.error("Cloudflare FLUX unavailable: %s — stock photos take over for the rest of this run.", _cloudflare_off_reason)
        return None
    return None


def _download(url: str) -> Image.Image | None:
    try:
        resp = requests.get(url, timeout=REQUEST_TIMEOUT_SEC * 2)
        return _decode(resp.content) if resp.status_code == 200 else None
    except requests.RequestException as e:
        log.warning("Image download failed: %s", e)
        return None


_horde_off_reason: str | None = None          # circuit breaker, per run
_horde_failures = 0                            # consecutive failed images
_horde_waited = 0                              # seconds spent waiting in the queue this run


def _horde_fail(reason: str) -> None:
    """One failed image; enough in a row (or too much total waiting) switches the Horde off for the run."""
    global _horde_off_reason, _horde_failures
    _horde_failures += 1
    log.warning("AI Horde image failed (%d in a row): %s", _horde_failures, reason)
    if _horde_failures >= AI_HORDE_MAX_FAILURES:
        _horde_off_reason = f"{_horde_failures} failed images in a row"
        log.error("AI Horde unavailable: %s — stock photos take over for the rest of this run.", _horde_off_reason)


def _horde(prompt: str, width: int, height: int) -> Image.Image | None:
    """AI image from the AI Horde: submit -> poll -> fetch. Free and keyless (anonymous key), but slow and queue-
    dependent, so it is the LAST AI source. Always a AI_HORDE_SIZE square (the anonymous limit is 580x580)."""
    global _horde_off_reason, _horde_failures, _horde_waited
    if _horde_off_reason:
        return None
    headers = {"apikey": os.environ.get(AI_HORDE_API_KEY_ENV) or AI_HORDE_ANON_KEY,
               "Client-Agent": "hey-darky:1.0:github.com/amantomarwoway/tech-show-us"}
    payload = {
        "prompt": f"{prompt[:900]} ### {AI_HORDE_NEGATIVE}",
        "params": {"width": AI_HORDE_SIZE, "height": AI_HORDE_SIZE, "steps": AI_HORDE_STEPS, "cfg_scale": 7,
                   "sampler_name": "k_euler_a", "n": 1},
        "nsfw": False, "censor_nsfw": True, "trusted_workers": False, "slow_workers": True, "r2": True,
    }
    try:
        resp = requests.post(f"{AI_HORDE_BASE}/generate/async", headers=headers, json=payload, timeout=REQUEST_TIMEOUT_SEC)
    except requests.RequestException as e:
        _horde_fail(f"submit error: {e}")
        return None
    if resp.status_code not in (200, 202):
        if resp.status_code in (401, 403):
            _horde_off_reason = f"HTTP {resp.status_code} (key or size refused)"
            log.error("AI Horde unavailable: %s — %s", _horde_off_reason, str(getattr(resp, "text", ""))[:160])
        elif resp.status_code == 400:
            log.warning("AI Horde refused this prompt (HTTP 400): %s", str(getattr(resp, "text", ""))[:160])  # a prompt problem, not an outage
        else:
            _horde_fail(f"submit HTTP {resp.status_code}")
        return None
    try:
        job_id = resp.json()["id"]
    except (ValueError, KeyError, TypeError):
        _horde_fail("submit returned no job id")
        return None

    waited = 0
    while True:
        time.sleep(AI_HORDE_POLL_SEC)
        waited += AI_HORDE_POLL_SEC
        _horde_waited += AI_HORDE_POLL_SEC
        try:
            check = requests.get(f"{AI_HORDE_BASE}/generate/check/{job_id}", headers=headers, timeout=REQUEST_TIMEOUT_SEC).json()
        except (requests.RequestException, ValueError) as e:
            check = {}
            log.warning("AI Horde status check failed: %s", e)
        if check.get("done"):
            break
        reason = None
        if check.get("faulted"):
            reason = "the job faulted"
        elif check.get("is_possible") is False:
            reason = "no worker can serve this request"
        elif waited >= AI_HORDE_MAX_WAIT_SEC:
            reason = f"still queued after {waited}s (position {check.get('queue_position')})"
        if reason:
            try:                                   # be polite: free the queue slot
                requests.delete(f"{AI_HORDE_BASE}/generate/status/{job_id}", headers=headers, timeout=REQUEST_TIMEOUT_SEC)
            except requests.RequestException:
                pass
            _horde_fail(reason)
            if _horde_waited >= AI_HORDE_MAX_TOTAL_SEC and not _horde_off_reason:
                _horde_off_reason = f"{_horde_waited}s spent waiting in the queue this run"
                log.error("AI Horde unavailable: %s — stock photos take over for the rest of this run.", _horde_off_reason)
            return None

    try:
        gens = requests.get(f"{AI_HORDE_BASE}/generate/status/{job_id}", headers=headers, timeout=REQUEST_TIMEOUT_SEC).json().get("generations") or []
    except (requests.RequestException, ValueError) as e:
        _horde_fail(f"result fetch error: {e}")
        return None
    gen = gens[0] if gens else {}
    if not gen or gen.get("censored") or gen.get("state") == "censored":
        log.warning("AI Horde returned no image / a censored one for this prompt — the next source answers")
        return None                                # a prompt problem, not an outage: no breaker count
    ref = str(gen.get("img") or "")
    img = _download(ref) if ref.startswith("http") else None
    if img is None and ref and not ref.startswith("http"):
        try:
            img = _decode(base64.b64decode(ref))
        except Exception:
            img = None
    if img is None:
        _horde_fail("the finished image could not be downloaded")
        return None
    _horde_failures = 0
    log.info("AI Horde image done after ~%ds in the queue (%dx%d, model %s)", waited, img.width, img.height, gen.get("model"))
    return img


def _pexels(prompt: str, width: int, height: int) -> Image.Image | None:
    key = os.environ.get(PEXELS_API_KEY_ENV)
    if not key:
        return None
    try:
        resp = requests.get(
            PEXELS_SEARCH_URL, headers={"Authorization": key}, timeout=REQUEST_TIMEOUT_SEC,
            params={"query": _keywords(prompt), "per_page": 15,
                    "orientation": "portrait" if height > width else "landscape"},
        )
        if resp.status_code != 200:
            log.warning("Pexels HTTP %s", resp.status_code)
            return None
        photos = resp.json().get("photos", [])
    except (requests.RequestException, ValueError) as e:
        log.warning("Pexels error: %s", e)
        return None
    random.shuffle(photos)
    for p in photos[:3]:
        img = _download(p.get("src", {}).get("large2x") or p.get("src", {}).get("large", ""))
        if img is not None:
            return img
    return None


def _pixabay(prompt: str, width: int, height: int) -> Image.Image | None:
    key = os.environ.get(PIXABAY_API_KEY_ENV)
    if not key:
        return None
    time.sleep(PIXABAY_SLEEP_SEC)
    try:
        resp = requests.get(
            PIXABAY_SEARCH_URL, timeout=REQUEST_TIMEOUT_SEC,
            params={"key": key, "q": _keywords(prompt), "image_type": "photo", "per_page": 20,
                    "safesearch": "true", "orientation": "vertical" if height > width else "horizontal"},
        )
        if resp.status_code != 200:
            log.warning("Pixabay HTTP %s", resp.status_code)
            return None
        hits = resp.json().get("hits", [])
    except (requests.RequestException, ValueError) as e:
        log.warning("Pixabay error: %s", e)
        return None
    random.shuffle(hits)
    for h in hits[:3]:
        img = _download(h.get("largeImageURL") or h.get("webformatURL", ""))
        if img is not None:
            return img
    return None


def _sharpen_if_upscaled(img: Image.Image, source_size: tuple[int, int], width: int, height: int) -> Image.Image:
    """A 1024-pixel FLUX image shown at 1080p is enlarged ~1.9x; a light unsharp mask keeps it crisp."""
    if max(width / source_size[0], height / source_size[1]) > 1.25:
        return img.filter(ImageFilter.UnsharpMask(radius=1.4, percent=70, threshold=2))
    return img


def _save_scene(img: Image.Image, dest: Path, width: int, height: int) -> None:
    img = img.convert("RGB")
    img.save(dest.with_name(dest.stem + "_src.jpg"), "JPEG", quality=95)        # the uncropped original
    _sharpen_if_upscaled(_fit(img, width, height), img.size, width, height).save(dest, "JPEG", quality=92)


def reframe_image(path: Path, width: int, height: int, out_path: Path) -> Path:
    """The same picture cropped to another aspect ratio (a 16:9 scene -> a 9:16 Short). Works from the uncropped
    original (sceneN_src.jpg) when it exists, so a vertical crop of a square FLUX image keeps 56% of its width
    instead of 32% of an already-cropped 16:9 frame."""
    path = Path(path)
    src = path.with_name(path.stem + "_src.jpg")
    with Image.open(src if src.exists() else path) as img:
        img = img.convert("RGB")
        _sharpen_if_upscaled(_fit(img, width, height), img.size, width, height).save(out_path, "JPEG", quality=92)
    return out_path


def generate_scene_image(
    visual_prompt: str, scene_number, width: int = 1920, height: int = 1080
) -> Path:
    """Returns the path of a width x height JPEG (the uncropped original is saved beside it as *_src.jpg).
    Raises if all sources fail."""
    dest = SCENES_DIR / f"scene{scene_number}.jpg"
    sources = (("Pollinations", _pollinations), ("Cloudflare FLUX", _cloudflare), ("AI Horde", _horde),
               ("Pexels", _pexels), ("Pixabay", _pixabay))
    for name, source in sources:
        img = source(visual_prompt, width, height)
        if img is not None:
            _save_scene(img, dest, width, height)
            log.info("Image for scene %s from %s", scene_number, name)
            return dest
    raise RuntimeError(f"All image sources failed for scene {scene_number}: {visual_prompt[:80]!r}")
