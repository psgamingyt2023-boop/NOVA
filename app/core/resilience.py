"""Small helpers that keep a failure readable instead of fatal.

Every one of these exists because of a specific way NOVA can meet a bad day:
a provider that refuses, a reply that never arrives, a response the size of a
novel, a microphone Windows will not hand over.
"""
import logging

log = logging.getLogger("NOVA.resilience")

# A reply longer than this is not useful in a chat bubble, and inserting tens of
# thousands of characters into a QTextBrowser freezes the window while it lays
# the text out.
MAX_REPLY_CHARS = 12000
MAX_TOOL_OUTPUT_CHARS = 8000


def clip_text(text, limit=MAX_REPLY_CHARS, note=None):
    """Cut an over-long value at a word boundary and say that it was cut."""
    value = str(text or "")
    if len(value) <= limit:
        return value
    cut = value[:limit]
    boundary = cut.rfind(" ")
    if boundary > limit - 200:
        cut = cut[:boundary]
    suffix = note or "… (cut here, it was longer)"
    log.info("Clipped a %s character value to %s characters", len(value), limit)
    return cut.rstrip() + " " + suffix


def summarize_failures(failures, limit=2):
    """One sentence about what went wrong, not a wall of every attempt."""
    cleaned = [str(item).strip() for item in failures or [] if str(item).strip()]
    if not cleaned:
        return "No AI engine answered."
    log.warning("Provider failures: %s", " | ".join(cleaned))
    head = "; ".join(cleaned[:limit])
    if len(cleaned) > limit:
        head += " (and %d more attempts)" % (len(cleaned) - limit)
    return head


def explain_audio_error(message):
    """Turn a PortAudio / Windows privacy error into something actionable."""
    text = str(message or "")
    lowered = text.lower()
    if "permission" in lowered or "access is denied" in lowered or "not allowed" in lowered:
        return (
            "Windows is blocking microphone access. Settings > Privacy & security > "
            "Microphone, then allow desktop apps."
        )
    if "no default input device" in lowered or "no input device" in lowered:
        return (
            "No microphone was found. Plug one in, or pick another input device in "
            "Settings > Advanced."
        )
    if "device unavailable" in lowered or "device is being used" in lowered or "busy" in lowered:
        return (
            "Another app is using the microphone. Close it, or pick a different input "
            "device in Settings > Advanced."
        )
    if "invalid number of channels" in lowered or "invalid sample rate" in lowered:
        return (
            "That microphone does not accept the format NOVA records in. Try another "
            "input device in Settings > Advanced."
        )
    if "timed out" in lowered:
        return "The microphone stopped responding. Toggle listening off and on again."
    return text


def friendly_speech_error(message):
    """What to say when NOVA cannot speak."""
    text = str(message or "")
    lowered = text.lower()
    if "no audio" in lowered or "no output device" in lowered or "device unavailable" in lowered:
        return "No speakers found, Sir. Text replies still work."
    if "no supported" in lowered and "voice" in lowered:
        return "No usable Windows voice is installed. NOVA will use its bundled voice."
    if "permission" in lowered or "access is denied" in lowered:
        return "Windows is blocking audio output. Check Settings > System > Sound."
    return clip_text(text, 300)


# What he hears when a request fails. The chat line can carry setup instructions; a
# spoken one has to be a sentence he can act on without looking at the screen.
_SPOKEN_FAILURES = (
    ("no ai engine configured", "No AI key is set up yet, sir. Add a free Groq key in "
                                "Settings and I can answer."),
    ("no api key", "No AI key is set up yet, sir. Add a free Groq key in Settings and I "
                   "can answer."),
    ("rate limit", "The free tier is rate limited right now, sir. Give it a few seconds."),
    ("rejected", "That API key was refused, sir. Check it in Settings."),
    ("could not reach", "I cannot reach the internet, sir. Check the connection."),
    ("connection", "I cannot reach the internet, sir. Check the connection."),
    ("timed out", "That took too long and timed out, sir."),
)


def spoken_failure(message, friendly=""):
    """One sentence he can act on, from a failure that would otherwise be silent."""
    text = str(message or "").lower()
    for fragment, words in _SPOKEN_FAILURES:
        if fragment in text:
            return words
    line = " ".join(str(friendly or message or "").split())
    if not line:
        return "That did not work, sir."
    # Speech is not the place for a paragraph of setup instructions.
    line = line.split(". ")[0].rstrip(".")
    return line[:140] + "."


def friendly_provider_error(message):
    """The one line shown in chat when an AI call fails."""
    text = str(message or "").strip()
    lowered = text.lower()
    if "no ai engine configured" in lowered or "no api key" in lowered:
        return "No AI key is set up yet. Add a free Groq key in Settings, no card needed."
    if "rate limit" in lowered:
        return "Groq's free tier is rate limited right now. Give it a few seconds."
    if "rejected" in lowered:
        return "That API key was refused. Check it in Settings."
    if "could not reach" in lowered or "connection" in lowered or "timed out" in lowered:
        return "I can't reach the internet right now. Check the connection and ask again."
    return clip_text(text, 400)
