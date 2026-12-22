"""The training file must never carry a secret, and must only carry real exchanges.

These tests prove the redaction patterns, the pairing rules, and that a one-word
turn is dropped. They cannot prove the fine-tune is good, which no test can: that
is judged by reading its answers.
"""
from __future__ import annotations

import json

from training import build_dataset as builder


def test_a_groq_key_never_reaches_the_file():
    text = "my key is gsk_abcdefghijklmnopqrstuvwxyz0123456789 and it works"
    assert "gsk_" not in builder.redact(text)
    assert "[REDACTED_KEY]" in builder.redact(text)


def test_a_github_token_and_a_google_key_are_redacted():
    text = "github_pat_11ABCDEFG0abcdefghijklmnop and AIzaSyB1234567890abcdefghijklmnop"
    cleaned = builder.redact(text)
    assert "github_pat_" not in cleaned
    assert "AIza" not in cleaned


def test_an_email_and_a_phone_number_are_redacted():
    cleaned = builder.redact("mail me at poorav@example.com or call +91 93552 70804")
    assert "poorav@example.com" not in cleaned
    assert "93552" not in cleaned


def test_a_labelled_password_is_redacted():
    cleaned = builder.redact("password: hunter2 for the router")
    assert "hunter2" not in cleaned


def test_pairs_come_from_question_then_answer():
    history = [
        {"role": "user", "content": "what is on my screen"},
        {"role": "assistant", "content": "A browser window with three tabs open, sir."},
        {"role": "tool", "content": "ignored"},
    ]
    pairs = builder.pairs_from_history(history)
    assert pairs == [{"question": "what is on my screen",
                      "answer": "A browser window with three tabs open, sir."}]


def test_a_one_word_answer_is_dropped():
    history = [
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": "hi"},
    ]
    assert builder.pairs_from_history(history) == []


def test_an_unanswered_question_is_not_a_pair():
    history = [{"role": "user", "content": "what is the time in delhi"}]
    assert builder.pairs_from_history(history) == []


def test_records_carry_the_voice_guide_and_no_duplicates():
    pairs = [
        {"question": "what is the time", "answer": "It is ten past nine, sir, in Delhi."},
        {"question": "what is the time", "answer": "It is ten past nine, sir, in Delhi."},
    ]
    records = builder.build_records(pairs, "Short sentences. Plain words.")
    assert len(records) == 1
    messages = records[0]["messages"]
    assert messages[0]["role"] == "system"
    assert "Short sentences" in messages[0]["content"]
    assert messages[1]["role"] == "user"
    assert messages[2]["role"] == "assistant"


def test_the_written_file_is_one_json_object_per_line(tmp_path):
    records = builder.build_records([{"question": "hey", "answer": "Yes, sir. What is it?"}])
    out = tmp_path / "train.jsonl"
    assert builder.write_jsonl(records, out) == 1
    lines = [line for line in out.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) == 1
    assert json.loads(lines[0])["messages"][1]["content"] == "hey"


def test_history_can_be_a_json_list_or_jsonl(tmp_path):
    as_list = tmp_path / "history.json"
    as_list.write_text(json.dumps([{"role": "user", "content": "hi there"}]), encoding="utf-8")
    assert builder.load_history(as_list) == [{"role": "user", "content": "hi there"}]

    as_lines = tmp_path / "history.jsonl"
    as_lines.write_text('{"role": "user", "content": "hi there"}\n', encoding="utf-8")
    assert builder.load_history(as_lines) == [{"role": "user", "content": "hi there"}]


def test_the_command_writes_a_file_and_says_how_many(tmp_path):
    history = tmp_path / "history.json"
    history.write_text(json.dumps([
        {"role": "user", "content": "open chrome"},
        {"role": "assistant", "content": "Opening Chrome now, sir."},
    ]), encoding="utf-8")
    out = tmp_path / "train.jsonl"
    assert builder.main(["--history", str(history), "--out", str(out)]) == 0
    assert out.exists()
