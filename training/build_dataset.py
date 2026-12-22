"""Turn NOVA's own conversations into a training file, and take the secrets out.

This builds a JSONL file in chat format, one record per user turn and the answer
that followed it, ready for a LoRA fine-tune. It is deliberately plain Python with
no dependencies, so it runs anywhere, including on the free Colab notebook next to
it.

Two rules matter more than the rest:

- Nothing that looks like a secret survives. Keys, tokens and passwords are
  replaced before the text is written, because a training file is a copy of his
  conversations that leaves his machine.
- A record is only kept when there is a real exchange: a question and an answer of
  some length. One-word turns teach a model nothing.

What this does not do: it does not train anything, it does not upload anything, and
it does not touch the network.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

MIN_QUESTION_CHARS = 4
MIN_ANSWER_CHARS = 20
MAX_TURN_CHARS = 4000

# Anything that looks like a credential, an address or a phone number.
REDACTIONS = (
    (re.compile(r"\b(sk|gsk|pk|rk)[-_][A-Za-z0-9_-]{16,}"), "[REDACTED_KEY]"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{20,}"), "[REDACTED_KEY]"),
    (re.compile(r"\bgithub_pat_[0-9A-Za-z_]{20,}"), "[REDACTED_KEY]"),
    (re.compile(r"\bghp_[0-9A-Za-z]{20,}"), "[REDACTED_KEY]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"), "[REDACTED_TOKEN]"),
    (re.compile(r"\b[0-9a-f]{32,}\b"), "[REDACTED_TOKEN]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[REDACTED_EMAIL]"),
    (re.compile(r"(?<!\d)(\+?\d[\d\s-]{8,}\d)(?!\d)"), "[REDACTED_NUMBER]"),
    (re.compile(r"(?i)\b(password|passcode|api[ _-]?key|secret)\b\s*[:=]\s*\S+"),
     r"\1: [REDACTED]"),
)


def redact(text: str) -> str:
    """Replace anything that could be a credential, an address or a phone number."""
    value = str(text or "")
    for pattern, replacement in REDACTIONS:
        value = pattern.sub(replacement, value)
    return value


def clean_turn(text: str) -> str:
    """One turn of text, trimmed and capped, with secrets already gone."""
    value = " ".join(str(text or "").split())
    if len(value) > MAX_TURN_CHARS:
        value = value[:MAX_TURN_CHARS].rstrip()
    return redact(value)


def pairs_from_history(records: Iterable[Dict[str, Any]]) -> List[Dict[str, str]]:
    """Every question-then-answer pair in a NOVA history export.

    The export is a list of {"role": "user"|"assistant", "content": "..."}. Tool
    turns and system turns are skipped: they are not the conversation he had.
    """
    pairs: List[Dict[str, str]] = []
    pending_question: Optional[str] = None
    for record in records or []:
        if not isinstance(record, dict):
            continue
        role = record.get("role")
        content = record.get("content")
        if not isinstance(content, str):
            continue
        if role == "user":
            pending_question = clean_turn(content)
        elif role == "assistant" and pending_question is not None:
            answer = clean_turn(content)
            if (len(pending_question) >= MIN_QUESTION_CHARS
                    and len(answer) >= MIN_ANSWER_CHARS):
                pairs.append({"question": pending_question, "answer": answer})
            pending_question = None
    return pairs


def system_message(persona: str) -> str:
    """The voice, short enough to leave room for the exchange itself."""
    text = str(persona or "").strip()
    if not text:
        return "You are NOVA, a Windows desktop assistant. Answer briefly and plainly."
    return "Follow this voice guide for every answer:\n\n" + text[:2000]


def build_records(pairs: Iterable[Dict[str, str]], persona: str = "",
                  dedupe: bool = True) -> List[Dict[str, Any]]:
    """The chat-format records a fine-tune reads, one per pair."""
    system = system_message(persona)
    records: List[Dict[str, Any]] = []
    seen = set()
    for pair in pairs or []:
        question = str(pair.get("question", "")).strip()
        answer = str(pair.get("answer", "")).strip()
        if not question or not answer:
            continue
        key = (question.casefold(), answer.casefold())
        if dedupe and key in seen:
            continue
        seen.add(key)
        records.append({
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": question},
                {"role": "assistant", "content": answer},
            ]
        })
    return records


def write_jsonl(records: Iterable[Dict[str, Any]], destination: Path) -> int:
    """Write the records and say how many were written."""
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with destination.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            count += 1
    return count


def load_history(path: Path) -> List[Dict[str, Any]]:
    """Read a history export: a JSON list, or a JSONL file of the same records."""
    text = Path(path).read_text(encoding="utf-8").strip()
    if not text:
        return []
    if text.lstrip().startswith("["):
        data = json.loads(text)
        return data if isinstance(data, list) else []
    records = []
    for line in text.splitlines():
        line = line.strip()
        if line:
            records.append(json.loads(line))
    return records


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Build a NOVA training file from a chat export.")
    parser.add_argument("--history", required=True, help="Chat export: JSON list or JSONL.")
    parser.add_argument("--out", required=True, help="Where to write the JSONL.")
    parser.add_argument("--persona", default="", help="Path to the voice guide (docs/persona.md).")
    args = parser.parse_args(argv)

    persona = Path(args.persona).read_text(encoding="utf-8") if args.persona else ""
    pairs = pairs_from_history(load_history(Path(args.history)))
    records = build_records(pairs, persona)
    written = write_jsonl(records, Path(args.out))
    print(f"{written} records written to {args.out} from {len(pairs)} pairs.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
