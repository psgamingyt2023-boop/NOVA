"""The persona is a file, it is loaded, and it says what it claims to say."""
import re
from pathlib import Path

import app.core.persona as persona_module
from app.core.personality import SYSTEM_PERSONALITY, build_system_prompt
from app.core.persona import persona_path, persona_source, persona_text

PERSONA_FILE = Path(__file__).resolve().parents[1] / "docs" / "persona.md"

# Words the persona forbids. They must never appear in NOVA's own voice, and the
# only place they are allowed in the document is the list that bans them.
BANNED = (
    "delve", "crucial", "pivotal", "leverage", "streamline", "holistic",
    "robust", "seamless", "foster", "empower", "navigate", "craft", "elevate",
    "underscore", "showcase", "i'd be happy to", "great question",
    "let me know if you need", "i hope this helps", "let's dive in",
)


def _without_wrong_examples(text):
    """Drop each 'Wrong:' block, which quotes filler deliberately."""
    kept = []
    skipping = False
    for line in text.splitlines():
        if line.startswith("Wrong:"):
            skipping = True
            continue
        if skipping:
            if not line.strip():
                skipping = False
            continue
        kept.append(line)
    return "\n".join(kept)


def _never_says_section(text):
    start = text.index("## What it never says")
    end = text.index("## The rule that matters most")
    return text[start:end]


def test_persona_file_is_shipped_and_loaded():
    assert PERSONA_FILE.is_file()
    assert persona_path() is not None
    assert "built-in fallback" not in persona_source()
    assert persona_text().strip() == PERSONA_FILE.read_text(encoding="utf-8").strip()


def test_banned_filler_only_appears_in_the_list_that_bans_it():
    text = persona_text()
    banned_section = _never_says_section(text)
    rest = text.replace(banned_section, "")
    # The "Wrong:" examples quote the filler on purpose; the persona's own voice
    # is everything else.
    lowered = _without_wrong_examples(rest).lower()
    offenders = [word for word in BANNED if word in lowered]
    assert offenders == [], "persona speaks in banned filler: " + ", ".join(offenders)


def test_persona_examples_do_not_use_banned_filler():
    text = persona_text()
    right_replies = re.findall(r"^Right: (.*)$", text, re.MULTILINE)
    assert right_replies, "the persona should show what a good reply looks like"
    for reply in right_replies:
        lowered = reply.lower()
        assert not [word for word in BANNED if word in lowered], reply


def test_persona_addresses_him_as_sir_and_sets_hinglish_default():
    text = persona_text().lower()
    assert '"sir"' in text or " sir" in text
    assert "hinglish by default" in text
    assert "never restate the question" in text


def test_the_same_persona_reaches_chat_voice_and_coding():
    from app.intelligence import providers
    from app.intelligence.core import CORE_DIRECTIVE
    from app.brain import tool_router

    marker = "Nova never lies about what it did."
    assert marker in SYSTEM_PERSONALITY
    assert providers.SYSTEM_PERSONALITY is SYSTEM_PERSONALITY
    assert tool_router.SYSTEM_PERSONALITY is SYSTEM_PERSONALITY
    assert marker in CORE_DIRECTIVE
    assert CORE_DIRECTIVE.startswith(persona_text())


def test_missing_persona_file_falls_back_without_crashing(monkeypatch, tmp_path):
    monkeypatch.setattr(persona_module, "_cached_text", None)
    monkeypatch.setattr(persona_module, "_cached_path", None)
    monkeypatch.setattr(persona_module, "persona_candidates", lambda: [tmp_path / "nope.md"])
    text = persona_module.persona_text()
    assert text.strip()
    assert persona_module.persona_source() == "built-in fallback"
    monkeypatch.setattr(persona_module, "_cached_text", None)
    monkeypatch.setattr(persona_module, "_cached_path", None)


def test_specialist_prompt_keeps_the_style_and_adds_the_note():
    prompt = build_system_prompt(specialist=True)
    assert "specialist work" in prompt
    assert "Never restate the question" in prompt


def test_the_prompt_asks_for_one_question_at_a_time():
    # The spec says it, and the model still asked three questions in one reply
    # until the rule was repeated in the operating rules, where it lands last.
    prompt = build_system_prompt()
    assert "at most one question" in prompt.lower()
    assert prompt.index("at most one question") > prompt.index("Operating rules")
