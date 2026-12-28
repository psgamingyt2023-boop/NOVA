"""Draw NOVA's floating orb states, one looping WebP per state (PIL only).

His words: the old orb animations are not good enough. So these are not the old ones
recoloured. Each state has motion that means something, drawn at 4x and downsampled so
it stays clean at the 34 px the orb is actually shown at:

  idle      a ring that breathes slowly. Alive, not busy.
  hearing   two rings expanding outward from the core. Attentive.
  thinking  a single arc orbiting with a comet tail. Working on it.
  speaking  five radial bars driven by a voice envelope. Talking.
  acting    a progress arc sweeping round with a bright head. Doing something on the PC.
  error     a broken ring, dim and still. Stopped.

No browser and no Playwright: this runs anywhere PIL does, so the art is reproducible
in the build instead of being a checked-in mystery.

    python scripts/make_orb_states.py            # writes src/ultron/widget_orb/*.webp
    python scripts/make_orb_states.py --sheet    # also writes a contact sheet PNG
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parents[1] / "src" / "ultron" / "widget_orb"
STORE = 192  # stored size; drawn at 34 px, so 192 is plenty for any DPI
SS = 4  # supersample factor
RED = (255, 40, 30)
AMBER = (255, 150, 30)
MAGENTA = (180, 0, 200)

STATES = {
    # name: (frames, seconds per frame, accent)
    "idle": (24, 0.13, RED),
    "hearing": (24, 0.065, RED),
    "thinking": (28, 0.05, AMBER),
    "speaking": (24, 0.05, RED),
    "acting": (32, 0.06, AMBER),
    "error": (12, 0.30, MAGENTA),
}


def _canvas() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGBA", (STORE * SS, STORE * SS), (0, 0, 0, 0))
    return img, ImageDraw.Draw(img)


def _ring(draw: ImageDraw.ImageDraw, r: float, colour, width: float, alpha: float) -> None:
    c = STORE * SS / 2
    draw.ellipse(
        (c - r, c - r, c + r, c + r),
        outline=colour + (int(255 * max(0.0, min(1.0, alpha))),),
        width=max(1, int(width)),
    )


def _core(draw: ImageDraw.ImageDraw, r: float, colour, alpha: float) -> None:
    c = STORE * SS / 2
    draw.ellipse(
        (c - r, c - r, c + r, c + r),
        fill=colour + (int(255 * max(0.0, min(1.0, alpha))),),
    )


def _frame(state: str, i: int, n: int) -> Image.Image:
    """One frame of one state. t runs 0..1 across the loop, so every loop is seamless."""
    t = i / n
    img, d = _canvas()
    accent = STATES[state][2]
    c = STORE * SS / 2
    base = STORE * SS * 0.30  # the ring's resting radius

    if state == "idle":
        breath = 0.5 - 0.5 * math.cos(2 * math.pi * t)  # 0 -> 1 -> 0
        _ring(d, base * (0.96 + 0.05 * breath), accent, SS * 2.2, 0.45 + 0.30 * breath)
        _core(d, base * 0.34 * (0.9 + 0.1 * breath), accent, 0.85 + 0.15 * breath)

    elif state == "hearing":
        for k in (0.0, 0.5):  # two rings, half a loop apart
            phase = (t + k) % 1.0
            _ring(d, base * (0.70 + 0.75 * phase), accent, SS * 2.6, 0.85 * (1 - phase) ** 0.8)
        _core(d, base * 0.34 * (0.92 + 0.08 * math.sin(2 * math.pi * t * 2)), accent, 0.95)

    elif state == "thinking":
        _ring(d, base, accent, SS * 1.6, 0.22)  # the quiet track
        head = 2 * math.pi * t - math.pi / 2
        for k in range(16):  # a comet tail: the arc, brightest at its head
            a = head - k * 0.05
            alpha = min(1.0, 1.35 * (1 - k / 16) ** 1.2)
            d.arc(
                (c - base, c - base, c + base, c + base),
                math.degrees(a) - 2.2,
                math.degrees(a) + 2.2,
                fill=accent + (int(255 * alpha),),
                width=SS * 3,
            )
        _core(d, base * 0.34, accent, 0.55 + 0.25 * math.sin(2 * math.pi * t))

    elif state == "speaking":
        _ring(d, base, accent, SS * 1.0, 0.14)
        for k in range(5):
            a = -math.pi / 2 + k * (2 * math.pi / 5)
            env = 0.55 + 0.45 * math.sin(2 * math.pi * (t * 2 + k * 0.13))
            r0, r1 = base * 0.72, base * (1.02 + 0.30 * env)
            d.line(
                (
                    c + r0 * math.cos(a),
                    c + r0 * math.sin(a),
                    c + r1 * math.cos(a),
                    c + r1 * math.sin(a),
                ),
                fill=accent + (int(255 * (0.55 + 0.45 * env)),),
                width=SS * 3,
            )
        _core(d, base * 0.30 * (0.85 + 0.15 * math.sin(2 * math.pi * t * 2)), accent, 0.9)

    elif state == "acting":
        _ring(d, base, accent, SS * 2.0, 0.28)  # the track
        sweep = 2 * math.pi * t
        start = -math.pi / 2
        d.arc(
            (c - base, c - base, c + base, c + base),
            math.degrees(start),
            math.degrees(start + sweep),
            fill=accent + (235,),
            width=SS * 3,
        )
        hx = c + base * math.cos(start + sweep)
        hy = c + base * math.sin(start + sweep)
        d.ellipse(
            (hx - SS * 4, hy - SS * 4, hx + SS * 4, hy + SS * 4),
            fill=(255, 248, 238, 250),
        )
        _core(d, base * 0.30, accent, 0.75)

    else:  # error: broken ring, dim, barely moving
        fade = 0.55 + 0.15 * math.sin(2 * math.pi * t)
        for a0, a1 in ((-60, 40), (70, 165), (195, 285)):
            d.arc(
                (c - base, c - base, c + base, c + base),
                a0,
                a1,
                fill=accent + (int(255 * fade),),
                width=SS * 2,
            )
        _core(d, base * 0.22, accent, 0.55 * fade)

    return img.resize((STORE, STORE), Image.LANCZOS)


def build(state: str) -> Image.Image:
    n, seconds, _ = STATES[state]
    frames = [_frame(state, i, n) for i in range(n)]
    path = OUT / f"{state}.webp"
    frames[0].save(
        path,
        save_all=True,
        append_images=frames[1:],
        duration=int(seconds * 1000),
        loop=0,
        lossless=True,
        method=6,
    )
    return frames[0]


def sheet(images: dict[str, Image.Image]) -> Path:
    """One PNG with every state, on a dark card: the evidence for the report."""
    pad, label_h = 16, 22
    cols = len(images)
    w = cols * (STORE + pad) + pad
    h = STORE + pad * 2 + label_h
    out = Image.new("RGBA", (w, h), (22, 22, 24, 255))
    d = ImageDraw.Draw(out)
    for i, (name, img) in enumerate(images.items()):
        x = pad + i * (STORE + pad)
        out.alpha_composite(img, (x, pad))
        d.text((x, pad + STORE + 4), name, fill=(200, 200, 205, 255))
    path = OUT.parent / "orb_states.png"
    out.save(path)
    return path


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    firsts = {name: build(name) for name in STATES}
    print("wrote", ", ".join(f"{n}.webp" for n in STATES), "to", OUT)
    if "--sheet" in sys.argv:
        print("contact sheet:", sheet(firsts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
