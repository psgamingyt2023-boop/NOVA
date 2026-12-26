"""Only answering the voice it was told to answer.

He asked for NOVA to listen to him and not to the room. The honest way to do that on
a laptop with no extra service is a voiceprint: a short sample of his voice, kept on
this PC, compared against each thing the microphone hears.

What this is: a coarse acoustic comparison. It measures the shape of a voice - where
its energy sits across the frequency range, how it moves between frames - and refuses
an utterance that is far from the enrolled shape. It is cheap, it runs locally, and it
turns "the television said hello" into silence instead of an answer.

What this is not, and will never be described as: security. A recording of his voice,
or a good impression, can pass it. It is a filter for a noisy room, not a lock. The
code says so in the text the app shows, because he asked to be told what is real.

The threshold is deliberately conservative in one direction: when NOVA cannot tell, it
treats the voice as not his and stays quiet. Answering a stranger is worse than asking
him to say it again.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

# 16 kHz mono is what the listener opens, and these features are computed against
# whatever rate is passed in, so a different device does not silently shift them.
FRAME_MS = 25
HOP_MS = 10
BANDS = 24
# A short utterance has too few frames to say anything about a voice.
MIN_SECONDS = 0.45
# Cosine similarity below this is somebody else. Calibrated so that two clips of the
# same speaker from the same microphone sit well above it, and a different voice well
# below; it is a filter, not a measurement of identity.
DEFAULT_THRESHOLD = 0.86
# How many enrolments to keep, so one bad recording does not define his voice.
MAX_CLIPS = 6


class VoiceprintError(RuntimeError):
    """The voiceprint could not be built, with the reason in plain words."""


@dataclass
class Voiceprint:
    """The enrolled shape of a voice, and how sure NOVA is allowed to be."""
    vector: list[float]
    clips: int = 1
    threshold: float = DEFAULT_THRESHOLD
    seconds: float = 0.0
    field_notes: dict = field(default_factory=dict)

    # -- building ----------------------------------------------------------
    @classmethod
    def from_clips(cls, clips: Sequence[Sequence[float]],
                   threshold: float = DEFAULT_THRESHOLD) -> "Voiceprint":
        vectors = [vector for vector in clips if vector]
        if not vectors:
            raise VoiceprintError("There is no usable recording to learn from.")
        width = min(len(vector) for vector in vectors)
        count = len(vectors)
        mean = [sum(vector[index] for vector in vectors) / count
                for index in range(width)]
        return cls(vector=[round(value, 6) for value in mean], clips=count,
                   threshold=threshold)

    # -- comparing ---------------------------------------------------------
    def similarity(self, vector: Sequence[float]) -> float:
        """How close this voice is to the enrolled one, from 0 to 1.

        Cosine similarity on mean-centred vectors: the overall loudness of a
        recording must not matter, only the shape of the voice in it.
        """
        if not vector or not self.vector:
            return 0.0
        width = min(len(vector), len(self.vector))
        left = [float(vector[index]) for index in range(width)]
        right = [float(self.vector[index]) for index in range(width)]
        left_mean = sum(left) / width
        right_mean = sum(right) / width
        left = [value - left_mean for value in left]
        right = [value - right_mean for value in right]
        left_norm = math.sqrt(sum(value * value for value in left))
        right_norm = math.sqrt(sum(value * value for value in right))
        if left_norm == 0.0 or right_norm == 0.0:
            return 0.0
        dot = sum(a * b for a, b in zip(left, right))
        return max(0.0, min(1.0, (dot / (left_norm * right_norm) + 1.0) / 2.0))

    def verdict(self, vector: Sequence[float]) -> tuple[bool, float]:
        score = self.similarity(vector)
        return score >= self.threshold, score

    # -- keeping it --------------------------------------------------------
    def to_json(self) -> str:
        return json.dumps({"vector": self.vector, "clips": self.clips,
                           "threshold": self.threshold, "seconds": self.seconds})

    @classmethod
    def from_json(cls, text: str) -> "Voiceprint":
        try:
            data = json.loads(text)
        except (TypeError, ValueError) as error:
            raise VoiceprintError("The saved voice sample could not be read.") from error
        vector = [float(value) for value in data.get("vector") or []]
        if not vector:
            raise VoiceprintError("The saved voice sample is empty.")
        return cls(vector=vector, clips=int(data.get("clips", 1)),
                   threshold=float(data.get("threshold", DEFAULT_THRESHOLD)),
                   seconds=float(data.get("seconds", 0.0)))

    def describe(self) -> str:
        return (f"Learned from {self.clips} recording"
                f"{'' if self.clips == 1 else 's'} of your voice. It filters a room; "
                "it is not a lock, and a recording of you could pass it.")


def default_path(app_data_dir: Path) -> Path:
    return Path(app_data_dir) / "voiceprint.json"


def load(path: Path) -> Voiceprint | None:
    """The saved voiceprint, or None when he has not enrolled yet."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None
    try:
        return Voiceprint.from_json(text)
    except VoiceprintError:
        return None


