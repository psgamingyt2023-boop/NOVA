"""ElevenLabs is optional: no key means the offline voice, exactly as before."""
import pytest

from app.voice import elevenlabs


def test_without_a_key_it_is_not_configured(monkeypatch):
    monkeypatch.setattr(elevenlabs, "get_secret", lambda name: None)
    assert elevenlabs.elevenlabs_configured() is False
    with pytest.raises(RuntimeError):
        elevenlabs.synthesize("hello")


def test_a_key_makes_it_configured(monkeypatch):
    monkeypatch.setattr(
        elevenlabs, "get_secret",
        lambda name: "k" if name == "ELEVENLABS_API_KEY" else None)
    assert elevenlabs.elevenlabs_configured() is True


def test_the_voice_can_be_overridden(monkeypatch):
    monkeypatch.setenv("NOVA_ELEVENLABS_VOICE", "custom-voice")
    assert elevenlabs.voice_id() == "custom-voice"
    monkeypatch.delenv("NOVA_ELEVENLABS_VOICE")
    assert elevenlabs.voice_id() == elevenlabs.DEFAULT_VOICE


def test_a_failed_call_raises_so_the_caller_can_fall_back(monkeypatch):
    monkeypatch.setattr(elevenlabs, "get_secret", lambda name: "k")

    def boom(*args, **kwargs):
        raise RuntimeError("ElevenLabs returned HTTP 401: bad key")

    monkeypatch.setattr(elevenlabs.urllib.request, "urlopen", boom)
    with pytest.raises(RuntimeError) as error:
        elevenlabs.synthesize("hello")
    assert "401" in str(error.value)
