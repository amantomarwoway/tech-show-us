"""
A narrator who sounds like a person, built on top of Edge TTS (a flat, one-pass read tires the ear and is the first thing viewers
notice). Each BEAT is spoken as a sequence of short PHRASES, each with its own delivery, then stitched together:

  * numbers and symbols are first spoken as words ("3:14 AM" -> "three fourteen A M"; src/spoken_numbers.py);
  * natural pacing — a phrase boundary at every sentence and long clause; the gap after it depends on the punctuation (a comma breathes,
    a full stop settles, a question hangs, an ellipsis trails off) and is jittered, so no two pauses are the same length;
  * the end of every sentence DROPS in pitch and SLOWS (a statement lands; it does not float), a question lifts, a trailing "..." sinks;
  * hesitations ("I... I don't") on frightened speech, a rare "uh," in dialogue, and ELONGATION: one emphasis word per tense beat
    ("never", "alone", "please") is spoken on its own, slowed right down;
  * breaths — a soft synthesized inhale before long phrases and after long pauses;
  * WHISPER — beats marked "delivery": "whisper" are turned into a breathy whisper (noise gated by the voice) that keeps 35-60% of
    the original voice underneath so every word stays crystal clear, and CROSSFADES into and out of the whisper over 150 ms so there is no
    audible seam;
  * the gaps are never digital silence: they carry a very faint room tone (and the final mix adds a constant room-tone bed).
Output is one WAV per beat (mono, 48 kHz). Everything can be switched off with VOICE_ACTOR=0, and any failure of a beat falls back to a plain
single-pass read (the caller does that), so the voice work can never cost an episode.
"""
import logging
import random
import re
import subprocess
import zlib
from pathlib import Path

from src.config import TEMP_DIR, VOICE_ACTOR
from src.spoken_numbers import speak_numbers
from src.tts_engine import get_audio_duration_sec, synthesize_voiceover

log = logging.getLogger(__name__)

_EMPHASIS = {"never", "nothing", "nobody", "alone", "gone", "dead", "wrong", "please", "behind", "again", "watching", "mine", "stop"}
_FEAR = ("dread", "fear", "terror", "panic", "uneas", "nervous", "scared", "horror", "tense", "suspens", "whisper", "desperate", "frantic")
_GAP = {".": 0.36, "!": 0.30, "?": 0.42, "…": 0.64, "—": 0.22, ",": 0.15, ";": 0.20, ":": 0.20, "": 0.07}
BREATH_VOLUME = 0.16          # linear gain on filtered pink noise: ~ -36 dBFS next to a voice at ~ -18 dBFS
ROOM_TONE_AMPLITUDE = 0.004   # ~ -48 dBFS brown noise in the gaps: never dead silence


# ------------------------------------------------------------------------------------------ text -> phrases
def _clauses(sentence: str) -> list[dict]:
    end = sentence[-1] if sentence and sentence[-1] in ".!?…—" else ""
    if len(sentence.split()) <= 10:
        return [{"text": sentence, "end": end}]
    cuts = [m.start() for m in re.finditer(r"[,;] ", sentence)]
    if not cuts:
        return [{"text": sentence, "end": end}]
    cut = min(cuts, key=lambda i: abs(i - len(sentence) / 2))
    left, right = sentence[:cut + 1].strip(), sentence[cut + 1:].strip()
    return [{"text": left, "end": left[-1]}] + (_clauses(right) if right else [])


def split_phrases(text: str) -> list[dict]:
    """[{"text", "end"}]: one entry per sentence or long clause; `end` is the punctuation that closes it ('.', '!', '?', '…', '—', ',' ...)."""
    text = re.sub(r"\s+", " ", str(text or "")).strip().replace("...", "…").replace("--", "—")
    out = []
    for part in re.split(r"(?<=[.!?…—])\s+", text):
        if re.search(r"[A-Za-z0-9]", part):
            out.extend(_clauses(part))
    return out


def humanize(text: str, *, emotion: str, dialogue: bool, rng: random.Random) -> str:
    """The small imperfections of real speech: a frightened speaker stumbles on the first word ("I... I don't"); now and then a speaker says "uh,"."""
    fear = any(w in str(emotion).lower() for w in _FEAR)
    if dialogue and fear and rng.random() < 0.55:
        text = re.sub(r"^(\W*)I\s+(?=\w)", r"\1I… I ", text, count=1)
    elif dialogue and rng.random() < 0.10 and re.match(r"^\W*[A-HJ-Z][a-z]", text):
        text = re.sub(r"^(\W*)([A-Z])", lambda m: f"{m.group(1)}Uh, {m.group(2).lower()}", text, count=1)
    return text


