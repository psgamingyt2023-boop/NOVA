"""His voice has to reach the orb as a number, and that number has to mean something.

These tests prove the scale: silence is 0, a loud signal is 1, a speaking voice
sits in the middle, and a bad value cannot move the orb. They cannot prove the
microphone on his machine produces that range, because there is no microphone here.
"""
from __future__ import annotations

import math
import struct

from app.ui.orb_window import OrbCanvas
from app.voice.listener import block_level


def _tone(amplitude, samples=882, rate=0.02):
    return b"".join(struct.pack("<h", int(amplitude * math.sin(i * rate)))
                    for i in range(samples))


def test_silence_is_zero():
    assert block_level(b"\x00\x00" * 400) == 0.0


def test_a_loud_signal_saturates_at_one():
    assert block_level(_tone(32000)) == 1.0


def test_a_normal_voice_lands_in_the_middle():
    level = block_level(_tone(2400))
    assert 0.15 < level < 0.45


def test_an_odd_byte_count_does_not_raise():
    assert block_level(b"\x01\x02\x03") >= 0.0


def test_empty_audio_is_zero():
    assert block_level(b"") == 0.0


def test_the_orb_clamps_what_it_is_given():
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    orb = OrbCanvas(embedded=True)
    orb.set_input_level(-3)
    assert orb._input_level == 0.0
    orb.set_input_level(9)
    assert orb._input_level == 1.0
    orb.set_input_level("not a number")
    assert orb._input_level == 1.0


def test_the_listener_offers_a_level_signal():
    from app.voice.listener import VoiceListener

    assert hasattr(VoiceListener, "level_changed")
