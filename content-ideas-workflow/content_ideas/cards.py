"""Brand "type cards": free text slides rendered locally with ffmpeg.

Used instead of an AI image when [media] ai_images = false (and a slide has no product
photo): the site's warm off-white background, a bold uppercase headline in the brand
font (Archivo Black), a racing-red rule, the slide's supporting line and the brand
name. Carousels then mix real product photos with on-brand text slides, at no cost.
"""

from __future__ import annotations

import subprocess
import textwrap
from pathlib import Path

from .config import Settings
from .video import _esc, ffmpeg_path, font_path, wrap

RATIOS = {"4:5": (1080, 1350), "9:16": (1080, 1920), "1:1": (1080, 1080), "16:9": (1920, 1080)}


def render(headline: str, body: str, out: Path, settings: Settings, aspect_ratio: str = "4:5") -> Path:
    cfg = settings.section("cards")
    w, h = RATIOS.get(aspect_ratio, RATIOS["4:5"])
    font = font_path(settings)
    bg, fg, accent = (cfg.get("background", "0xF5F3EF"), cfg.get("text_colour", "0x0E0E0E"),
                      cfg.get("accent_colour", "0xE10600"))
    size = int(cfg.get("headline_size", 104) * w / 1080)
    lines = wrap(headline, int(cfg.get("chars_per_line", 13))) or [" "]
    body_lines = textwrap.wrap(" ".join((body or "").split()), width=30)[:3]
    line_h = int(size * 1.12)
    block = len(lines) * line_h
    top = int(h * 0.42) - block // 2
    workdir = out.parent
    filters = []

    def text(value: str, key: str, fontsize: int, colour: str, x: str, y: int) -> str:
        tf = workdir / f"{out.stem}-{key}.txt"
        tf.write_text(value, encoding="utf-8")
        return (f"drawtext=fontfile='{_esc(font)}':textfile='{_esc(tf)}':fontsize={fontsize}:"
                f"fontcolor={colour}:x={x}:y={y}")

    margin = int(w * 0.08)
    for i, line in enumerate(lines):
        filters.append(text(line, f"h{i}", size, fg, str(margin), top + i * line_h))
    rule_y = top + block + int(size * 0.25)
    filters.append(f"drawbox=x={margin}:y={rule_y}:w={int(w * 0.18)}:h={max(8, w // 120)}:color={accent}:t=fill")
    body_size = int(size * 0.36)
    for i, line in enumerate(body_lines):
        filters.append(text(line, f"b{i}", body_size, fg, str(margin), rule_y + int(size * 0.6) + i * int(body_size * 1.4)))
    brand = settings.business.get("name", "").upper()
    if brand and cfg.get("show_brand", True):
        filters.append(text(brand, "brand", int(size * 0.26), accent, str(margin), h - margin - int(size * 0.26)))
    cmd = [ffmpeg_path(), "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"color=c={bg}:s={w}x{h}",
           "-vf", ",".join(filters), "-frames:v", "1", str(out)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(f"card render failed: {proc.stderr.strip()[-500:]}")
    return out
