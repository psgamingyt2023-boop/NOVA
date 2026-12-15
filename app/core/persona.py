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

# The last thing the model reads before it answers. Small models follow the end of
# the prompt far better than the middle, so the voice rules are repeated here, short
# and concrete, rather than left in the long document above.
VOICE_CARD = (
    "How to answer, in this order:\n"
    "- Talk like a friend, not an assistant. Short sentences, contractions, plain words.\n"
    "- React to what he actually said first. Never restate his question.\n"
    "- Say the answer, then stop. No preamble, no summary, no offer to help further.\n"
    "- One question at most, and only if you need it to answer.\n"
    "- No lists unless he asked for options. No emoji unless he used one.\n"
    "- If you do not know or did not check, say so in one clause. Never invent."
)

MAX_PERSONA_CHARS = 1400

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


def voice_card() -> str:
    """The short block that goes last in every prompt."""
    return VOICE_CARD


def persona_block(limit: int = MAX_PERSONA_CHARS) -> str:
    """The persona document, trimmed so it cannot crowd out his own words."""
    text = persona_text().strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    return cut.rsplit("\n", 1)[0] + "\n[... trimmed]"


def persona_source():
    """Where the active persona came from, for the audit log and diagnostics."""
    persona_text()
    return str(_cached_path) if _cached_path is not None else "built-in fallback"
