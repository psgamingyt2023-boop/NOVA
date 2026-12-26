"""Finding the thing on screen that a request names, so a click can land on it.

"Click the Save button" is a request about a name, not about a pixel. Turning the
name into a pixel is the whole problem, and the order it is solved in is the same
one the driver already uses:

  1. the accessibility tree  - the app's own published structure, which knows the
                               name and the rectangle of every control it draws.
  2. the text on screen      - Windows' own OCR, for the apps that publish nothing
                               (a canvas, a game, a remote desktop, a PDF viewer).

Coordinates are the answer either way; the difference is whether they came from
the app or from reading the pixels, and every result says which. A miss is an
error with the names that were actually on screen, because a click in the wrong
place is worse than a click that did not happen.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Sequence

from app.external.driver import Element, ElementNotFound, PlatformUnsupported, select_driver

# Below this, a match is a guess. Guessing is what clicks the wrong thing.
MATCH_FLOOR = 0.62

# Control types that can be clicked. A "Text" control is not a button, but it is
# still a place a person can click, so it is kept at a lower weight rather than
# dropped: half of Windows puts a clickable label where a button should be.
INTERACTIVE = {
    "buttoncontrol", "splitbuttoncontrol", "hyperlinkcontrol", "menuitemcontrol",
    "listitemcontrol", "tabitemcontrol", "checkboxcontrol", "radiobuttoncontrol",
    "editcontrol", "comboboxcontrol", "treeitemcontrol", "documentcontrol",
    "datagridcontrol", "panecontrol", "textcontrol",
}
PREFERRED = {
    "buttoncontrol", "splitbuttoncontrol", "hyperlinkcontrol", "menuitemcontrol",
    "tabitemcontrol", "checkboxcontrol", "radiobuttoncontrol", "listitemcontrol",
}

# Words that describe the act rather than the target. "click the save button"
# must not match a control whose whole name happens to be "button".
NOISE = {
    "click", "press", "tap", "the", "a", "an", "button", "btn", "link", "icon",
    "on", "in", "to", "of", "please", "field", "box", "tab", "menu", "option",
    "item", "at", "and", "then",
}


class LocateError(RuntimeError):
    """Nothing on screen answered to that name, and here is what was there."""


@dataclass(frozen=True)
class Located:
    """One thing that can be clicked, and where it is."""
    name: str
    rect: tuple[int, int, int, int]        # left, top, width, height
    control_type: str = ""
    source: str = "accessibility"          # or "text"
    window: str = ""
    score: float = 0.0
    extras: dict[str, Any] = field(default_factory=dict)

    @property
    def centre(self) -> tuple[int, int]:
        left, top, width, height = self.rect
        return int(left + width / 2), int(top + height / 2)

    @property
    def area(self) -> int:
        return max(0, self.rect[2]) * max(0, self.rect[3])

    def label(self) -> str:
        kind = self.control_type.replace("Control", "").lower() or "control"
        if self.source == "text":
            kind = "text on screen"
        return f'{kind} "{self.name}"'

    def describe(self) -> str:
        x, y = self.centre
        return f"{self.label()} at {x}, {y}"


def _norm(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().strip("\"'").lower()


def _significant(text: str) -> list[str]:
    words = [word for word in re.split(r"[^a-z0-9]+", _norm(text)) if word]
    kept = [word for word in words if word not in NOISE]
    return kept or words


def score_match(target: str, name: str) -> float:
    """How well one candidate name answers to the target, from 0 to 1.

    Exact wins, then a name that starts with the words, then a name that contains
    them, then a name that holds every significant word in any order. Nothing else
    scores, because a partial match on a single shared word is how "save" ends up
    clicking "Save a copy to the cloud and close".
    """
    wanted, have = _norm(target), _norm(name)
    if not wanted or not have:
        return 0.0
    if wanted == have:
        return 1.0
    if have.startswith(wanted) or wanted.startswith(have):
        return 0.9
    if wanted in have:
        # Shorter extra text is closer to what was asked for.
        return 0.8 - min(0.15, (len(have) - len(wanted)) / 400.0)
    words = _significant(target)
    if words and all(word in have for word in words):
        return 0.65
    return 0.0


def rank(target: str, candidates: Sequence[Located]) -> list[Located]:
    """Best first. Ties broken by clickability, then by being the smaller target."""
    scored: list[Located] = []
    for candidate in candidates:
        base = score_match(target, candidate.name)
        if base <= 0.0:
            continue
        kind = _norm(candidate.control_type).replace(" ", "")
        bonus = 0.06 if kind in PREFERRED else (-0.04 if kind and kind not in INTERACTIVE else 0.0)
        # A control bigger than the screen is a container, never the target.
        if candidate.area > 2_000_000:
            bonus -= 0.2
        scored.append(
            Located(candidate.name, candidate.rect, candidate.control_type,
                    candidate.source, candidate.window, round(base + bonus, 4)))
    scored.sort(key=lambda item: (-item.score, item.area))
    return scored


def _from_elements(elements: Iterable[Element], window: str) -> list[Located]:
    out: list[Located] = []
    for element in elements:
        rect = tuple(int(part) for part in (element.rect or (0, 0, 0, 0)))
        if len(rect) != 4 or rect[2] <= 0 or rect[3] <= 0:
            continue
        if not str(element.name or "").strip():
            continue
        out.append(Located(str(element.name), rect, str(element.control_type or ""),
                           "accessibility", window or element.window))
    return out


def _tree(driver: Any, window: str) -> list[Located]:
    """Everything the app publishes, or nothing when it publishes nothing."""
    try:
        elements = driver.walk(window=window, limit=400)
    except (PlatformUnsupported, ElementNotFound):
        return []
    except Exception:                                          # noqa: BLE001
        return []
    return _from_elements(elements, window)


def _text(driver: Any, window: str) -> list[Located]:
    """The words on screen and their boxes, read with Windows' own OCR."""
    try:
        from app.intelligence import screen_reader

        png = screen_reader.native_png()
        if not png:
            return []
        boxes = screen_reader.ocr_boxes(png)
    except Exception:                                          # noqa: BLE001
        return []
    return [Located(text, rect, "TextControl", "text", window)
            for text, rect in boxes if str(text or "").strip()]


