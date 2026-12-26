"""Only answering the voice it was taught, and saying plainly what that means.

The numbers here are measured on synthetic voices, because there is no microphone on
a build machine and no recording of his voice anywhere but his own laptop. Synthetic
voices separate cleanly (the same voice scores about 0.99, a different one about 0.67);
real voices will sit closer together, which is why the threshold is stated as a
default to be checked on his machine and not as a biometric fact.
"""
import math
import struct

import pytest

from app.voice import voiceprint as vp

RATE = 16000


def tone(freqs, seconds=1.2, amp=0.3, wobble=3.0):
    """A steady 'voice': a few harmonics with a slow wobble, as int16 PCM."""
    count = int(RATE * seconds)
    values = []
    for index in range(count):
        moment = index / RATE
        value = sum(math.sin(2 * math.pi * freq * moment + order)
                    for order, freq in enumerate(freqs)) * amp / len(freqs)
        value *= 0.6 + 0.4 * math.sin(2 * math.pi * wobble * moment)
        values.append(int(max(-1.0, min(1.0, value)) * 32767))
    return struct.pack("<%dh" % count, *values)


HIM = [170, 340, 510, 680]
SOMEONE_ELSE = [300, 600, 900, 1200]


def test_the_same_voice_matches_even_when_it_is_quieter():
    learned = vp.learn([tone(HIM), tone(HIM, wobble=4.5)])
    quieter = vp.vector_for(tone([175, 350, 520, 700], amp=0.12))
    matched, score = learned.verdict(quieter)
    assert matched, score
    assert score > 0.95


def test_another_voice_does_not_match():
    learned = vp.learn([tone(HIM), tone(HIM, wobble=4.5)])
    for clip in (tone(SOMEONE_ELSE), tone(SOMEONE_ELSE, wobble=5.0)):
        matched, score = learned.verdict(vp.vector_for(clip))
        assert not matched, score
        assert score < 0.80


def test_a_recording_too_short_to_judge_is_refused_rather_than_guessed():
    assert vp.vector_for(tone(HIM, seconds=0.2)) == []
    with pytest.raises(vp.VoiceprintError):
        vp.learn([tone(HIM, seconds=0.2)])


def test_loudness_does_not_change_the_description():
    """The same sentence whispered and spoken must describe the same voice."""
    loud = vp.vector_for(tone(HIM, amp=0.5))
    quiet = vp.vector_for(tone(HIM, amp=0.05))
    learned = vp.Voiceprint.from_clips([loud])
    assert learned.similarity(quiet) > 0.95


def test_a_voiceprint_survives_being_saved_and_loaded(tmp_path):
    learned = vp.learn([tone(HIM)])
    path = vp.save(tmp_path / "voiceprint.json", learned)
    back = vp.load(path)
    assert back is not None
    assert back.clips == learned.clips
    assert back.verdict(vp.vector_for(tone(HIM, wobble=4.0)))[0]


def test_a_missing_or_broken_sample_means_no_filter_rather_than_a_crash(tmp_path):
    assert vp.load(tmp_path / "nothing-here.json") is None
    broken = tmp_path / "broken.json"
    broken.write_text("not json at all", encoding="utf-8")
    assert vp.load(broken) is None
    empty = tmp_path / "empty.json"
    empty.write_text('{"vector": []}', encoding="utf-8")
    assert vp.load(empty) is None


def test_the_text_he_reads_says_what_this_is_not():
    """He asked to be told what is real. A filter is not a lock, and it says so."""
    learned = vp.learn([tone(HIM), tone(HIM, wobble=4.5)])
    text = learned.describe()
    assert "2 recordings" in text
    assert "not a lock" in text
    assert "recording" in text


def test_a_machine_without_numpy_is_told_so_rather_than_learning_nothing(monkeypatch):
    """numpy is part of the voice stack; without it, say so and do not pretend."""
    import builtins

    real_import = builtins.__import__

    def refuse(name, *args, **kwargs):
        if name == "numpy":
            raise ImportError("no numpy here")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", refuse)
    with pytest.raises(vp.VoiceprintError) as error:
        vp.vector_for(tone(HIM))
    assert "numpy" in str(error.value)
