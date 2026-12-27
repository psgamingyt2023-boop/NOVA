# NOVA: written for this fork by Poorav Solanki, 27 December 2026.
"""Say which Windows subsystem a built .exe asks for.

2 is GUI - Windows creates no console window for it, whatever it is launched from.
3 is console - a black window, which is exactly what he must never see again.

Run by the Windows build so "no console window" is evidence, not a claim.
"""

from __future__ import annotations

import struct
import sys

GUI = 2


def subsystem(path: str) -> int:
    with open(path, "rb") as fh:
        data = fh.read(4096)
        pe = struct.unpack_from("<I", data, 0x3C)[0]
        fh.seek(pe + 0x5C)
        return struct.unpack("<H", fh.read(2))[0]


def main(argv: list[str]) -> int:
    failed = 0
    for path in argv[1:]:
        try:
            value = subsystem(path)
        except Exception as exc:  # noqa: BLE001 - the reason is the point
            print(f"cannot read {path}: {exc}")
            failed = 1
            continue
        kind = "GUI (no console window)" if value == GUI else "console (a window would appear)"
        print(f"{path}: subsystem {value} - {kind}")
        if value != GUI:
            print(f"::error::{path} is a console program")
            failed = 1
    return failed


if __name__ == "__main__":
    sys.exit(main(sys.argv))
