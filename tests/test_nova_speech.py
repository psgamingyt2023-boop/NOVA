import threading

from app.brain.speech import SpeechConfig, SpeechOutput


class FakeEngine:
    def __init__(self):
        self.properties = {}
        self.spoken = []
        self.stopped = False

    def setProperty(self, key, value):
        self.properties[key] = value

    def say(self, text):
        self.spoken.append(text)

    def runAndWait(self):
        pass

    def stop(self):
        self.stopped = True


def test_speech_output_uses_configured_voice_and_serializes_text():
    engine = FakeEngine()
    states = []
    speech = SpeechOutput(
        SpeechConfig(rate=190, volume=0.7, voice_id="voice-id"),
        engine_factory=lambda: engine,
        on_state=states.append,
    )
    assert speech.speak("Hello from NOVA.")
    speech._queue.join()
    speech.close()
    assert engine.spoken == ["Hello from NOVA."]
    assert engine.properties == {"rate": 190, "volume": 0.7, "voice": "voice-id"}
    assert "speaking" in states


def test_speech_output_rejects_empty_and_oversized_text():
    speech = SpeechOutput(engine_factory=FakeEngine)
    assert speech.speak("   ") is False
    assert speech.speak("x" * 8001) is False
    speech.close()


def test_speech_output_stop_discards_pending_queue():
    engine = FakeEngine()
    speech = SpeechOutput(engine_factory=lambda: engine)
    assert speech.speak("first")
    speech._queue.join()
    speech.stop()
    speech.close()
    assert engine.spoken == ["first"]
