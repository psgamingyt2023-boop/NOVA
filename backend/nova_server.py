# NOVA: new in the fork from Open Ultron by Poorav Solanki, 26 December 2026.
"""Entry point for the frozen backend that NOVA's installer carries.

It is the same CLI the app runs with `uv run ultron serve`, frozen so that a machine
with no Python, no uv and no git can still run the backend this release was built and
tested with.

`--self-check` is for the build: it asks the frozen binary whether the pieces NOVA
actually needs are inside it, so a package that would fail on his machine fails here
instead.
"""

from __future__ import annotations

import sys

# What the packaged app must be able to do, and why each one matters.
_REQUIRED = {
    "uiautomation": "finding and clicking controls in Windows apps",
    "comtypes": "the Windows automation layer underneath it",
    "mss": "reading the screen",
    "scipy": "the voice's filters",
    "edge_tts": "speaking",
    "faster_whisper": "hearing him",
    "fastapi": "serving the app",
    "uvicorn": "serving the app",
}
_OPTIONAL = {
    "playwright": "driving a browser directly",
    "sounddevice": "the microphone",
    "soundfile": "reading recorded audio",
    "icalendar": "the calendar feed",
}


def self_check() -> int:
    import importlib
    import importlib.util

    missing = []
    for name, why in _REQUIRED.items():
        # Import it, do not just look for it: a module can be present and still
        # fail to import because something it needs was left out of the package.
        found, because = True, ""
        try:
            importlib.import_module(name)
        except Exception as exc:  # noqa: BLE001 - the reason is the point
            found, because = False, f" ({type(exc).__name__}: {exc})"
        print(f"{'ok  ' if found else 'MISS'} {name} - {why}{because}")
        if not found:
            missing.append(name)
    # The screen reader runs a PowerShell script that must travel beside the module:
    # without it NOVA can still click by name but cannot read what is written on screen.
    try:
        from pathlib import Path

        from ultron.server import screen_text

        script = Path(screen_text._SCRIPT)  # noqa: SLF001 - the module's own path
        found = script.is_file()
        print(f"{'ok  ' if found else 'MISS'} ocr.ps1 - reading words off the screen")
        if not found:
            missing.append(f"ocr.ps1 ({script})")
    except Exception as exc:  # noqa: BLE001 - a check must not crash the check
        print(f"MISS ocr.ps1 - reading words off the screen ({exc})")
        missing.append("ocr.ps1")

    for name, why in _OPTIONAL.items():
        found = importlib.util.find_spec(name) is not None
        print(f"{'ok  ' if found else 'none'} {name} (optional) - {why}")
    if missing:
        print(f"MISSING REQUIRED: {', '.join(missing)}")
        return 1
    print("self-check: every required piece is in this build")
    return 0


def main() -> int:
    if "--self-check" in sys.argv[1:]:
        return self_check()
    from ultron.cli import main as cli

    # ultron.cli.main() is the console-script entry point: it reads sys.argv itself,
    # so the arguments the app passes ("serve --port 8000") arrive unchanged.
    cli()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
