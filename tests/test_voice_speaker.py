from types import SimpleNamespace

import pytest

from app.voice.speaker import select_voice


def test_select_voice_matches_explicit_female_gender():
    voice = SimpleNamespace(name="Windows Voice", gender="Female", id="female-1")
    assert select_voice([voice], "female") is voice


def test_select_voice_matches_known_female_voice_name_when_gender_missing():
    voice = SimpleNamespace(name="Microsoft Zira Desktop", id="zira")
    assert select_voice([voice], "female") is voice


def test_female_preference_fails_instead_of_silently_using_default():
    default_voice = SimpleNamespace(name="Microsoft David Desktop", gender="Male", id="david")
    with pytest.raises(RuntimeError, match="No supported female Windows speech voice"):
        select_voice([default_voice], "female")


def test_windows_default_preference_keeps_system_default():
    voice = SimpleNamespace(name="Microsoft David Desktop", gender="Male", id="david")
    assert select_voice([voice], "default") is None


def test_empty_voice_list_fails_for_female_preference():
    with pytest.raises(RuntimeError, match="No supported female Windows speech voice"):
        select_voice([], "female")


def test_speech_worker_stop_sets_interrupt_flag():
    from app.voice.speaker import SpeechWorker

    worker = SpeechWorker("A short test response")
    assert not worker._stop_requested.is_set()
    worker.stop()
    assert worker._stop_requested.is_set()



def test_select_voice_matches_explicit_masculine_gender():
    voice = SimpleNamespace(name="Windows Voice", gender="Male", id="male-1")
    assert select_voice([voice], "masculine") is voice


def test_select_voice_matches_known_masculine_voice_name_when_gender_missing():
    voice = SimpleNamespace(name="Microsoft David Desktop", id="david")
    assert select_voice([voice], "masculine") is voice


def test_masculine_preference_fails_instead_of_silently_using_default():
    default_voice = SimpleNamespace(name="Microsoft Zira Desktop", gender="Female", id="zira")
    with pytest.raises(RuntimeError, match="No supported male Windows speech voice"):
        select_voice([default_voice], "masculine")


def test_masculine_voice_prefers_best_available_named_voice():
    voices = [
        SimpleNamespace(name="Microsoft Guy Desktop", gender="male", id="guy"),
        SimpleNamespace(name="Microsoft David Desktop", gender="male", id="david"),
        SimpleNamespace(name="Microsoft Mark Desktop", gender="male", id="mark"),
    ]
    assert select_voice(voices, "masculine").id == "david"


def test_masculine_voice_uses_gender_metadata_when_name_is_unknown():
    voice = SimpleNamespace(name="Installed Voice", gender="male", id="male-id")
    assert select_voice([voice], "masculine") is voice



def test_voice_selector_defaults_to_male():
    from types import SimpleNamespace
    voice = SimpleNamespace(name="Microsoft David Desktop", id="david")
    assert select_voice([voice]).id == "david"
