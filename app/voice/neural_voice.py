"""A neural voice with no key, and an honest fallback when it cannot be had.

The Windows voices are the weakest thing NOVA does. This path speaks through Microsoft's
neural voices, which need no account, no key and nothing in the installer: the text goes
out and audio comes back. The cost is that it needs the internet, so it is never the only
voice. If the network is down, the library is missing, or the service refuses, NOVA says
so once in the status line and speaks with the offline voice instead of going silent.

Playback is Windows Media through MCI, so stopping mid-sentence works the same way the
offline path does and barge-in keeps working.
"""
from __future__ import annotations

import asyncio
import importlib.util
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable, Optional

# Indian English. The first is the default, and it is the voice his spec asks for:
# section 6 wants a natural female Indian English voice. The list is what the picker
# offers; Prabhat stays one click away for the male register.
VOICES = (
    ("en-IN-NeerjaNeural", "Neerja · Indian English · female"),
    ("en-IN-PrabhatNeural", "Prabhat · Indian English · male"),
    ("en-GB-RyanNeural", "Ryan · British English · male"),
    ("en-US-GuyNeural", "Guy · American English · male"),
)
DEFAULT_VOICE = VOICES[0][0]
MAX_CHARS = 1200
ALIAS = "nova_neural_tts"


class NeuralVoiceError(Exception):
    """The neural voice could not speak, with the reason in plain words."""


def available() -> bool:
    """Whether the neural voice can be tried at all on this machine."""
    try:
        return importlib.util.find_spec("edge_tts") is not None
    except (ImportError, ValueError):
        return False


def _strip(text: str) -> str:
    return " ".join(str(text or "").split())[:MAX_CHARS]


def synthesize(text: str, destination: Path, voice: str = DEFAULT_VOICE,
               rate: str = "+0%", pitch: str = "+0Hz", timeout: float = 30.0) -> Path:
    """Write the spoken sentence to an MP3 file. Raises NeuralVoiceError, never hangs."""
    body = _strip(text)
    if not body:
        raise NeuralVoiceError("There is nothing to say.")
    if not available():
        raise NeuralVoiceError("The neural voice is not installed on this PC.")
    import edge_tts

    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)

    async def _run():
        communicate = edge_tts.Communicate(body, voice or DEFAULT_VOICE, rate=rate,
                                           pitch=pitch)
        await communicate.save(str(destination))

    try:
        asyncio.run(asyncio.wait_for(_run(), timeout=timeout))
    except asyncio.TimeoutError:
        destination.unlink(missing_ok=True)
        raise NeuralVoiceError("The neural voice took too long to answer.")
    except Exception as error:                                 # noqa: BLE001
        destination.unlink(missing_ok=True)
        name = type(error).__name__
        # The library raises its own types, so read the message as well as the name:
        # what matters to him is whether it was the network or something else.
        seen = (name + " " + str(error)).casefold()
        if any(word in seen for word in ("connect", "network", "websocket", "dns",
                                         "unreachable", "getaddrinfo", "ssl")):
            raise NeuralVoiceError("The neural voice needs the internet and could not "
                                   "reach it.")
        raise NeuralVoiceError("The neural voice failed (%s)." % name)
    if not destination.is_file() or destination.stat().st_size < 512:
        destination.unlink(missing_ok=True)
        raise NeuralVoiceError("The neural voice returned no audio.")
    return destination


def _mci(command: str) -> int:
    import ctypes

    return int(ctypes.windll.winmm.mciSendStringW(command, None, 0, None))


def play(path: Path, stop: Optional[Callable[[], bool]] = None,
         poll: float = 0.02) -> None:
    """Play the file and return when it ends or `stop()` says to stop.

    Windows Media through MCI: it plays MP3 without any extra decoder, and it can be
    stopped mid-sentence, which is what barge-in needs.
    """
    if sys.platform != "win32":
        raise NeuralVoiceError("Audio playback happens on Windows only.")
    path = str(Path(path).resolve())
    _mci('close %s' % ALIAS)
    if _mci('open "%s" type mpegvideo alias %s' % (path, ALIAS)) != 0:
        raise NeuralVoiceError("Windows could not open the audio file.")
    try:
        if _mci("play %s" % ALIAS) != 0:
            raise NeuralVoiceError("Windows could not play the audio file.")
        while True:
            if stop is not None and stop():
                _mci("stop %s" % ALIAS)
                return
            buffer = None
            import ctypes

            buffer = ctypes.create_unicode_buffer(64)
            if ctypes.windll.winmm.mciSendStringW(
                    "status %s mode" % ALIAS, buffer, 64, None) != 0:
                return
            if buffer.value.strip().casefold() not in ("playing", "seeking"):
                return
            time.sleep(poll)
    finally:
        _mci("close %s" % ALIAS)


def speak(text: str, voice: str = DEFAULT_VOICE,
          stop: Optional[Callable[[], bool]] = None) -> str:
    """Synthesize and play one line. Returns the voice that was used."""
    handle, name = tempfile.mkstemp(prefix="nova-voice-", suffix=".mp3")
    os.close(handle)
    path = Path(name)
    try:
        synthesize(text, path, voice=voice)
        play(path, stop=stop)
    finally:
        path.unlink(missing_ok=True)
    return voice or DEFAULT_VOICE
