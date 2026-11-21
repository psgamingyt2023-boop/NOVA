from app.voice.listener import is_stop_phrase


def test_stop_phrase_is_recognized_without_wake_word():
    assert is_stop_phrase("nova stop")
    assert is_stop_phrase("stop nova")
    assert is_stop_phrase("NOVA   STOP")


def test_unrelated_phrase_is_not_a_stop_command():
    assert not is_stop_phrase("hey nova open settings")
    assert not is_stop_phrase("please stop the music")
