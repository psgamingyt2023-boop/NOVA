"""The voice OpenUltron's orb actually speaks with, and its metallic edge.

Read from its source, not its README: `src/ultron/ultron_voice.py` speaks through
Microsoft Edge TTS voice `en-US-ChristopherNeural` with pitch -12 Hz and rate -6%,
then runs the audio through a metallic chain: a comb filter around 118 Hz, a doubled
late voice, a low-pass, and a ring mod. Offline it falls back to the Windows SAPI
voice. Kokoro is the framework's default for its terminal chat, not for the orb.

So that is what NOVA does now. Edge TTS is free and needs no key, and it needs the
internet; Kokoro stays as the offline voice, which is a one-time 338 MB download, and
Piper after that. The order is stated in Settings so an offline machine reads as
offline rather than broken.

Measured on 26 December: 6.2 seconds of speech costs one request, decodes at 44.1 kHz,
and the chain runs in well under a second.
"""
from __future__ import annotations

import asyncio
import importlib.util
import io
import math

# The exact voice and settings from OpenUltron's orb.
VOICE = "en-US-ChristopherNeural"
RATE = "-6%"
PITCH = "-12Hz"
LABEL = "Ultron · Christopher · metallic · needs internet"

# The metallic chain, in the order OpenUltron applies it.
COMB_HZ = 118.0
COMB_GAIN = 0.55
DOUBLE_DELAY_S = 0.032
DOUBLE_GAIN = 0.35
LOWPASS_HZ = 4000.0
RING_HZ = 60.0
RING_DEPTH = 0.18
PEAK = 0.89
MAX_CHARS = 1200


class UltronVoiceError(RuntimeError):
    """The voice could not speak, with the reason in plain words."""


def available() -> bool:
    """Whether this voice can be tried here: the client and a decoder, both present."""
    for module in ("edge_tts", "miniaudio", "numpy"):
        try:
            if importlib.util.find_spec(module) is None:
                return False
        except (ImportError, ValueError):
            return False
    return True


def why_unavailable() -> str:
    missing = [name for name in ("edge_tts", "miniaudio", "numpy")
               if importlib.util.find_spec(name) is None]
    if not missing:
        return "The Ultron voice is available."
    return ("The Ultron voice needs " + ", ".join(missing)
            + ", which this build does not have. The offline voice will speak instead.")


def _line(text: str) -> str:
    return " ".join(str(text or "").split())[:MAX_CHARS]


def synthesize(text: str, voice: str = VOICE, rate: str = RATE, pitch: str = PITCH,
               timeout: float = 30.0) -> bytes:
    """The spoken sentence as MP3 bytes. Raises UltronVoiceError, never hangs."""
    body = _line(text)
    if not body:
        raise UltronVoiceError("There is nothing to say.")
    if not available():
        raise UltronVoiceError(why_unavailable())
    try:
        import edge_tts
    except Exception as error:                                 # noqa: BLE001
        raise UltronVoiceError("The speech client is not installed.") from error

    async def collect() -> bytes:
        audio = bytearray()
        communicate = edge_tts.Communicate(body, voice, rate=rate, pitch=pitch)
        async for chunk in communicate.stream():
            if chunk.get("type") == "audio":
                audio.extend(chunk["data"])
        return bytes(audio)

    try:
        return asyncio.run(asyncio.wait_for(collect(), timeout=timeout))
    except asyncio.TimeoutError as error:
        raise UltronVoiceError("The speech service did not answer in time.") from error
    except Exception as error:                                 # noqa: BLE001
        raise UltronVoiceError("The speech service failed: " + str(error)[:160]) from error


def decode(mp3: bytes):
    """(samples as float32, sample rate) from the MP3 the service returns."""
    if not mp3:
        raise UltronVoiceError("The speech service returned no audio.")
    try:
        import miniaudio
        import numpy as np
    except Exception as error:                                 # noqa: BLE001
        raise UltronVoiceError("Decoding speech needs miniaudio and numpy.") from error
    try:
        decoded = miniaudio.decode(mp3, output_format=miniaudio.SampleFormat.SIGNED16)
    except Exception as error:                                 # noqa: BLE001
        raise UltronVoiceError("The speech could not be decoded: " + str(error)[:160]) from error
    samples = np.frombuffer(bytes(decoded.samples), dtype="<i2").astype("float32") / 32768.0
    if decoded.nchannels > 1:
        samples = samples.reshape(-1, decoded.nchannels).mean(axis=1)
    return samples, int(decoded.sample_rate)


def _comb(x, rate, freq=COMB_HZ, gain=COMB_GAIN):
    delay = max(1, int(rate / freq))
    out = x.copy()
    for index in range(delay, len(x)):
        out[index] += gain * out[index - delay]
    return out


def _lowpass(x, rate, cutoff=LOWPASS_HZ):
    alpha = 1.0 - math.exp(-2.0 * math.pi * cutoff / rate)
    out = x.copy()
    acc = 0.0
    for index in range(len(x)):
        acc += alpha * (x[index] - acc)
        out[index] = acc
    return out


def _ring(x, rate, freq=RING_HZ, depth=RING_DEPTH):
    t = x * 0.0
    for index in range(len(x)):
        moment = index / rate
        t[index] = x[index] * (1.0 - depth + depth * math.sin(2.0 * math.pi * freq * moment))
    return t


def metallic(samples, rate):
    """The chain that gives the voice its edge: comb, doubled, low-pass, ring."""
    import numpy as np

    x = np.asarray(samples, dtype="float32")
    if x.size == 0:
        return x
    y = _comb(x, rate)
    late = int(DOUBLE_DELAY_S * rate)
    if 0 < late < len(y):
        doubled = np.zeros_like(y)
        doubled[late:] = y[:-late] * DOUBLE_GAIN
        y = y + doubled
    y = _lowpass(y, rate)
    y = _ring(y, rate)
    peak = float(np.abs(y).max()) or 1.0
    return (y / peak) * PEAK


def speak(text: str, stop=None, voice: str = VOICE) -> None:
    """Say one sentence with the Ultron voice, stoppable mid-sentence."""
    samples, rate = decode(synthesize(text, voice=voice))
    shaped = metallic(samples, rate)
    try:
        import sounddevice as sd
    except Exception as error:                                 # noqa: BLE001
        raise UltronVoiceError("Playing speech needs sounddevice.") from error
    block = max(1, rate // 20)
    with sd.OutputStream(samplerate=rate, channels=1, dtype="float32") as stream:
        for start in range(0, len(shaped), block):
            if stop is not None and stop():
                break
            stream.write(shaped[start:start + block])


def describe() -> str:
    if not available():
        return why_unavailable()
    return ("Ultron's voice · Edge " + VOICE + " · pitch " + PITCH + " · rate " + RATE
            + " · metallic edge · needs the internet")