def _isolate_emphasis(units: list[dict]) -> list[dict]:
    """ELONGATION: in a tense beat, one emphasis word (never, alone, please...) is spoken on its own phrase, slowed right down."""
    for i, u in enumerate(units):
        words = u["text"].split()
        for j in range(1, len(words) - 1):
            if re.sub(r"[^a-z]", "", words[j].lower()) in _EMPHASIS and len(words) >= 5:
                pre, word, post = " ".join(words[:j]), words[j], " ".join(words[j + 1:])
                return units[:i] + [{"text": pre, "end": ""}, {"text": word.strip(",.;"), "end": "", "emphasis": True},
                                    {"text": post, "end": u["end"]}] + units[i + 1:]
    return units


def _num(value: str) -> int:
    return int(re.sub(r"[^0-9+-]", "", str(value)) or 0)


def _clamp(v: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, v))


def unit_prosody(unit: dict, base_rate: int, base_pitch: int, rng: random.Random, *, whisper: bool = False) -> tuple[str, str]:
    """Edge TTS (rate, pitch) strings for one phrase. The end of a statement DROPS and slows, a question lifts, a trailing ellipsis sinks, an
    emphasis word is slowed right down; a whisper is slower and lower; a little jitter keeps two phrases from sounding the same."""
    r, p, end = base_rate, base_pitch, unit["end"]
    if end in (".", "!"):
        r, p = r - 8, p - 4
    elif end == "?":
        r, p = r - 3, p + 3
    elif end == "…":
        r, p = r - 16, p - 5
    elif end in (",", ";", ":"):
        r, p = r - 1, p + 1
    elif end == "—":
        r -= 5
    if unit.get("emphasis"):
        r, p = r - 28, p - 4
    if whisper:
        r, p = r - 10, p - 5
    r += rng.randint(-2, 2)
    p += rng.randint(-1, 1)
    return f"{_clamp(r, -60, 60):+d}%", f"{_clamp(p, -40, 40):+d}Hz"


def pause_plan(units: list[dict], rng: random.Random) -> list[tuple[float, float]]:
    """[(gap seconds, breath seconds)] for the gap AFTER each phrase (the last is (0, 0)). The gap follows the punctuation, jittered; a breath
    comes before a long phrase or after a long, trailing pause."""
    plan = []
    for i, u in enumerate(units):
        if i == len(units) - 1:
            plan.append((0.0, 0.0))
            continue
        gap = _GAP.get(u["end"], 0.07) * rng.uniform(0.8, 1.25)
        nxt = len(units[i + 1]["text"].split())
        breath = 0.0
        if gap >= 0.3 and (nxt >= 7 and rng.random() < 0.55 or u["end"] == "…" and rng.random() < 0.5):
            breath = rng.uniform(0.30, 0.45)
        plan.append((max(gap - breath, 0.05) if breath else gap, breath))
    return plan


# ------------------------------------------------------------------------------------------ audio
def _run(cmd: list[str]) -> None:
    subprocess.run(cmd, check=True, capture_output=True, text=True)


def join_units(paths: list[Path], plan: list[tuple[float, float]], out: Path) -> Path:
    """Stitch the phrases with their gaps (faint room tone, never digital silence) and breaths into one mono 48 kHz WAV; every phrase gets a few
    milliseconds of fade in/out so nothing clicks."""
    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    filters, labels, n = [], [], 0
    for i, path in enumerate(paths):
        dur = get_audio_duration_sec(path)
        cmd += ["-i", str(path)]
        filters.append(f"[{n}:a]aresample=48000,aformat=sample_fmts=s16:channel_layouts=mono,afade=t=in:d=0.008,"
                       f"afade=t=out:st={max(dur - 0.04, 0):.3f}:d=0.03[u{i}]")
        labels.append(f"[u{i}]")
        n += 1
        gap, breath = plan[i]
        if gap > 0.01:
            cmd += ["-f", "lavfi", "-t", f"{gap:.3f}", "-i", f"anoisesrc=color=brown:amplitude={ROOM_TONE_AMPLITUDE}:sample_rate=48000"]
            filters.append(f"[{n}:a]aformat=sample_fmts=s16:channel_layouts=mono[g{i}]")
            labels.append(f"[g{i}]")
            n += 1
        if breath > 0.05:
            cmd += ["-f", "lavfi", "-t", f"{breath:.3f}", "-i", "anoisesrc=color=pink:amplitude=0.5:sample_rate=48000"]
            filters.append(f"[{n}:a]highpass=f=350,lowpass=f=4200,afade=t=in:d={breath * 0.4:.3f},"
                           f"afade=t=out:st={breath * 0.45:.3f}:d={breath * 0.55:.3f},volume={BREATH_VOLUME},"
                           f"aformat=sample_fmts=s16:channel_layouts=mono[b{i}]")
            labels.append(f"[b{i}]")
            n += 1
    graph = ";".join(filters) + ";" + "".join(labels) + f"concat=n={len(labels)}:v=0:a=1[out]"
    _run(cmd + ["-filter_complex", graph, "-map", "[out]", "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", str(out)])
    return out


