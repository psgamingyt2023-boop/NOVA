"""OpenUltron's orb voice, read from its source rather than its README.

Its orb speaks through Edge TTS `en-US-ChristopherNeural`, pitch -12 Hz, rate -6%,
then a metallic chain: a comb filter around 118 Hz, a doubled late voice, a low-pass
and a ring mod. Offline it falls back to the Windows voice. Kokoro is the framework's
terminal default, not the orb's.

The chain is tested on a synthetic tone here, because the service is not reachable
from a test and a voice is judged by ear anyway. What can be pinned is that the order
of fallbacks is right and that the chain changes the audio in the way it says.
"""
import math
import struct

import pytest

from app.voice import speaker, ultron_voice


def tone(seconds=1.0, rate=22050, freq=220.0):
    count = int(rate * seconds)
    values = [int(math.sin(2 * math.pi * freq * i / rate) * 12000) for i in range(count)]
    return values, rate


def test_the_voice_is_the_one_openultron_uses():
    assert ultron_voice.VOICE == "en-US-ChristopherNeural"
    assert ultron_voice.PITCH == "-12Hz"
    assert ultron_voice.RATE == "-6%"


def test_the_metallic_chain_changes_the_audio_and_keeps_its_level():
    import numpy as np

    samples, rate = tone()
    out = ultron_voice.metallic(np.asarray(samples, dtype="float32") / 32768.0, rate)
    assert out.shape == (len(samples),)
    assert float(np.abs(out).max()) <= 1.0
    assert not np.allclose(out[:200], np.asarray(samples[:200]) / 32768.0)


def test_an_empty_sentence_is_refused_rather_than_sent():
    with pytest.raises(ultron_voice.UltronVoiceError):
        ultron_voice.synthesize("   ")


def test_the_offline_fallback_is_kokoro_then_piper(monkeypatch):
    """No internet must not mean silence."""
    calls = []

    def refuse(*args, **kwargs):
        raise ultron_voice.UltronVoiceError("no internet")

    monkeypatch.setattr(ultron_voice, "speak", refuse)
    worker = speaker.SpeechWorker("hello", "ultron")
    monkeypatch.setattr(worker, "_speak_kokoro", lambda: calls.append("kokoro"))
    monkeypatch.setattr(worker, "_speak_piper", lambda: calls.append("piper"))
    worker.run()
    assert calls == ["kokoro"]


def test_if_kokoro_is_missing_too_piper_speaks(monkeypatch):
    calls = []

    monkeypatch.setattr(ultron_voice, "speak",
                        lambda *a, **k: (_ for _ in ()).throw(
                            ultron_voice.UltronVoiceError("no internet")))
    worker = speaker.SpeechWorker("hello", "ultron")
    monkeypatch.setattr(worker, "_speak_kokoro",
                        lambda: (_ for _ in ()).throw(RuntimeError("kokoro missing")))
    monkeypatch.setattr(worker, "_speak_piper", lambda: calls.append("piper"))
    worker.run()
    assert calls == ["piper"]


def test_the_settings_line_says_it_needs_the_internet():
    text = ultron_voice.describe()
    assert "Christopher" in text
    assert "internet" in text or "needs" in text


def test_a_windows_voice_name_never_reaches_the_ultron_voice():
    assert speaker.voice_id_for("ultron", "Microsoft David Desktop") == ""
