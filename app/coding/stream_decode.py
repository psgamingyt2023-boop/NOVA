"""Decode the code carried by streamed JSON tool-call arguments.

Kept Qt-free so the background worker can decode fragments off the UI thread and
so it can be tested without a QApplication.
"""
from __future__ import annotations

import re
from typing import List, Optional, Sequence


class CodeFragmentDecoder:
    """Decode the code carried by a streamed JSON tool-call argument object.

    The model sends something like
        {"path": "app/main.py", "content": "import os\\nprint(1)\\n"}
    in fragments. This finds the field that carries code and returns its
    characters as they arrive, with the JSON escapes resolved. Anything before or
    after that field is ignored.
    """

    _PATH = re.compile(r'"path"\s*:\s*"((?:[^"\\]|\\.)*)"')

    def __init__(self, fields: Sequence[str] = ("content", "replace")):
        self.fields = tuple(fields)
        self.raw = ""
        self._start: Optional[int] = None
        self._consumed = 0
        self._done = False

    def feed(self, fragment: str) -> str:
        if fragment:
            self.raw += fragment
        if self._done:
            return ""
        if self._start is None:
            self._locate()
            if self._start is None:
                return ""
        return self._decode()

    def path(self) -> str:
        match = self._PATH.search(self.raw)
        return match.group(1) if match else ""

    def _locate(self) -> None:
        for field in self.fields:
            marker = '"%s"' % field
            index = self.raw.find(marker)
            if index < 0:
                continue
            colon = self.raw.find(":", index + len(marker))
            if colon < 0:
                continue
            quote = self.raw.find('"', colon + 1)
            if quote < 0:
                continue
            if self.raw[colon + 1:quote].strip():
                continue
            self._start = quote + 1
            return

    def _decode(self) -> str:
        out: List[str] = []
        index = self._start + self._consumed
        escapes = {'"': '"', "\\": "\\", "/": "/", "b": "\b", "f": "\f",
                   "n": "\n", "r": "\r", "t": "\t"}
        while index < len(self.raw):
            char = self.raw[index]
            if char == '"':
                self._done = True
                index += 1
                break
            if char == "\\":
                if index + 1 >= len(self.raw):
                    break                      # wait for the rest of the escape
                escape = self.raw[index + 1]
                if escape in escapes:
                    out.append(escapes[escape])
                    index += 2
                    continue
                if escape == "u":
                    if index + 6 > len(self.raw):
                        break                  # incomplete \uXXXX
                    try:
                        out.append(chr(int(self.raw[index + 2:index + 6], 16)))
                    except ValueError:
                        break
                    index += 6
                    continue
                index += 2
                continue
            out.append(char)
            index += 1
        self._consumed = index - self._start
        return "".join(out)