def whisperize(src: Path, out: Path) -> Path:
    """Turn a spoken beat into a whisper without losing a word: the voice (high-passed, a little quieter) is kept as the base and a breathy noise,
    gated by the voice so it exists only while the narrator speaks, is mixed in. The dry voice is ramped from full to 35% over the first and last
    150 ms while the whisper ramps in/out — a CROSSFADE, so the neighbouring normal beats join without a seam. The length is unchanged."""
    dur = get_audio_duration_sec(src)
    ramp = max(min(0.15, dur / 4), 0.02)
    tail = max(dur - ramp, ramp)
    vol = (f"volume='if(lt(t,{ramp:.3f}),1-t/{ramp:.3f}*0.65,if(gt(t,{tail:.3f}),0.35+(t-{tail:.3f})/{ramp:.3f}*0.65,0.35))':eval=frame")
    graph = (f"[0:a]aformat=sample_fmts=fltp:channel_layouts=mono,asplit=3[dry][sc][wv];"
             f"[1:a]aformat=sample_fmts=fltp:channel_layouts=mono,bandpass=f=3000:width_type=h:w=4500[nz];"
             f"[nz][sc]sidechaingate=threshold=0.02:ratio=9000:attack=5:release=110:range=0.03[gn0];"
             f"[wv]highpass=f=260,lowpass=f=7800,volume=0.9,afade=t=in:d={ramp:.3f},afade=t=out:st={tail:.3f}:d={ramp:.3f}[w];"
             f"[gn0]volume=0.9,afade=t=in:d={ramp:.3f},afade=t=out:st={tail:.3f}:d={ramp:.3f}[g];"
             f"[dry]{vol}[d];"
             f"[d][w][g]amix=inputs=3:normalize=0:duration=first,alimiter=limit=0.92[o]")
    _run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-f", "lavfi", "-t", f"{dur + 0.1:.3f}",
          "-i", "anoisesrc=color=white:amplitude=0.7:sample_rate=48000", "-filter_complex", graph, "-map", "[o]",
          "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", "-t", f"{dur:.3f}", str(out)])
    return out


def speak_beat(text: str, name: str, voice: str | None, rate: str, pitch: str, *, emotion: str = "", whisper: bool = False,
               dialogue: bool = False, synth=None) -> Path:
    """One beat as a WAV (see the module docstring). `synth` is the single-pass synthesis function (the pipeline passes its own, so one
    function is the only door to the speech service — and a test that replaces it replaces it for the phrase-level voice too).
    Raises on any failure — the caller falls back to a plain read."""
    synth = synth or synthesize_voiceover
    if not VOICE_ACTOR:
        return synth(text, f"{name}.mp3", voice=voice, rate=rate, pitch=pitch)
    rng = random.Random(zlib.crc32(name.encode()))
    spoken = humanize(speak_numbers(text), emotion=emotion, dialogue=dialogue, rng=rng)
    units = split_phrases(spoken)
    if not units:
        raise ValueError("nothing to speak")
    if whisper or any(w in str(emotion).lower() for w in _FEAR):
        units = _isolate_emphasis(units)
    base_r, base_p = _num(rate), _num(pitch)
    parts = []
    for i, u in enumerate(units):
        r, p = unit_prosody(u, base_r, base_p, rng, whisper=whisper)
        phrase = u["text"].rstrip("…—") + ("," if u["end"] in ("…", "—") else "")
        parts.append(synth(phrase, f"{name}_p{i}.mp3", voice=voice, rate=r, pitch=p))
    out = join_units(parts, pause_plan(units, rng), TEMP_DIR / f"{name}.wav")
    return whisperize(out, TEMP_DIR / f"{name}_whisper.wav") if whisper else out
