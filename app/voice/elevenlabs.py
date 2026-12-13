"""ElevenLabs speech, optional, behind the same interface as the offline voices.

Piper and the Windows voice need no account. This one does: a key in Settings is
the only step, and without a key nothing here is ever called, so the voice falls
back exactly as it did before.

The API is asked for 16-bit PCM at 16 kHz mono, which is what the rest of the
speech code already knows how to play, so no decoding library is needed.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

from app.core.credentials import get_secret

API_ROOT = "https://api.elevenlabs.io/v1"
DEFAULT_MODEL = "eleven_turbo_v2_5"
DEFAULT_VOICE = "onwK4e9ZLuTAKqWW03F9"          # Daniel, a male voice, public default
MAX_CHARACTERS = 2500
USER_AGENT = "NOVA/3.0 (Windows desktop assistant)"


def elevenlabs_configured() -> bool:
    return bool(get_secret("ELEVENLABS_API_KEY"))


def voice_id() -> str:
    return (os.getenv("NOVA_ELEVENLABS_VOICE", "").strip() or DEFAULT_VOICE)


def synthesize(text: str) -> bytes:
    """16-bit little-endian PCM, 16 kHz, mono. Raises on anything unexpected."""
    key = get_secret("ELEVENLABS_API_KEY")
    if not key:
        raise RuntimeError("ELEVENLABS_API_KEY is not configured.")
    body = json.dumps({
        "text": str(text or "").strip()[:MAX_CHARACTERS],
        "model_id": os.getenv("NOVA_ELEVENLABS_MODEL", DEFAULT_MODEL),
        "voice_settings": {"stability": 0.4, "similarity_boost": 0.75},
    }).encode("utf-8")
    request = urllib.request.Request(
        f"{API_ROOT}/text-to-speech/{voice_id()}?output_format=pcm_16000",
        data=body,
        headers={
            "xi-api-key": key,
            "Content-Type": "application/json",
            "Accept": "audio/pcm",
            "User-Agent": USER_AGENT,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            audio = response.read(20 * 1024 * 1024)
    except urllib.error.HTTPError as error:
        detail = error.read(600).decode("utf-8", errors="replace")
        raise RuntimeError(f"ElevenLabs returned HTTP {error.code}: {detail}") from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise RuntimeError(f"ElevenLabs could not be reached: {error}") from error
    if not audio:
        raise RuntimeError("ElevenLabs returned no audio.")
    return audio
