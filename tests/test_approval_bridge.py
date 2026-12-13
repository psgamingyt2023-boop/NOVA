"""The voice answer has to cross from the UI thread to the waiting worker."""
import threading
import time

import pytest

pytest.importorskip("PySide6")

from app.voice.approval_bridge import VoiceAnswerBridge  # noqa: E402


def test_an_answer_reaches_the_waiting_thread():
    bridge = VoiceAnswerBridge()
    bridge.arm()
    box = {}

    def wait():
        box["answer"] = bridge.listen(5.0)

    thread = threading.Thread(target=wait, daemon=True)
    thread.start()
    time.sleep(0.05)
    bridge.offer("yes")
    thread.join(5)
    assert box["answer"] == "yes"


def test_words_said_before_the_question_are_dropped():
    bridge = VoiceAnswerBridge()
    bridge.offer("something said earlier")
    bridge.arm()
    assert bridge.listen(0.2) is None


def test_a_disarmed_bridge_ignores_speech():
    bridge = VoiceAnswerBridge()
    bridge.arm()
    bridge.disarm()
    bridge.offer("yes")
    assert bridge.listen(0.2) is None


def test_silence_times_out_rather_than_hanging():
    bridge = VoiceAnswerBridge()
    bridge.arm()
    started = time.time()
    assert bridge.listen(0.3) is None
    assert time.time() - started < 2.0
