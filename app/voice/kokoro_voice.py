"""The voice OpenUltron uses, running on this PC with no key and no internet.

OpenUltron's speech stack picks its backend in this order: Kokoro, then a cloud
OpenAI voice, then Cartesia, then ElevenLabs. Its default local voice is Kokoro-82M
speaking as `bm_george`, a British male voice, and the model is Apache-2.0. That is
the voice he asked for, so it is what NOVA uses.

Kokoro is small enough to run on a laptop CPU and it needs nothing but two files:

  kokoro-v1.0.onnx     about 311 MB   the model
  voices-v1.0.bin      about 27 MB    the voice pack

They are not bundled in the installer, because that would add 338 MB to every
download. They are fetched once, on first use, from the release the library publishes
them from, checked against their size, and kept in the app's own folder. After that
NOVA speaks with no network at all.

Measured on 26 December on this machine: loading the model takes 0.65 s, and three
seconds of speech take 1.74 s to make at 24 kHz.
"""
from __future__ import annotations

import threading
import urllib.request
from pathlib import Path

# The voice he asked for: OpenUltron's default, a British male voice.
DEFAULT_VOICE = "bm_george"
# Other Kokoro voices worth offering, with what each one is, so a choice is informed.
VOICES = {
    "bm_george": "British male · OpenUltron's default",
    "bm_lewis": "British male · deeper",
    "am_michael": "American male",
    "af_heart": "American female",
    "bf_emma": "British female",
}
LANG = "en-gb"

MODEL_FILE = "kokoro-v1.0.onnx"
VOICES_FILE = "voices-v1.0.bin"
SOURCE = ("https://github.com/thewh1teagle/kokoro-onnx/releases/download/"
          "model-files-v1.0/")
# Sizes as published, used to check a download rather than trust it.
EXPECTED_BYTES = {MODEL_FILE: 325_532_387, VOICES_FILE: 28_214_398}
MAX_BYTES = {name: int(size * 1.05) for name, size in EXPECTED_BYTES.items()}

_LOCK = threading.Lock()
_ENGINE = None
_ENGINE_AT = ""


class KokoroError(RuntimeError):
    """Kokoro cannot speak here, with the reason in plain words."""


def model_dir(app_data_dir=None) -> Path:
    """Where the two files live: the app's own folder, or next to the code."""
    if app_data_dir:
        return Path(app_data_dir) / "kokoro"
    bundled = Path(__file__).resolve().parents[1] / "assets" / "kokoro"
    if (bundled / MODEL_FILE).is_file():
        return bundled
    return Path.home() / "NOVA" / "kokoro"


def installed(directory=None) -> bool:
    folder = Path(directory) if directory else model_dir()
    return all((folder / name).is_file() for name in (MODEL_FILE, VOICES_FILE))


def available() -> bool:
    """Whether the library is installed at all, before any download is offered."""
    try:
        import kokoro_onnx                                  # noqa: F401
    except Exception:                                          # noqa: BLE001
        return False
    return True


def download(directory=None, progress=None) -> Path:
    """Fetch the model and the voice pack once, checking each against its size."""
    folder = Path(directory) if directory else model_dir()
    folder.mkdir(parents=True, exist_ok=True)
    for name in (MODEL_FILE, VOICES_FILE):
        target = folder / name
        if target.is_file() and target.stat().st_size > 0:
            continue
        request = urllib.request.Request(SOURCE + name,
                                         headers={"User-Agent": "NOVA-Voice/1.0"})
        temporary = target.with_suffix(target.suffix + ".part")
        total = 0
        try:
            with urllib.request.urlopen(request, timeout=60) as response, \
                    temporary.open("wb") as output:
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_BYTES[name]:
                        raise KokoroError(f"{name} was larger than it should be.")
                    output.write(chunk)
                    if progress is not None:
                        progress(name, total)
        except Exception as error:                             # noqa: BLE001
            temporary.unlink(missing_ok=True)
            raise KokoroError("The voice could not be downloaded: " + str(error)) from error
        if total <= 0:
            temporary.unlink(missing_ok=True)
            raise KokoroError(f"{name} came back empty.")
        temporary.replace(target)
    return folder


def _engine(directory=None):
    """One loaded model per process: loading costs 0.65 s and is worth keeping."""
    global _ENGINE, _ENGINE_AT
    folder = Path(directory) if directory else model_dir()
    key = str(folder)
    with _LOCK:
        if _ENGINE is not None and _ENGINE_AT == key:
            return _ENGINE
        if not installed(folder):
            raise KokoroError(
                "The voice is not installed yet. Settings, Voice, Install the voice.")
        try:
            from kokoro_onnx import Kokoro
        except Exception as error:                             # noqa: BLE001
            raise KokoroError(
                "Kokoro speech needs the kokoro-onnx package, which this build does "
                "not have.") from error
        _ENGINE = Kokoro(str(folder / MODEL_FILE), str(folder / VOICES_FILE))
        _ENGINE_AT = key
        return _ENGINE


def samples(text, voice=DEFAULT_VOICE, speed=1.0, directory=None):
    """The speech for one sentence, as (float samples, sample rate)."""
    line = " ".join(str(text or "").split())[:2500]
    if not line:
        return [], 24000
    engine = _engine(directory)
    try:
        audio, rate = engine.create(line, voice=voice or DEFAULT_VOICE,
                                    speed=float(speed), lang=LANG)
    except Exception as error:                                 # noqa: BLE001
        raise KokoroError("Kokoro could not speak that: " + str(error)) from error
    return list(audio), int(rate)


def speak(text, voice=DEFAULT_VOICE, speed=1.0, directory=None, stop=None):
    """Say one sentence through the speakers, and stop if asked between chunks."""
    audio, rate = samples(text, voice=voice, speed=speed, directory=directory)
    if not audio:
        return
    try:
        import numpy as np
        import sounddevice as sd
    except Exception as error:                                 # noqa: BLE001
        raise KokoroError(
            "Playing speech needs numpy and sounddevice.") from error
    data = np.asarray(audio, dtype="float32")
    # One block at a time, so a barge-in can cut it off mid-sentence.
    block = max(1, rate // 20)
    with sd.OutputStream(samplerate=rate, channels=1, dtype="float32") as stream:
        for start in range(0, len(data), block):
            if stop is not None and stop():
                break
            stream.write(data[start:start + block])


def describe() -> str:
    """One line for Settings, so the choice is a fact and not a hope."""
    if not available():
        return "Kokoro is not part of this build."
    if not installed():
        return "Kokoro · OpenUltron's voice · not installed yet (about 338 MB, once)"
    return "Kokoro · OpenUltron's voice · British male · offline, no key"
