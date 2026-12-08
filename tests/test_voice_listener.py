from app.voice.listener import is_stop_phrase, is_wake_phrase


def test_wake_phrase_accepts_common_vosk_spellings():
    assert is_wake_phrase("hey nova")
    assert is_wake_phrase("HEY NOAH")
    assert is_wake_phrase("hey noba")


def test_wake_phrase_rejects_unrelated_speech():
    assert not is_wake_phrase("open notepad")
    assert not is_wake_phrase("hello there")


def test_stop_phrase_still_works():
    assert is_stop_phrase("nova stop")
    assert is_stop_phrase("stop nova")
