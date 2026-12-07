"""Opt-in offline Hey NOVA listener using Vosk + sounddevice.

Audio stays on this PC. Listening starts only after the user enables it and a
local Vosk model is available. The selected microphone is shared with the
microphone diagnostic setting so the two features cannot silently use
different input devices.
"""
import json
import os
import re
import time

from PySide6.QtCore import QSettings, QThread, Signal


def is_stop_phrase(phrase):
    normalized = " ".join(str(phrase).lower().split())
    return bool(re.search(r"\b(?:nova\s+stop|stop\s+nova)\b", normalized))


def choose_input_format(sounddevice, device_index=None):
    """Choose a mono int16 input format supported by the selected device."""
    try:
        info = sounddevice.query_devices(device_index, "input")
    except Exception as error:
        raise RuntimeError("The selected microphone could not be opened: " + str(error))
    if int(info.get("max_input_channels", 0)) < 1:
        raise RuntimeError("The selected device has no microphone input.")

    preferred = []
    try:
        preferred.append(int(info.get("default_samplerate") or 0))
    except (TypeError, ValueError):
        pass
    preferred.extend((16000, 48000, 44100, 32000))
    tried = set()
    for rate in preferred:
        if rate < 8000 or rate > 96000 or rate in tried:
            continue
        tried.add(rate)
        try:
            sounddevice.check_input_settings(
                device=device_index, channels=1, dtype="int16", samplerate=rate
            )
            return rate
        except Exception:
            continue
    raise RuntimeError(
        "The selected microphone does not support a compatible mono input format. "
        "Try another microphone in NOVA's microphone diagnostics."
    )


class VoiceListener(QThread):
    wake_detected = Signal(bool)
    command_recognized = Signal(str)
    status_changed = Signal(str)
    failed = Signal(str)

    def __init__(self, model_path, device_index=None, parent=None):
        super().__init__(parent)
        self.model_path = model_path
        self.device_index = device_index
        self._stop = False
        self._speech_active = False

    def stop(self):
        self._stop = True

    def set_speech_active(self, active):
        # The UI toggles this while NOVA speaks so the microphone cannot
        # mistake its own TTS output for the user's next command.
        self._speech_active = bool(active)

    def run(self):
        try:
            import sounddevice as sd
            from vosk import KaldiRecognizer, Model

            if not os.path.isdir(self.model_path):
                raise RuntimeError("Select a valid local Vosk model folder first.")

            device_index = self.device_index
            if device_index is None:
                saved_device = QSettings("NOVA", "NOVA").value("voice/input_device", None)
                if saved_device not in (None, "", "default"):
                    try:
                        device_index = int(saved_device)
                    except (TypeError, ValueError):
                        device_index = None

            sample_rate = choose_input_format(sd, device_index)
            self.status_changed.emit("Loading offline speech model...")
            model = Model(self.model_path)
            recognizer = KaldiRecognizer(model, sample_rate)
            device_label = "Windows default microphone"
            try:
                device_info = sd.query_devices(device_index, "input")
                device_label = str(device_info.get("name") or device_label)
            except Exception:
                pass
            self.status_changed.emit(
                "Listening locally on " + device_label + " for 'Hey NOVA'…"
            )

            awake_until = 0.0
            # Smaller audio blocks reduce wake-word detection latency without
            # changing the offline recognition model or uploading microphone data.
            blocksize = max(512, int(sample_rate * 0.08))
            with sd.RawInputStream(
                device=device_index,
                samplerate=sample_rate,
                blocksize=blocksize,
                dtype="int16",
                channels=1,
                latency="low",
            ) as stream:
                while not self._stop:
                    try:
                        data, overflowed = stream.read(blocksize)
                    except sd.PortAudioError as error:
                        if "timed out" in str(error).lower():
                            continue
                        raise
                    if overflowed:
                        continue
                    if self._speech_active:
                        # Keep a narrow local interrupt channel alive while NOVA speaks.
                        # Only the explicit stop phrase is acted on; ordinary speech is ignored.
                        if recognizer.AcceptWaveform(bytes(data)):
                            result = json.loads(recognizer.Result())
                            phrase = re.sub(
                                r"[^a-z0-9 ]", " ", result.get("text", "").lower()
                            )
                            phrase = " ".join(phrase.split())
                            if is_stop_phrase(phrase):
                                self.command_recognized.emit("nova stop")
                        recognizer.Reset()
                        awake_until = 0.0
                        continue
                    if recognizer.AcceptWaveform(bytes(data)):
                        result = json.loads(recognizer.Result())
                        phrase = re.sub(
                            r"[^a-z0-9 ]", " ", result.get("text", "").lower()
                        )
                        phrase = " ".join(phrase.split())
                        if not phrase:
                            continue
                        if is_stop_phrase(phrase):
                            self.command_recognized.emit("nova stop")
                            awake_until = 0.0
                            continue
                        match = re.search(r"\bhey nova\b", phrase)
                        if match:
                            remainder = phrase[match.end():].strip()
                            self.wake_detected.emit(bool(remainder))
                            awake_until = time.monotonic() + 8.0
                            if remainder:
                                self.command_recognized.emit(remainder)
                                awake_until = 0.0
                        elif time.monotonic() <= awake_until:
                            self.command_recognized.emit(phrase)
                            awake_until = 0.0
        except Exception as error:
            self.failed.emit("Offline voice is unavailable: " + str(error))
        finally:
            self.status_changed.emit("Voice listening stopped.")
