"""
Thumbnail for a story's long video: ONE specific dark, atmospheric moment from
the story (the writer's `thumbnail_concept`), Western-styled like every other
image, with at most two overlaid words (`thumbnail_text`) — the image has to
carry the intrigue, not a wall of text. Saved as a JPEG under YouTube's 2 MB
limit. Never raises: a missing thumbnail must not block publishing the video.
"""
import logging
from pathlib import Path

from src.config import SCENES_DIR, THUMB_REC_OVERLAY, THUMB_STYLES
from src.story_pipeline import styled_prompt
from src.visual_generator import generate_scene_image

log = logging.getLogger(__name__)

THUMB_W, THUMB_H = 1280, 720
MAX_BYTES = 1_900_000
_FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def _compose(base: Path, text: str, out: Path, badge: str | None = None, rec: str | None = None, style: str | None = None) -> Path:
    from PIL import Image, ImageDraw, ImageFont

    img = Image.open(base).convert("RGB")
    if img.size != (THUMB_W, THUMB_H):  # cover-crop to exactly 16:9
        scale = max(THUMB_W / img.width, THUMB_H / img.height)
        img = img.resize((int(img.width * scale) + 1, int(img.height * scale) + 1))
        left, top = (img.width - THUMB_W) // 2, (img.height - THUMB_H) // 2
        img = img.crop((left, top, left + THUMB_W, top + THUMB_H))
    img = _film_look(img, style)
    if text:
        # darken the lower third so the words stay readable on any image
        shade = Image.new("RGBA", img.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(shade)
        for y in range(THUMB_H // 2, THUMB_H):
            d.line([(0, y), (THUMB_W, y)], fill=(0, 0, 0, int(190 * (y - THUMB_H // 2) / (THUMB_H // 2))))
        img = Image.alpha_composite(img.convert("RGBA"), shade).convert("RGB")
        draw = ImageDraw.Draw(img)
        size = 150 if len(text) <= 10 else 120
        while True:                                   # shrink until the words fit the frame (2-3 words can be wide)
            try:
                font = ImageFont.truetype(_FONT, size)
            except OSError:
                font = ImageFont.load_default()
                break
            box = draw.textbbox((0, 0), text, font=font, stroke_width=8)
            if box[2] - box[0] <= THUMB_W - 120 or size <= 60:
                break
            size -= 8
        box = draw.textbbox((0, 0), text, font=font, stroke_width=8)
        x = (THUMB_W - (box[2] - box[0])) // 2
        y = THUMB_H - (box[3] - box[1]) - 70
        draw.text((x, y), text, font=font, fill="#FFD700", stroke_width=8, stroke_fill="black")
    if badge:
        # a small "PART 2" tag: tells a browsing viewer at a glance that this is an episode of a series
        from PIL import ImageDraw as _D, ImageFont as _F
        draw = _D.Draw(img)
        try:
            bfont = _F.truetype(_FONT, 58)
        except OSError:
            bfont = _F.load_default()
        box = draw.textbbox((0, 0), badge, font=bfont)
        w, h = box[2] - box[0], box[3] - box[1]
        draw.rounded_rectangle((28, 28, 28 + w + 44, 28 + h + 36), radius=14, fill=(8, 8, 12))
        draw.text((50, 40), badge, font=bfont, fill="#FFD700")
    if rec:
        # security-camera look: a red REC dot and a timestamp in the top-right corner
        from PIL import ImageDraw as _D2, ImageFont as _F2
        d2 = _D2.Draw(img)
        try:
            rfont = _F2.truetype(_FONT, 46)
        except OSError:
            rfont = _F2.load_default()
        label = f"REC  {rec}"
        rb = d2.textbbox((0, 0), label, font=rfont)
        x0 = THUMB_W - (rb[2] - rb[0]) - 70
        d2.ellipse((x0 - 40, 46, x0 - 14, 72), fill=(220, 20, 20))
        d2.text((x0, 36), label, font=rfont, fill=(235, 235, 235), stroke_width=3, stroke_fill="black")
    quality = 92
    while True:
        img.save(out, "JPEG", quality=quality)
        if out.stat().st_size <= MAX_BYTES or quality <= 55:
            return out
        quality -= 8


def _glitch(img):
    """Pattern-break #1: the picture is torn — a dozen horizontal bands slide sideways and the colour channels split hard — as if the
    footage were corrupt. Deterministic (the same picture always tears the same way)."""
    import random as _r
    from PIL import ImageChops

    w, h = img.size
    rng = _r.Random(w * 31 + h)
    out = img.copy()
    for _ in range(12):
        y, band = rng.randint(0, h - 40), rng.randint(14, 70)
        shift = rng.choice((-1, 1)) * rng.randint(24, 90)
        out.paste(ImageChops.offset(img.crop((0, y, w, min(h, y + band))), shift, 0), (0, y))
    r, g, b = out.split()
    return __import__("PIL.Image", fromlist=["Image"]).merge("RGB", (ImageChops.offset(r, 14, 0), g, ImageChops.offset(b, -14, 0)))


def _spotlight(img):
    """Pattern-break #2: everything is crushed to near-black except ONE lit spot, ringed in a thin red line — the eye goes straight to it
    and the thumbnail reads as "look at THIS"."""
    from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

    w, h = img.size
    cx, cy, r = int(w * 0.66), int(h * 0.48), int(w * 0.19)
    mask = Image.new("L", (w, h), 40)
    ImageDraw.Draw(mask).ellipse((cx - r, cy - r, cx + r, cy + r), fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(36))
    lit = ImageEnhance.Contrast(ImageEnhance.Brightness(img).enhance(1.2)).enhance(1.25)
    out = Image.composite(lit, ImageEnhance.Brightness(img).enhance(0.3), mask)
    ImageDraw.Draw(out).ellipse((cx - r, cy - r, cx + r, cy + r), outline=(225, 25, 25), width=7)
    return out


def _film_look(img, style: str | None):
    """Found-footage treatment so a clean AI frame reads as raw footage at thumbnail size: a vignette for every look, and for the
    CCTV look a slight red/blue colour split, faint scanlines and grain. Pillow only (no numpy)."""
    from PIL import Image, ImageChops, ImageDraw

    w, h = img.size
    img = img.convert("RGB")
    if style == "cctv":
        r, g, b = img.split()
        img = Image.merge("RGB", (ImageChops.offset(r, 4, 0), g, ImageChops.offset(b, -4, 0)))
        lines = Image.new("L", (w, h), 255)
        d = ImageDraw.Draw(lines)
        for y in range(0, h, 4):
            d.line((0, y, w, y), fill=214)
        img = ImageChops.multiply(img, Image.merge("RGB", (lines, lines, lines)))
        noise = Image.effect_noise((w, h), 22).convert("RGB")
        img = Image.blend(img, ImageChops.add(img, noise, scale=2), 0.18)
    if style == "glitch":
        img = _glitch(img)
    elif style == "spotlight":
        img = _spotlight(img)
    small = Image.new("L", (64, 36))
    px = small.load()
    for y in range(36):
        for x in range(64):
            dist = (((x - 31.5) / 31.5) ** 2 + ((y - 17.5) / 17.5) ** 2) ** 0.5 / 1.414
            px[x, y] = int(255 * (1 - 0.55 * max(0.0, dist - 0.3) / 0.7))
    mask = small.resize((w, h), Image.BICUBIC)
    return ImageChops.multiply(img, Image.merge("RGB", (mask, mask, mask)))


def style_by_name(name: str | None) -> tuple[str, str] | None:
    return next((st for st in THUMB_STYLES if st[0] == name), None)


def pick_style(story: dict) -> tuple[str, str]:
    """(name, prompt style) — rotates over THUMB_STYLES deterministically from the story's title and part, so every
    part of a series does not look the same and a re-run of the same part looks the same."""
    key = f"{story.get('title', '')}|{story.get('part_no', 1)}"
    return THUMB_STYLES[sum(map(ord, key)) % len(THUMB_STYLES)]


def rec_time(story: dict) -> str:
    """A plausible small-hours timestamp (01:00-04:59 AM) for the CCTV look, deterministic per story."""
    n = sum(map(ord, f"{story.get('title', '')}{story.get('part_no', 1)}"))
    return f"{1 + n % 4:02d}:{(n * 7) % 60:02d} AM"


def build_story_thumbnail(story: dict, *, style: str | None = None, text: str | None = None) -> Path | None:
    """`style` (a THUMB_STYLES name) and `text` override the defaults: the learning loop chooses them, and re-packaging a video
    with a weak click-through rate calls this again with a different style and different words."""
    concept = story.get("thumbnail_concept") or story.get("premise") or story.get("title_long") or "a dark empty road at night"
    style_name, style = style_by_name(style) or pick_style(story)
    prompt = styled_prompt(f"{concept}, {style}")
    try:
        base = generate_scene_image(prompt, "story_thumb", THUMB_W, THUMB_H)
        mode, part = story.get("mode"), story.get("part_no")
        badge = ("FINAL PART" if mode == "finale" else f"PART {part}") if part and (part > 1 or mode == "finale" or story.get("series")) else None
        rec = rec_time(story) if THUMB_REC_OVERLAY and style_name == "cctv" else None
        shown = (text if text is not None else story.get("thumbnail_text") or "")
        return _compose(Path(base), str(shown).strip(), SCENES_DIR / "story_thumb_final.jpg", badge, rec, style_name)
    except Exception as e:
        log.error("Story thumbnail failed (%s) — publishing without a custom thumbnail", e)
        return None