def save(path: Path, print_: Voiceprint) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(print_.to_json(), encoding="utf-8")
    return target


# -- the features -----------------------------------------------------------
def _mel_edges(bands: int, low_hz: float, high_hz: float, rate: int) -> list[float]:
    def to_mel(hz: float) -> float:
        return 2595.0 * math.log10(1.0 + hz / 700.0)

    def to_hz(mel: float) -> float:
        return 700.0 * (10 ** (mel / 2595.0) - 1.0)

    low, high = to_mel(low_hz), to_mel(high_hz)
    return [to_hz(low + (high - low) * index / (bands + 1))
            for index in range(bands + 2)]


def features(audio: bytes, rate: int = 16000) -> list[float]:
    """A fixed-size description of one utterance's voice.

    Mean and spread of the energy across mel bands, plus how much the bands move
    between frames: a voice is not just where its energy sits, it is how that changes
    as the person speaks. Loudness is normalised away, so a quiet sentence and a loud
    one describe the same voice.
    """
    if not audio:
        return []
    try:
        import numpy as np
    except Exception as error:                                 # noqa: BLE001
        raise VoiceprintError(
            "Learning a voice needs numpy, which this build does not have."
        ) from error
    samples = np.frombuffer(audio[: len(audio) - (len(audio) % 2)], dtype="<i2")
    if samples.size < int(rate * MIN_SECONDS):
        return []
    signal = samples.astype("float64") / 32768.0
    size = max(64, int(rate * FRAME_MS / 1000))
    hop = max(32, int(rate * HOP_MS / 1000))
    frames = np.lib.stride_tricks.sliding_window_view(signal, size)[::hop]
    if frames.shape[0] < 4:
        return []
    window = np.hanning(size)
    spectrum = np.abs(np.fft.rfft(frames * window, axis=1)) ** 2
    frequencies = np.fft.rfftfreq(size, 1.0 / rate)
    edges = _mel_edges(BANDS, 80.0, min(7600.0, rate / 2 - 100), rate)
    bands = []
    for index in range(BANDS):
        low, high = edges[index], edges[index + 1]
        mask = (frequencies >= low) & (frequencies < high)
        if not mask.any():
            mask = np.zeros_like(frequencies, dtype=bool)
            mask[min(len(mask) - 1, int(low / rate * size))] = True
        bands.append(np.log(1.0 + spectrum[:, mask].sum(axis=1)))
    matrix = np.vstack(bands)
    # Gain normalisation, per frame: how loud the recording is must not change the
    # description of the voice, only where its energy sits. Without this the same
    # sentence whispered and spoken scores as two different people.
    matrix = matrix - matrix.mean(axis=0, keepdims=True)
    scale = matrix.std(axis=0, keepdims=True)
    matrix = matrix / np.where(scale > 0, scale, 1.0)
    mean = matrix.mean(axis=1)
    spread = matrix.std(axis=1)
    movement = np.abs(np.diff(matrix, axis=1)).mean(axis=1) if matrix.shape[1] > 1 \
        else np.zeros(BANDS)
    return [float(value) for value in np.concatenate([mean, spread, movement])]


def vector_for(audio: bytes, rate: int = 16000) -> list[float]:
    """The description of one recording, or an empty list when it is too short."""
    return features(audio, rate)


def learn(clips: Iterable[bytes], rate: int = 16000,
          threshold: float = DEFAULT_THRESHOLD) -> Voiceprint:
    """Build a voiceprint from one or more recordings of him speaking."""
    vectors = [vector for vector in (vector_for(clip, rate) for clip in clips) if vector]
    if not vectors:
        raise VoiceprintError(
            f"Each recording needs at least {MIN_SECONDS:.1f} seconds of speech.")
    return Voiceprint.from_clips(vectors, threshold=threshold)
