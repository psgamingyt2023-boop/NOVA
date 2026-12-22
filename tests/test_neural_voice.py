"""The neural voice: keyless, online, and honest about falling back."""
from pathlib import Path

import pytest

from app.voice import neural_voice


def test_the_voice_list_leads_with_indian_english():
    # Section 6 of his spec: a natural female Indian English voice. Neerja is that
    # voice, and Prabhat stays in the list for the male register.
    assert neural_voice.VOICES[0][0] == "en-IN-NeerjaNeural"
    assert neural_voice.DEFAULT_VOICE == "en-IN-NeerjaNeural"
    assert "en-IN-PrabhatNeural" in [entry[0] for entry in neural_voice.VOICES]
    assert all(entry[0] and entry[1] for entry in neural_voice.VOICES)


def test_availability_is_a_yes_or_a_no_not_a_crash(monkeypatch):
    assert neural_voice.available() in (True, False)
    monkeypatch.setattr(neural_voice.importlib.util, "find_spec",
                        lambda name: (_ for _ in ()).throw(ValueError("bad name")))
    assert neural_voice.available() is False


def test_nothing_to_say_is_refused_before_any_network_call(tmp_path):
    with pytest.raises(neural_voice.NeuralVoiceError):
        neural_voice.synthesize("   ", tmp_path / "out.mp3")


def test_a_missing_library_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(neural_voice, "available", lambda: False)
    with pytest.raises(neural_voice.NeuralVoiceError) as error:
        neural_voice.synthesize("hello sir", tmp_path / "out.mp3")
    assert "not installed" in str(error.value)


def test_a_real_sentence_comes_back_as_audio(tmp_path):
    """This one talks to the service. If there is no network, it must fail cleanly."""
    destination = tmp_path / "line.mp3"
    try:
        path = neural_voice.synthesize("Not yet, sir. Two items left in the round.",
                                       destination)
    except neural_voice.NeuralVoiceError as error:
        pytest.skip("no neural voice reachable here: %s" % error)
    data = path.read_bytes()
    assert len(data) > 2000
    # MP3 frame sync, so this is audio and not an error page saved to disk.
    assert data[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2") or data[:3] == b"ID3"


def test_a_failure_deletes_the_partial_file(tmp_path, monkeypatch):
    monkeypatch.setattr(neural_voice, "available", lambda: True)

    class Boom:
        def __init__(self, *args, **kwargs):
            pass

        async def save(self, path):
            Path(path).write_bytes(b"x" * 100)
            raise RuntimeError("ConnectionError while connecting")

    import sys
    import types

    fake = types.SimpleNamespace(Communicate=Boom)
    monkeypatch.setitem(sys.modules, "edge_tts", fake)
    with pytest.raises(neural_voice.NeuralVoiceError) as error:
        neural_voice.synthesize("hello sir", tmp_path / "out.mp3")
    assert "internet" in str(error.value)
    assert not (tmp_path / "out.mp3").exists()


def test_playback_is_windows_only_and_says_so(tmp_path):
    import sys

    if sys.platform == "win32":
        pytest.skip("this check is for the other platforms")
    with pytest.raises(neural_voice.NeuralVoiceError):
        neural_voice.play(tmp_path / "x.mp3")


def test_the_worker_falls_back_to_offline_when_the_neural_voice_fails(monkeypatch):
    from app.voice.speaker import SpeechWorker

    worker = SpeechWorker("hello sir", "neural")
    said = {"piper": 0, "fell_back": []}
    worker.fell_back.connect(said["fell_back"].append)

    def explode(*args, **kwargs):
        raise neural_voice.NeuralVoiceError("The neural voice needs the internet and "
                                            "could not reach it.")

    monkeypatch.setattr("app.voice.neural_voice.speak", explode)
    monkeypatch.setattr(worker, "_speak_piper", lambda: said.__setitem__("piper", 1))
    worker.run()
    assert said["piper"] == 1
    assert worker.used_offline_fallback is True
    assert said["fell_back"] and "internet" in said["fell_back"][0]


def test_the_neural_voice_is_offered_in_settings_with_its_cost_said_plainly():
    from tests.test_ui_render import _open_window

    app, window = _open_window()
    try:
        options = [window.voice_preference.itemData(i)
                   for i in range(window.voice_preference.count())]
        assert "neural" in options
        window.voice_preference.setCurrentIndex(
            window.voice_preference.findData("neural"))
        app.processEvents()
        note = window.voice_note.text()
        assert "internet" in note and "offline voice" in note
    finally:
        window.close()
        app.processEvents()
