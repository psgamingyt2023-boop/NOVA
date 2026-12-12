"""Load NOVA's voice and personality from docs/persona.md.

The persona is a document, not a string buried in code: it can be edited later
without touching Python, and one loader means the chat path, the voice path and
the coding path all read the same text. If the file is missing, the bundled
fallback is used so NOVA still speaks, but the loader reports which path it
searched so the difference is visible instead of silent.
"""
import os
import sys
from pathlib import Path

FALLBACK = (
    "You are NOVA, the friend who happens to live on this Windows PC. Short "
    "sentences, contractions, plain words. Say the answer first and stop. Call "
    "him sir, lightly. Hinglish when he speaks Hinglish. Never claim you did "
    "something you did not verify."
)

_cached_text = None
_cached_path = None


def persona_candidates():
    """Every place the persona file may live, most specific first."""
    candidates = []
    override = os.getenv("NOVA_PERSONA_PATH", "").strip()
    if override:
        candidates.append(Path(override))
    bundle = getattr(sys, "_MEIPASS", "")
    if bundle:
        candidates.append(Path(bundle) / "docs" / "persona.md")
    here = Path(__file__).resolve()
    candidates.append(here.parents[2] / "docs" / "persona.md")
    candidates.append(Path.cwd() / "docs" / "persona.md")
    return candidates


def persona_path():
    """The persona file actually used, or None when only the fallback exists."""
    for candidate in persona_candidates():
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def persona_text():
    """The persona document, cached after the first successful read."""
    global _cached_text, _cached_path
    if _cached_text:
        return _cached_text
    path = persona_path()
    if path is not None:
        try:
            text = path.read_text(encoding="utf-8").strip()
        except OSError:
            text = ""
        if text:
            _cached_text = text
            _cached_path = path
            return text
    _cached_text = FALLBACK
    _cached_path = None
    return FALLBACK


def persona_source():
    """Where the active persona came from, for the audit log and diagnostics."""
    persona_text()
    return str(_cached_path) if _cached_path is not None else "built-in fallback"
