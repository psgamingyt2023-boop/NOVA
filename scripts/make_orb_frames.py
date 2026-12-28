"""Render the tray orb's frames from the same canvas the window uses.

The floating orb is a Tk window, so it cannot run the live canvas. This renders the
canvas in headless Chrome instead - one wide sprite sheet per state and voice level,
then slices it - so the small orb is the same art as the big one, not a second drawing
that drifts away from it.

Five level buckets per state, because a tray icon cannot read a live number every
frame: the desktop picks the bucket nearest the microphone level it is hearing.

    python scripts/make_orb_frames.py            # writes src/ultron/widget_orb/*.webp
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "frontend" / "public" / "orb.html"
OUT = ROOT / "src" / "ultron" / "widget_orb"
CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chrome")

STATES = ["idle", "hearing", "thinking", "speaking", "acting", "error"]
LEVELS = [0.0, 0.25, 0.5, 0.75, 1.0]
FRAMES = 12
SIZE = 192  # stored size; the widget draws it at 34 px
LOOP_SECONDS = 1.4


def capture(state: str, level: float, frames: int, size: int) -> Image.Image:
    """One headless screenshot of a whole loop, laid out side by side."""
    if CHROME is None:
        raise SystemExit("no Chrome or Chromium on PATH: cannot render the orb")
    url = (
        f"file://{PAGE}?state={state}&level={level}&size={size}"
        f"&sheet={frames}&loop=1&t=0"
    )
    with tempfile.TemporaryDirectory() as tmp:
        shot = Path(tmp) / "sheet.png"
        subprocess.run(  # noqa: S603 - our own page, no user input
            [
                CHROME,
                "--headless=new",
                "--disable-gpu",
                "--hide-scrollbars",
                "--default-background-color=00000000",
                f"--window-size={size * frames},{size}",
                f"--screenshot={shot}",
                url,
            ],
            check=True,
            capture_output=True,
            timeout=120,
        )
        return Image.open(shot).convert("RGBA").copy()


def build(state: str, level: float) -> Path:
    sheet = capture(state, level, FRAMES, SIZE)
    step = sheet.width // FRAMES
    frames = [sheet.crop((i * step, 0, (i + 1) * step, SIZE)) for i in range(FRAMES)]
    bucket = round(level * 4)
    path = OUT / f"{state}_l{bucket}.webp"
    frames[0].save(
        path,
        save_all=True,
        append_images=frames[1:],
        duration=int(LOOP_SECONDS * 1000 / FRAMES),
        loop=0,
        lossless=True,
        method=6,
    )
    return path


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    written = []
    for state in STATES:
        for level in LEVELS:
            written.append(build(state, level))
    # the plain name stays: anything that asks for a state without a level still works
    for state in STATES:
        shutil.copyfile(OUT / f"{state}_l0.webp", OUT / f"{state}.webp")
    print(f"wrote {len(written)} loops to {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
