"""The second pass over a turn, only when it is worth it.

The pattern layer catches the obvious facts on every turn for free. This is the
better read for a turn that clearly contains something personal and that the
patterns missed: one small model call, strict JSON out, and nothing stored unless
it is a fact that will still be true next week.

It never runs on every turn, never runs on noise, and never sees a secret: the
text is scrubbed before it leaves and every returned fact is scrubbed again
before it is stored.
"""
import json
import logging
import re
import threading

from app.core.personal_memory import (
    KINDS, looks_like_noise, looks_personal, scrub_secrets,
)

log = logging.getLogger("NOVA.memory.extract")

PROMPT = """Read one message from the person using this app and return only facts
that will still be true or still matter in a week.

Rules:
- Only what he states about himself, his people, his places, his commitments, or
  how he says he is doing.
- Never infer a mood, a relationship or a fact from tone.
- Ignore questions, greetings, requests and small talk.
- No secrets, no keys, no numbers that look like cards or codes.

Return strict JSON: {"facts": [{"kind": "...", "subject": "...", "content": "...",
"context": "..."}]}
kind is one of: person, place, preference, commitment, thread, day, self, state.
Return {"facts": []} when there is nothing worth keeping.

MESSAGE:
"""


def parse_facts(raw, kinds=KINDS):
    """Pull the fact list out of a model reply, tolerating fences and prose."""
    text = str(raw or "")
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        return []
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return []
    out = []
    for item in data.get("facts") or []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or "").strip().casefold()
        content = " ".join(str(item.get("content") or "").split())
        if kind not in kinds or len(content) < 6:
            continue
        out.append({
            "kind": kind,
            "subject": " ".join(str(item.get("subject") or "").split())[:120],
            "content": scrub_secrets(content)[:240],
            "context": " ".join(str(item.get("context") or "").split())[:120],
        })
    return out[:6]


def worth_a_model_call(text):
    """Cheap gate: personal content, not noise."""
    value = str(text or "")
    if looks_like_noise(value) or not looks_personal(value):
        return False
    return len(value) >= 12


def extract(text, ask=None):
    """Return the facts a model can see in this turn. Never raises."""
    if not worth_a_model_call(text):
        return []
    if ask is None:
        from app.intelligence.providers import ask_groq

        ask = ask_groq
    prompt = PROMPT + scrub_secrets(text)[:2000]
    try:
        reply = ask(prompt)
    except Exception as error:                                 # noqa: BLE001
        log.info("Model extraction skipped: %s", error)
        return []
    return parse_facts(reply)


def capture_in_background(store, text, ask=None):
    """Run the second pass off the UI thread, storing what it finds."""
    if not worth_a_model_call(text):
        return None

    def work():
        for fact in extract(text, ask=ask):
            try:
                store.remember(fact["kind"], fact["content"], subject=fact["subject"],
                               context=fact["context"], source="said")
            except Exception:                                  # noqa: BLE001
                log.exception("Could not store an extracted fact")

    thread = threading.Thread(target=work, name="nova-memory-extract", daemon=True)
    thread.start()
    return thread
