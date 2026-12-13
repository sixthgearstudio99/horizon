"""Builds Reels / TikTok videos automatically from stills, with ffmpeg.

Each scene of a video script is one image (a real product photo from the store, or an
AI image from Kie.ai) shown for a few seconds with a slow push-in, its on-screen text
in the brand font, and a crossfade into the next scene; a music track from the
music/ folder runs underneath (silence if the folder is empty).

Product photos are shown whole on a blurred, darkened copy of themselves (a print is
never cropped); AI images, rendered at 9:16, fill the frame.

The finished MP4 is uploaded to Blotato straight away (POST /v2/media accepts a
base64 data URI up to 15 MB), which gives it the public URL that Airtable and the
publishing stage need. No other hosting is required.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import shutil
import subprocess
import tempfile
import textwrap
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import ConfigError, Settings
from .net import session

log = logging.getLogger(__name__)

AUDIO_TYPES = (".mp3", ".m4a", ".aac", ".wav")


@dataclass
class Shot:
    image: Path            # local image file
    seconds: float
    text: str = ""
    fit: str = "cover"     # "cover" (fill the frame) | "contain" (whole image on a blurred background)


def cfg(settings: Settings) -> dict[str, Any]:
    return settings.section("video")


def enabled(settings: Settings) -> bool:
    return bool(cfg(settings).get("enabled", True))


def auto_formats(settings: Settings) -> set[str]:
    return set(cfg(settings).get("auto_formats", ["instagram_reel", "tiktok_video", "youtube_short"]))


def ffmpeg_path() -> str:
    path = shutil.which("ffmpeg")
    if not path:
        raise ConfigError("ffmpeg is not installed (needed to build videos). On GitHub Actions the workflow "
                          "installs it; elsewhere install it (e.g. apt-get install ffmpeg) or set "
                          "[video] enabled = false to film videos yourself.")
    return path


def font_path(settings: Settings) -> Path:
    path = settings.path(cfg(settings).get("font", "assets/fonts/ArchivoBlack-Regular.ttf"))
    if not path.exists():
        raise ConfigError(f"Video font not found: {path}")
    return path


def pick_music(settings: Settings, seed: str) -> Path | None:
    """A track from the music folder, chosen by the record id (so a re-render keeps the same one)."""
    folder = settings.path(cfg(settings).get("music_dir", "music"))
    tracks = sorted(p for p in folder.glob("*") if p.suffix.lower() in AUDIO_TYPES) if folder.exists() else []
    if not tracks:
        return None
    return tracks[int(hashlib.sha1(seed.encode()).hexdigest(), 16) % len(tracks)]


def download(url: str, dest: Path) -> Path:
    if url.startswith("file://") or Path(url).exists():
        src = Path(url.removeprefix("file://"))
        shutil.copyfile(src, dest)
        return dest
    resp = session().get(url, timeout=120)
    resp.raise_for_status()
    dest.write_bytes(resp.content)
    return dest


def wrap(text: str, width: int) -> list[str]:
    text = " ".join((text or "").split()).upper()
    return textwrap.wrap(text, width=width)[:4] if text else []


def _esc(path: Path) -> str:
    """Path inside an ffmpeg filter argument."""
    return str(path).replace("\\", "/").replace(":", r"\:").replace("'", r"\'")


def scene_filter(n: int, shot: Shot, settings: Settings, workdir: Path, font: Path) -> str:
    c = cfg(settings)
    w, h, fps = int(c.get("width", 1080)), int(c.get("height", 1920)), int(c.get("fps", 30))
    frames = max(1, round(shot.seconds * fps))
    zoom = float(c.get("zoom", 0.08))
    # Work at 1.5x so the slow zoom doesn't judder, then zoompan back down to the output size.
    W, H = int(w * 1.5) // 2 * 2, int(h * 1.5) // 2 * 2
    if shot.fit == "contain":
        base = (f"[{n}:v]split[bg{n}][fg{n}];"
                f"[bg{n}]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=40:2,"
                f"eq=brightness=-0.18[bgb{n}];"
                f"[fg{n}]scale={int(W * 0.88)}:{int(H * 0.6)}:force_original_aspect_ratio=decrease[fgs{n}];"
                f"[bgb{n}][fgs{n}]overlay=(W-w)/2:(H-h)/2+{int(H * 0.13)}")
    else:
        base = f"[{n}:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}"
    step = zoom / frames
    chain = (f"{base},setsar=1,zoompan=z='min(zoom+{step:.6f},{1 + zoom})':"
             f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={w}x{h}:fps={fps}")
    # On-screen text: one centred drawtext per line, in the brand font, in the upper safe zone.
    size = int(c.get("font_size", 74))
    lines = wrap(shot.text, int(c.get("chars_per_line", 16)))
    top = int(h * float(c.get("text_top", 0.14)))
    for i, line in enumerate(lines):
        tf = workdir / f"text-{n}-{i}.txt"
        tf.write_text(line, encoding="utf-8")
        chain += (f",drawtext=fontfile='{_esc(font)}':textfile='{_esc(tf)}':fontsize={size}:"
                  f"fontcolor={c.get('text_colour', '0xF5F3EF')}:box=1:"
                  f"boxcolor={c.get('text_box_colour', '0x0E0E0E@0.82')}:boxborderw=18:"
                  f"x=(w-text_w)/2:y={top + i * int(size * 1.45)}")
    if lines and c.get("accent_bar", True):  # racing-red underline under the text block
        y = top + len(lines) * int(size * 1.45) + 6
        chain += f",drawbox=x=(iw-160)/2:y={y}:w=160:h=10:color={c.get('accent_colour', '0xE10600')}:t=fill"
    return chain + f",format=yuv420p[v{n}]"


def build(shots: list[Shot], out: Path, settings: Settings, *, seed: str = "",
          max_mb: float | None = None) -> Path:
    """Render the shots to an MP4 at `out`."""
    if not shots:
        raise ValueError("No scenes to build a video from")
    c = cfg(settings)
    ffmpeg, font = ffmpeg_path(), font_path(settings)
    fade = float(c.get("transition_seconds", 0.4))
    workdir = out.parent
    parts = [scene_filter(n, s, settings, workdir, font) for n, s in enumerate(shots)]

    # Crossfade the scenes together.
    label, elapsed = "v0", shots[0].seconds
    for n in range(1, len(shots)):
        offset = elapsed - fade
        parts.append(f"[{label}][v{n}]xfade=transition=fade:duration={fade}:offset={offset:.3f}[x{n}]")
        label, elapsed = f"x{n}", offset + shots[n].seconds
    total = elapsed

    inputs: list[str] = []
    for s in shots:
        inputs += ["-i", str(s.image)]
    music = pick_music(settings, seed)
    a = len(shots)
    if music:
        inputs += ["-stream_loop", "-1", "-i", str(music)]
        vol = float(c.get("music_volume", 0.8))
        parts.append(f"[{a}:a]atrim=0:{total:.3f},asetpts=PTS-STARTPTS,volume={vol},"
                     f"afade=t=in:d=0.5,afade=t=out:st={max(total - 1.5, 0):.3f}:d=1.5[aout]")
    else:
        inputs += ["-f", "lavfi", "-t", f"{total:.3f}", "-i", "anullsrc=r=44100:cl=stereo"]
        parts.append(f"[{a}:a]anull[aout]")
    script = workdir / "filters.txt"
    script.write_text(";\n".join(parts), encoding="utf-8")

    def encode(crf: int, maxrate: str) -> None:
        cmd = [ffmpeg, "-y", "-loglevel", "error", *inputs, "-filter_complex_script", str(script),
               "-map", f"[{label}]", "-map", "[aout]", "-t", f"{total:.3f}",
               "-c:v", "libx264", "-preset", str(c.get("preset", "veryfast")), "-crf", str(crf),
               "-maxrate", maxrate, "-bufsize", "8M", "-pix_fmt", "yuv420p", "-r", str(c.get("fps", 30)),
               "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(out)]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=float(c.get("render_timeout", 600)))
        if proc.returncode != 0:
            raise RuntimeError(f"ffmpeg failed: {proc.stderr.strip()[-800:]}")

    encode(int(c.get("crf", 23)), str(c.get("max_bitrate", "3M")))
    # Upload limits: Blotato 15 MB, Airtable 5 MB. Re-encode smaller (twice at most) to fit.
    limit = float(max_mb or c.get("max_mb", 14)) * 1024 * 1024
    for crf, rate in ((28, "1800k"), (32, "1000k")):
        if out.stat().st_size <= limit:
            break
        log.info("Video is %.1f MB; re-encoding smaller", out.stat().st_size / 1e6)
        encode(crf, rate)
    if out.stat().st_size > limit:
        raise RuntimeError(f"Video is {out.stat().st_size / 1e6:.1f} MB, over the {limit / 1e6:.1f} MB upload "
                           "limit; use fewer or shorter scenes")
    log.info("Built %s: %d scenes, %.1fs, %.1f MB, music: %s", out.name, len(shots), total,
             out.stat().st_size / 1e6, music.name if music else "none")
    return out


def data_uri(path: Path, mime: str = "video/mp4") -> str:
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode()}"


def scene_seconds(scenes: list[dict[str, Any]], target: float) -> list[float]:
    """Each scene's length: Claude's `seconds` where given, scaled so the video lands near the target."""
    raw = [max(1.5, float(s.get("seconds") or 0) or 3.0) for s in scenes]
    total = sum(raw)
    if target and total and abs(total - target) / target > 0.25:
        raw = [r * target / total for r in raw]
    return [round(min(max(r, 1.5), 8.0), 2) for r in raw]


def tempdir() -> tempfile.TemporaryDirectory:
    return tempfile.TemporaryDirectory(prefix="reel-")
