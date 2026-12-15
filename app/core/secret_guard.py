"""One place that knows what a secret looks like, so nothing writes one down.

A key can reach a file through paths nobody watches: a log line that formats an
exception, an audit detail that quotes a URL with a token in it, a chat line the
user pasted, a diagnostics export. Guessing from shapes alone misses a key that
has no recognisable prefix, so this module keeps a registry of the exact values
NOVA has seen and scrubs those too.

Nothing here logs. Nothing here returns the secret. `scrub` is safe to call on
every string that is about to be written anywhere.
"""
from __future__ import annotations

import logging
import re
import threading

# Shapes for the providers NOVA can be configured with, plus the common ones.
PATTERNS = (
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"), "[redacted-key]"),
    (re.compile(r"\bgsk_[A-Za-z0-9_\-]{8,}"), "[redacted-key]"),
    (re.compile(r"\bxai-[A-Za-z0-9_\-]{8,}"), "[redacted-key]"),
    (re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}"), "[redacted-key]"),
    (re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{8,}"), "[redacted-key]"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{8,}"), "[redacted-token]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{8,}"), "[redacted-token]"),
    (re.compile(r"\bxox[abpsr]-[A-Za-z0-9\-]{8,}"), "[redacted-token]"),
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._\-]{12,}"), r"\1 [redacted]"),
    (re.compile(r"(?i)\b(api[_-]?key|access[_-]?token|refresh[_-]?token|"
                r"client[_-]?secret|password)\b\s*[:=]\s*\S+"), r"\1=[redacted]"),
)

_LOCK = threading.Lock()
_KNOWN: set[str] = set()
MIN_LENGTH = 8


def remember(value: str) -> None:
    """Register a real secret value so an exact match is scrubbed wherever it goes."""
    text = str(value or "").strip()
    if len(text) < MIN_LENGTH:
        return
    with _LOCK:
        _KNOWN.add(text)


def forget(value: str) -> None:
    with _LOCK:
        _KNOWN.discard(str(value or "").strip())


def forget_all() -> None:
    with _LOCK:
        _KNOWN.clear()


def known_count() -> int:
    with _LOCK:
        return len(_KNOWN)


def scrub(value) -> str:
    """Remove every key shape and every known secret value from a string."""
    text = str(value if value is not None else "")
    if not text:
        return text
    with _LOCK:
        known = sorted(_KNOWN, key=len, reverse=True)
    for secret in known:
        if secret and secret in text:
            text = text.replace(secret, "[redacted-key]")
    for pattern, replacement in PATTERNS:
        text = pattern.sub(replacement, text)
    return text


class ScrubFilter(logging.Filter):
    """Rewrites a log record in place, before any handler formats it."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            if isinstance(record.msg, str):
                record.msg = scrub(record.msg)
            if record.args:
                if isinstance(record.args, dict):
                    record.args = {key: scrub(value) if isinstance(value, str) else value
                                   for key, value in record.args.items()}
                else:
                    record.args = tuple(
                        scrub(value) if isinstance(value, str) else value
                        for value in record.args)
            if record.exc_info and record.exc_info[1] is not None:
                # The traceback text is formatted later; scrub what we can see now
                # and drop the exception's own message, which may quote a key.
                record.exc_text = scrub(str(record.exc_info[1]))
                record.exc_info = None
        except Exception:                                      # noqa: BLE001
            return True
        return True


def install_log_scrub() -> ScrubFilter:
    """Put the filter on every handler of every logger, once."""
    scrub_filter = ScrubFilter()
    root = logging.getLogger()
    for handler in root.handlers:
        if not any(isinstance(item, ScrubFilter) for item in handler.filters):
            handler.addFilter(scrub_filter)
    for name in list(logging.root.manager.loggerDict):
        logger = logging.getLogger(name)
        for handler in logger.handlers:
            if not any(isinstance(item, ScrubFilter) for item in handler.filters):
                handler.addFilter(scrub_filter)
    return scrub_filter


def mask(value: str) -> str:
    """What the UI may show: the last four characters of a long key, nothing else.

    A short value is masked completely: four visible characters of a nine
    character secret is most of the secret.
    """
    text = str(value or "")
    if not text:
        return ""
    if len(text) < 12:
        return "••••"
    return "••••" + text[-4:]
