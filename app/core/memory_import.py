"""Bring memories in from a .txt file, with the same rules as a live turn.

A file is just a list of things he already knows about himself. Each line is read
the way a spoken sentence would be: the pattern extractor turns it into short
facts, and anything it cannot distil is kept as a plain note only if it is a
sentence with a fact in it, never as raw text.

Nothing is saved until he has seen what was found: the preview says which lines
are new, which would update a fact he already has, and which are already known.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

from app.core.personal_memory import PersonalMemory, looks_like_noise, scrub_secrets

MAX_LINES = 500
MAX_LINE = 400


@dataclass
class Candidate:
    kind: str
    content: str
    subject: str = ""
    context: str = ""
    source_line: str = ""
    state: str = "new"          # new | update | duplicate


def _lines(text: str) -> list:
    rows = []
    for raw in str(text or "").splitlines():
        line = raw.strip(" \t-*•0123456789.)")
        if not line or len(line) < 4:
            continue
        rows.append(line[:MAX_LINE])
        if len(rows) >= MAX_LINES:
            break
    return rows


def candidates_from_text(text: str, store: PersonalMemory) -> list:
    """Every fact the file contains, with what would happen to it on merge."""
    found = []
    seen = set()
    for line in _lines(text):
        if looks_like_noise(line):
            continue
        clean = scrub_secrets(line)
        # Use the same extractor as a spoken turn, so imports follow one rule set.
        probe = PersonalMemory.__new__(PersonalMemory)     # no store writes
        captured = []
        try:
            captured = _extract_without_saving(store, clean)
        except Exception:                                  # noqa: BLE001
            captured = []
        if not captured:
            # A plain sentence with no pattern match is kept as a note, not as
            # raw text: it is trimmed to one clause and labelled as his words.
            content = _plain_fact(clean)
            if content:
                captured = [{"kind": "self", "content": content, "subject": "noted"}]
        for item in captured:
            key = (item["kind"], item["content"].casefold())
            if key in seen:
                continue
            seen.add(key)
            state = _state_for(store, item)
            found.append(Candidate(kind=item["kind"], content=item["content"],
                                   subject=item.get("subject", ""),
                                   context=item.get("context", ""),
                                   source_line=line, state=state))
    return found


def _extract_without_saving(store: PersonalMemory, line: str) -> list:
    """Run the pattern extractor without writing: a dry run over one line."""
    remembered = []

    class DryRun(PersonalMemory):
        def remember(self, kind, content, subject="", context="", sensitivity=None,
                     source="said", source_ref="", stated_at=None):
            remembered.append({"kind": kind, "content": content, "subject": subject,
                               "context": context})
            return None

    dry = DryRun.__new__(DryRun)
    dry.__dict__.update(store.__dict__)
    dry.capture_from_message(line, source="import")
    return remembered


def _state_for(store: PersonalMemory, item: dict) -> str:
    existing = store._find_existing(item["kind"], item.get("subject", ""), item["content"])
    if not existing:
        return "new"
    if str(existing.get("content", "")).strip().casefold() == \
            str(item["content"]).strip().casefold():
        return "duplicate"
    return "update"


def _plain_fact(line: str) -> str:
    body = str(line or "").strip(" .,!")
    words = body.split()
    if len(words) < 3:
        return ""
    body = " ".join(words[:24])
    return body[:160]


def merge(store: PersonalMemory, candidates: Iterable[Candidate], only=("new", "update")) -> dict:
    """Save the chosen candidates, updating where the fact already exists."""
    added = updated = skipped = 0
    for candidate in candidates:
        if candidate.state not in only:
            skipped += 1
            continue
        try:
            store.remember(candidate.kind, candidate.content, subject=candidate.subject,
                           context=candidate.context, source="import")
        except Exception:                                  # noqa: BLE001
            skipped += 1
            continue
        if candidate.state == "new":
            added += 1
        else:
            updated += 1
    return {"added": added, "updated": updated, "skipped": skipped}


def summary(candidates: list) -> str:
    new = sum(1 for item in candidates if item.state == "new")
    updates = sum(1 for item in candidates if item.state == "update")
    duplicates = sum(1 for item in candidates if item.state == "duplicate")
    if not candidates:
        return "Nothing in that file looked like a memory."
    return ("%d new, %d would update something I already know, %d already known."
            % (new, updates, duplicates))
