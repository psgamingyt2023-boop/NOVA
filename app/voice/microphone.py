"""Short, explicit, local-only microphone diagnostics.

Audio is captured only after the user presses Test microphone. Samples are
measured in memory and are never saved or transmitted.
"""
from PySide6.QtCore import QThread, Signal


def input_device_choices(devices):
    choices = []
    for index, device in enumerate(devices or []):
        try:
            channels = int(device.get("max_input_channels", 0))
        except (AttributeError, TypeError, ValueError):
            continue
        if channels > 0:
            name = str(device.get("name", f"Input device {index}")).strip()
            rate = device.get("default_samplerate", 0)
            choices.append({
                "index": index,
                "name": name or f"Input device {index}",
                "channels": channels,
                "sample_rate": int(rate) if rate else 0,
            })
    return choices


class MicrophoneTestWorker(QThread):
    completed = Signal(str)
    failed = Signal(str)

    def __init__(self, device_index=None, parent=None):
        super().__init__(parent)
        self.device_index = device_index

    def run(self):
        try:
            import sounddevice as sd
            import numpy as np

            info = sd.query_devices(self.device_index, "input")
            channels = int(info.get("max_input_channels", 0))
            if channels < 1:
                raise RuntimeError("The selected device has no microphone input.")
            sample_rate = int(info.get("default_samplerate") or 44100)
            capture_channels = 1
            self.completed.emit if False else None
            audio = sd.rec(
                int(sample_rate * 1.25),
                samplerate=sample_rate,
                channels=capture_channels,
                dtype="float32",
                device=self.device_index,
                blocking=True,
            )
            samples = np.asarray(audio, dtype="float32").reshape(-1)
            if samples.size == 0:
                raise RuntimeError("The microphone returned no audio samples.")
            peak = float(np.max(np.abs(samples)))
            rms = float(np.sqrt(np.mean(np.square(samples))))
            if peak < 0.002:
                message = (
                    "Microphone opened, but the recorded level was almost silent. "
                    "Check the Windows input volume, mute switch and selected device."
                )
            elif peak > 0.98:
                message = (
                    "Microphone is receiving audio, but the signal is clipping. "
                    "Lower the Windows input level."
                )
            else:
                message = (
                    f"Microphone test passed · peak {peak:.3f} · average level {rms:.3f}. "
                    "Audio was measured locally and discarded."
                )
            self.completed.emit(message)
        except Exception as error:
            self.failed.emit(
                "Microphone test could not start: " + str(error) +
                ". Check Windows Settings > Privacy & security > Microphone "
                "and confirm desktop-app access is enabled."
            )
