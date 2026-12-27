# NOVA: changed from Open Ultron by Poorav Solanki, 27 December 2026.
"""NOVA's windowed entry point: the tray icon, the orb and the voice.

This is the file the installed NOVA runs when he double-clicks it. It is the same
program Ultron runs on his machine (ultron.ultron_desktop), frozen without a
console window, so what he sees is the app he already likes: a tray icon and the
orb, with the window served by NOVA's own server.

Nothing here may print to a console: a windowed build has none, and writing to a
closed stdout is what turns a small problem into a crash with no message.
"""

from __future__ import annotations

import sys


def main() -> int:
    from ultron import ultron_desktop

    if "--check" in sys.argv:  # what the build asks it before shipping it
        return ultron_desktop.checks()

    try:
        ultron_desktop.main()
    except SystemExit as exc:  # a clean Quit from the tray
        return int(exc.code or 0)
    except Exception:  # no console to show it on: the log has it
        import logging

        logging.getLogger("nova.desktop").exception("NOVA's desktop app stopped")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
