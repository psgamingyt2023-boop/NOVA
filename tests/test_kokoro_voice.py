"""OpenUltron's voice, running here with no key and no internet.

He said the voice was female and not the one he wanted. OpenUltron's speech stack
picks Kokoro first and its default speaker is `bm_george`, a British male voice, with
an Apache-2.0 model. These tests pin that choice and pin the honesty around it: when
the files are missing it says so and never pretends to speak.
"""
import pytest

from app.voice import kokoro_voice, speaker


def test_the_default_voice_is_the_one_openultron_uses():
    assert kokoro_voice.DEFAULT_VOICE == "bm_george"
    assert kokoro_voice.LANG == "en-gb"
    assert "OpenUltron" in kokoro_voice.VOICES["bm_george"]


def test_the_choice_offers_the_engine_under_his_words():
    preference = speaker.voice_id_for("kokoro", "")
    assert preference == kokoro_voice.DEFAULT_VOICE


def test_a_windows_voice_name_never_reaches_kokoro():
    """'Microsoft David Desktop' is a SAPI name, not a Kokoro voice."""
    assert speaker.voice_id_for("kokoro", "Microsoft David Desktop") == "bm_george"


def test_a_kokoro_voice_he_picked_is_kept():
    assert speaker.voice_id_for("kokoro", "bm_lewis") == "bm_lewis"


def test_nothing_is_said_when_the_files_are_not_there(tmp_path):
    assert kokoro_voice.installed(tmp_path) is False
    with pytest.raises(kokoro_voice.KokoroError) as error:
        kokoro_voice.samples("hello", directory=tmp_path)
    assert "not installed" in str(error.value)


def test_the_line_in_settings_says_which_state_it_is_in(tmp_path, monkeypatch):
    monkeypatch.setattr(kokoro_voice, "available", lambda: True)
    assert "not installed" in kokoro_voice.describe()
    (tmp_path / kokoro_voice.MODEL_FILE).write_bytes(b"x")
    (tmp_path / kokoro_voice.VOICES_FILE).write_bytes(b"x")
    assert kokoro_voice.installed(tmp_path) is True


def test_a_download_that_is_too_big_is_refused_and_removed(tmp_path, monkeypatch):
    class FakeResponse:
        def __init__(self):
            self.sent = 0

        def read(self, size):
            self.sent += 1
            return b"x" * (1024 * 1024) if self.sent < 4 else b""

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(kokoro_voice.urllib.request, "urlopen",
                        lambda request, timeout=None: FakeResponse())
    monkeypatch.setitem(kokoro_voice.MAX_BYTES, kokoro_voice.MODEL_FILE, 2 * 1024 * 1024)
    with pytest.raises(kokoro_voice.KokoroError):
        kokoro_voice.download(tmp_path)
    assert not (tmp_path / (kokoro_voice.MODEL_FILE + ".part")).exists()


def test_the_speech_worker_uses_kokoro_when_it_is_the_chosen_voice(monkeypatch):
    """The path from the picker to the engine, without a speaker."""
    from app.voice import speaker as speaker_module

    said = []
    monkeypatch.setattr(kokoro_voice, "speak",
                        lambda text, voice=None, stop=None: said.append((text, voice)))
    worker = speaker_module.SpeechWorker("Good evening, sir.", "kokoro")
    worker.run()
    assert said and said[0][0] == "Good evening, sir."
    assert said[0][1] == kokoro_voice.DEFAULT_VOICE


def test_when_kokoro_cannot_speak_the_offline_voice_does(monkeypatch):
    """Silence is the one outcome that is never acceptable."""
    from app.voice import speaker as speaker_module

    def refuse(*args, **kwargs):
        raise kokoro_voice.KokoroError("The voice is not installed yet.")

    spoke = []
    monkeypatch.setattr(kokoro_voice, "speak", refuse)
    worker = speaker_module.SpeechWorker("hello", "kokoro")
    monkeypatch.setattr(worker, "_speak_piper", lambda: spoke.append("piper"))
    fell_back = []
    worker.fell_back.connect(fell_back.append)
    worker.run()
    assert spoke == ["piper"]
    assert fell_back and "not installed" in fell_back[0]