# Two candidates this close to each other are a coin flip, not a decision.
TIE = 0.02


def _unambiguous(target: str, ranked: Sequence[Located]) -> Located:
    """The winner, or an error when the winner is not the only one.

    A click is not reversible in the way a keystroke is: it lands on one of them.
    So when two controls answer to the same name equally well, NOVA says so and
    stops rather than picking one and being wrong half the time.
    """
    winner = ranked[0]
    rivals = [item for item in ranked[1:]
              if item.score >= winner.score - TIE and item.rect != winner.rect]
    if not rivals:
        return winner
    names = ", ".join(repr(item.name) for item in [winner, *rivals[:3]])
    raise LocateError(
        f'{len(rivals) + 1} things on screen answer to "{target}": {names}. '
        "I will not guess between them.")


def on_screen(window: str = "", driver: Any = None) -> list[Located]:
    """Everything clickable that can be found right now, tree first, text second."""
    driver = driver or select_driver()
    window = window or _foreground(driver)
    found = _tree(driver, window)
    if found:
        return found
    return _text(driver, window)


def _foreground(driver: Any) -> str:
    try:
        return str(driver.foreground_window() or "")
    except Exception:                                          # noqa: BLE001
        return ""


def locate(target: str, window: str = "", driver: Any = None,
           text_fallback: bool = True) -> Located:
    """The one thing on screen that the target names.

    Raises LocateError rather than returning a guess. The message names what was
    actually there, so the next attempt can be right.
    """
    wanted = str(target or "").strip().strip("\"'")
    if not wanted:
        raise LocateError("There is no target to look for.")
    driver = driver or select_driver()
    window = window or _foreground(driver)
    candidates = _tree(driver, window)
    best = rank(wanted, candidates)
    if best and best[0].score >= MATCH_FLOOR:
        return _unambiguous(wanted, best)
    if text_fallback:
        texts = _text(driver, window)
        best_text = rank(wanted, texts)
        if best_text and best_text[0].score >= MATCH_FLOOR:
            return _unambiguous(wanted, best_text)
        candidates = candidates + texts
    seen = [candidate.name for candidate in rank(wanted, candidates)[:6]] or \
           [candidate.name for candidate in candidates[:8]]
    hint = (" I can see: " + ", ".join(repr(name) for name in seen) + ".") if seen else ""
    raise LocateError(f'I could not find "{wanted}" on screen.{hint}')


def visible_names(window: str = "", driver: Any = None, limit: int = 40) -> list[str]:
    """The names NOVA could click right now, for asking instead of guessing."""
    names: list[str] = []
    for candidate in on_screen(window=window, driver=driver):
        if candidate.name not in names and len(candidate.name) <= 60:
            names.append(candidate.name)
        if len(names) >= limit:
            break
    return names


def wait_for(target: str, window: str = "", driver: Any = None,
             tries: int = 6, pause: Callable[[float], None] | None = None) -> Located:
    """Look again a few times: a menu or a page may not be drawn yet."""
    import time

    sleep = pause or time.sleep
    last: Exception | None = None
    for attempt in range(max(1, tries)):
        try:
            return locate(target, window=window, driver=driver)
        except LocateError as error:
            last = error
            if attempt < tries - 1:
                sleep(0.25)
    raise last if last is not None else LocateError(f'I could not find "{target}".')
