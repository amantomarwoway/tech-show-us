"""
Assembles a story video from one image + one voice-over per beat.

PIPELINE (each stage encodes as little as possible):
  1. one silent Ken Burns clip per beat — slow centered zoom (alternating in/out),
     sized by CUMULATIVE frame boundaries: clip i covers
     round(end_i * FPS) - round(start_i * FPS) frames, so the total frame count
     matches the total voice-over to within ONE frame no matter how many beats.
     (Rounding each clip separately drifts: 40 clips x up to 1/60 s adds up.)
  2. clips joined with the fast stream-copy concat demuxer
  3. every beat's voice-over joined into ONE master track (encoded once)
  4. a single final pass: optional LUT colour grade + burned-in ASS captions,
     video encoded once, audio encoded once
Captions, the audio-mix timeline and the video all derive from the same real
voice-over durations, so everything stays in sync end to end.
Background music / sound effects are layered afterwards by src/audio_mixer.py.
"""
import logging
import math
import subprocess
from pathlib import Path

from src.config import (
    CLIP_PRESET,
    CRF,
    DEFAULT_LUT,
    FILM_GRAIN,
    FILM_LOOK,
    FILM_VIGNETTE_CORNER,
    FINAL_BUFSIZE,
    FINAL_MAXRATE,
    FINAL_PRESET,
    FPS,
    HANDHELD_SHAKE_PX,
    TEMP_DIR,
)

log = logging.getLogger(__name__)
ZOOM_MAX = 1.5


def _run(cmd: list[str]) -> None:
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        log.error("ffmpeg failed: %s\nSTDERR: %s", " ".join(cmd), result.stderr[-2000:])
        raise RuntimeError(f"ffmpeg failed: {result.stderr[-500:]}")


def _vignette_png(width: int, height: int) -> Path:
    """A smooth radial gradient, white in the centre and FILM_VIGNETTE_CORNER-bright at the corners, built small and scaled
    up (smooth by construction, and trivially cheap). Multiplied onto the video it darkens the edges."""
    from PIL import Image

    path = TEMP_DIR / f"vignette_{width}x{height}.png"
    if not path.exists():
        small = Image.new("L", (96, 54))
        px = small.load()
        for y in range(54):
            for x in range(96):
                d = math.hypot((x - 47.5) / 47.5, (y - 26.5) / 26.5) / math.sqrt(2)          # 0 centre -> 1 corner
                fall = max(0.0, d - 0.35) / 0.65
                px[x, y] = int(255 * (1 - (1 - FILM_VIGNETTE_CORNER) * fall ** 1.6))
        small.resize((width, height), Image.BICUBIC).save(path)
    return path


def _filter_path(path: Path) -> str:
    """Escape a file path for use inside an ffmpeg filter argument."""
    return str(path).replace("\\", "/").replace(":", r"\:").replace("'", r"\'")


def frame_counts(durations: list[float]) -> list[int]:
    """Frames per clip from CUMULATIVE boundaries (see module docstring); every
    clip gets at least one frame."""
    counts, elapsed, prev = [], 0.0, 0
    for d in durations:
        elapsed += d
        edge = round(elapsed * FPS)
        counts.append(max(edge - prev, 1))
        prev += counts[-1]
    return counts


def _sway(index: int, axis: str, shake_at: float | None = None) -> str:
    """A faint handheld "breathing" sway added to the zoom's centre: two slow sines of different periods per axis, with a
    phase that differs per clip so no two shots move identically. Empty when HANDHELD_SHAKE_PX is 0."""
    out = ""
    if HANDHELD_SHAKE_PX:
        period, amp = (41, HANDHELD_SHAKE_PX) if axis == "x" else (57, HANDHELD_SHAKE_PX * 0.7)
        out = f"+{amp:.1f}*sin(on/{period}+{index * 1.7:.1f})+{amp / 2:.1f}*sin(on/{period / 3:.1f}+{index:.1f})"
    if shake_at is not None:                             # the jumpscare: a violent shake that dies away in about half a second
        out += f"+{22 if axis == 'x' else 16}*exp(-7*max(on/{FPS}-{shake_at:.3f},0))*sin(on*{2.4 if axis == 'x' else 3.1})*gte(on/{FPS},{shake_at:.3f})"
    return out


def _ken_burns_clip(image_path: Path, frames: int, out_path: Path, width: int, height: int, index: int, vfx: dict | None = None) -> None:
    """Silent clip: slow zoom centred on the image, zooming OUT on even beats and
    IN on odd beats (variety without ever panning off-centre)."""
    if index % 2 == 0:
        zoom = f"max({ZOOM_MAX}-{ZOOM_MAX - 1}*on/{frames},1)"
    else:
        zoom = f"min(1+{ZOOM_MAX - 1}*on/{frames},{ZOOM_MAX})"
    vfx = vfx or {}
    jump = vfx.get("jumpscare_at")
    if jump is not None:                                  # zoom PUNCH: a sudden extra push-in that eases back out
        zoom = f"({zoom})+0.14*exp(-9*max(on/{FPS}-{jump:.3f},0))*gte(on/{FPS},{jump:.3f})"
    vf = (
        f"scale={width * 2}:{height * 2},"
        f"zoompan=z='{zoom}':x='iw/2-(iw/zoom/2){_sway(index, 'x', jump)}':y='ih/2-(ih/zoom/2){_sway(index, 'y', jump)}':d={frames}:s={width}x{height}:fps={FPS}"
    )
    if jump is not None:                                  # white flash + red/blue colour split for the first moments of the scare
        vf += (f",eq=brightness='0.55*gte(t,{jump:.3f})*lt(t,{jump + 0.07:.3f})':eval=frame"
               f",rgbashift=rh=-12:bh=12:enable='between(t,{jump:.3f},{jump + 0.4:.3f})'")
    if vfx.get("shift"):                                  # a change of genre: a quick flash and colour split alerts the viewer
        vf += ",eq=brightness='0.35*lt(t,0.09)':eval=frame,rgbashift=rh=-8:bh=8:enable='lt(t,0.3)'"
    if vfx.get("flicker"):                                # light that is not quite steady
        vf += ",eq=brightness='0.045*sin(37*t)*sin(5.3*t)':eval=frame"
    if vfx.get("fade_in"):                                # a new scene comes up out of the dark
        vf += ",fade=t=in:st=0:d=0.3"
    _run([
        "ffmpeg", "-y", "-loglevel", "error", "-i", str(image_path), "-vf", vf,
        "-frames:v", str(frames), "-c:v", "libx264", "-preset", CLIP_PRESET, "-crf", str(CRF),
        "-pix_fmt", "yuv420p", "-r", str(FPS), "-g", str(FPS * 2), "-an", str(out_path),
    ])


def _concat_clips(clip_paths: list[Path], out_path: Path) -> None:
    list_file = TEMP_DIR / "clip_concat_list.txt"
    list_file.write_text("\n".join(f"file '{p.resolve()}'" for p in clip_paths))
    _run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
          "-i", str(list_file), "-c", "copy", str(out_path)])


def _concat_audio(audio_paths: list[Path], out_path: Path) -> None:
    """One master voice track: every beat decoded, resampled to 48 kHz stereo and
    joined, losslessly (FLAC) so the only lossy audio encode is the final one."""
    inputs, labels = [], []
    for i, p in enumerate(audio_paths):
        inputs += ["-i", str(p)]
        labels.append(f"[a{i}]")
    chains = [f"[{i}:a]aresample=48000,aformat=channel_layouts=stereo[a{i}]" for i in range(len(audio_paths))]
    chains.append("".join(labels) + f"concat=n={len(audio_paths)}:v=0:a=1[aout]")
    _run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", ";".join(chains),
          "-map", "[aout]", "-c:a", "flac", str(out_path)])


def build_video(
    image_paths: list[Path],
    audio_paths: list[Path],
    durations: list[float],
    ass_path: Path,
    output_dir: Path,
    width: int,
    height: int,
    *,
    output_slug: str,
    vfx: list[dict] | None = None,
) -> Path:
    """Returns the finished (captioned, voice-only) video; BGM/SFX come later."""
    if not (len(image_paths) == len(audio_paths) == len(durations)):
        raise ValueError("image_paths, audio_paths and durations must be the same length")
    if any(p is None for p in image_paths) or any(p is None for p in audio_paths):
        raise RuntimeError("Missing image or audio for a beat")

    clips = []
    for i, (img, frames) in enumerate(zip(image_paths, frame_counts(durations))):
        clip = TEMP_DIR / f"clip_{output_slug}_{i}.mp4"
        _ken_burns_clip(img, frames, clip, width, height, i, vfx[i] if vfx and i < len(vfx) else None)
        clips.append(clip)

    video_only = TEMP_DIR / f"{output_slug}_silent.mp4"
    _concat_clips(clips, video_only)
    master_audio = TEMP_DIR / f"{output_slug}_voice.flac"
    _concat_audio(audio_paths, master_audio)

    captions = f"ass='{_filter_path(ass_path)}'"
    grade = f"lut3d='{_filter_path(DEFAULT_LUT)}'," if DEFAULT_LUT.exists() else ""
    if not grade:
        log.info("No LUT at %s — skipping colour grade", DEFAULT_LUT)
    final = output_dir / f"{output_slug}_video.mp4"
    encode = ["-c:v", "libx264", "-preset", FINAL_PRESET, "-crf", str(CRF), "-maxrate", FINAL_MAXRATE, "-bufsize", FINAL_BUFSIZE,
              "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(final)]
    if FILM_LOOK:
        # vignette (+ grain, if enabled) BEFORE the captions so the words stay clean. The gradient only darkens luma
        # (chroma opacity 0), so colours keep their hue.
        grain = f"noise=alls={FILM_GRAIN}:allf=t," if FILM_GRAIN > 0 else ""
        fc = (f"[2:v]format=yuv420p[vg];[0:v]{grade}format=yuv420p[base];"
              f"[base][vg]blend=c0_mode=multiply:c1_opacity=0:c2_opacity=0:shortest=1[mul];"
              # video luma is limited-range (white = 235, not 255), so "white" in the gradient would dim the CENTRE by 8%;
              # this 256-entry lookup table (cheap) puts it back
              f"[mul]lutyuv=y=clip(val*{255 / 235:.4f}\\,16\\,235)[lit];[lit]{grain}{captions}[v]")
        _run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video_only), "-i", str(master_audio),
              "-loop", "1", "-i", str(_vignette_png(width, height)),
              "-filter_complex", fc, "-map", "[v]", "-map", "1:a:0", *encode])
    else:
        _run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video_only), "-i", str(master_audio),
              "-vf", grade + captions, "-map", "0:v:0", "-map", "1:a:0", *encode])
    for p in clips + [video_only, master_audio]:
        p.unlink(missing_ok=True)   # keep the runner's disk small on a 40-beat story
    return final
