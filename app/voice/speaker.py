"""Offline neural male speech output using Piper, with a male SAPI fallback."""
from __future__ import annotations

import os
import tempfile
import threading
import time
import wave
from pathlib import Path
from threading import Event

from PySide6.QtCore import QThread, Signal

MALE_VOICE_HINTS = (
    "male", "david", "mark", "guy", "ryan", "james", "george",
    "daniel", "thomas", "aaron", "liam", "oliver",
)
FEMALE_VOICE_HINTS = (
    "female", "zira", "susan", "hazel", "aria", "jenny",
    "samantha", "heera", "kalpana", "neerja", "sonia",
)
VOICE_MODEL_NAME = "en_US-joe-medium.onnx"
_VOICE_LOCK = threading.Lock()
_VOICE_CACHE = {}


def select_voice(voices, preference="masculine"):
    """Select a matching installed Windows voice; never silently select female."""
    if preference == "default":
        return None
    hints = MALE_VOICE_HINTS if preference == "masculine" else FEMALE_VOICE_HINTS
    expected = "male" if preference == "masculine" else "female"
    preferred_names = (
        ("david", "mark", "guy", "ryan", "james", "george", "daniel", "thomas", "aaron", "liam", "oliver")
        if preference == "masculine"
        else ("zira", "susan", "hazel", "aria", "jenny", "samantha", "heera", "kalpana", "neerja", "sonia")
    )
    candidates = []
    for voice in voices or []:
        name = str(getattr(voice, "name", "")).casefold()
        gender = str(getattr(voice, "gender", "")).casefold()
        if gender == expected or any(hint in name for hint in hints):
            score = next(
                (len(preferred_names) - index for index, hint in enumerate(preferred_names) if hint in name),
                1 if gender == expected else 0,
            )
            candidates.append((score, voice))
    if candidates:
        return max(candidates, key=lambda item: item[0])[1]
    raise RuntimeError(
        f"No supported {expected} Windows speech voice is installed. "
        "NOVA will use its bundled offline male Piper voice when available."
    )


def installed_windows_voices():
    """Every Windows voice this PC has, as (id, name). Empty when there are none.

    Windows ships several, and the ones he adds himself (the Natural voices in
    Settings, Time and language) sound far better than the old desktop ones. Listing
    what is actually installed is the only honest way to offer a choice: a name
    guessed here would fail on his machine.
    """
    try:
        import pythoncom
        pythoncom.CoInitialize()
    except Exception:                                          # noqa: BLE001
        pythoncom = None
    try:
        import pyttsx3
        engine = pyttsx3.init(driverName="sapi5")
        found = []
        for voice in engine.getProperty("voices") or []:
            identifier = str(getattr(voice, "id", "") or "")
            name = str(getattr(voice, "name", "") or identifier)
            if identifier:
                found.append((identifier, name))
        try:
            engine.stop()
        except Exception:                                      # noqa: BLE001
            pass
        return found
    except Exception:                                          # noqa: BLE001
        return []
    finally:
        if pythoncom is not None:
            try:
                pythoncom.CoUninitialize()
            except Exception:                                  # noqa: BLE001
                pass


def bundled_voice_path() -> Path:
    """Resolve the voice model both in source checkouts and PyInstaller builds."""
    return Path(__file__).resolve().parents[1] / "assets" / "voices" / VOICE_MODEL_NAME


def _load_piper_voice():
    model_path = bundled_voice_path()
    if not model_path.is_file():
        raise FileNotFoundError(
            "The bundled Piper male voice is missing. Reinstall NOVA using the latest installer."
        )
    cache_key = str(model_path.resolve())
    with _VOICE_LOCK:
        voice = _VOICE_CACHE.get(cache_key)
        if voice is None:
            from piper_tts import PiperVoice
            voice = PiperVoice.load(cache_key)
            _VOICE_CACHE[cache_key] = voice
        return voice


def warm_piper_voice():
    """Load the neural voice once in the background so later replies start faster."""
    _load_piper_voice()


class VoiceWarmupWorker(QThread):
    failed = Signal(str)

    def run(self):
        try:
            warm_piper_voice()
        except Exception as error:
            self.failed.emit(str(error)[:500])


def voice_id_for(preference: str, saved_id: str = "") -> str:
    """Which voice name to hand the speech worker, given the chosen output.

    `saved_id` is a Windows SAPI name from Settings. Only the Windows path can use
    one: the online voice takes names like en-IN-NeerjaNeural, and handing it
    "Microsoft David Desktop" makes it fail and fall back. So the online path is
    always asked for its own default voice.
    """
    chosen = str(preference or "").strip()
    if chosen == "ultron":
        # Its own voice name, not a Windows one.
        return ""
    if chosen in ("neural", "kokoro"):
        # Neither takes a Windows SAPI name: the online voice has its own list, and
        # Kokoro's names are its own (bm_george and the rest). An empty string means
        # "use that engine's default", which is what he asked for.
        return "" if chosen == "neural" else _kokoro_voice(saved_id)
    return str(saved_id or "").strip()


def _kokoro_voice(saved_id: str = "") -> str:
    """A Kokoro voice name from settings, or OpenUltron's default."""
    from app.voice import kokoro_voice

    name = str(saved_id or "").strip()
    return name if name in kokoro_voice.VOICES else kokoro_voice.DEFAULT_VOICE


class SpeechWorker(QThread):
    failed = Signal(str)
    # Said once when the neural voice could not be used, so the UI can show why the
    # offline voice is speaking instead of leaving him guessing.
    fell_back = Signal(str)

    def __init__(self, text, voice_preference="piper", parent=None, voice_id=""):
        super().__init__(parent)
        self.text = str(text or "").strip()[:2500]
        self.voice_preference = str(voice_preference or "piper")
        # A specific installed Windows voice, chosen in Settings. Empty means the
        # automatic male choice.
        self.voice_id = str(voice_id or "")
        self._stop_requested = Event()
        # Set when the neural voice was asked for but the offline one spoke.
        self.used_offline_fallback = False

    def stop(self):
        self._stop_requested.set()
        self.requestInterruption()
        try:
            import sounddevice as sd
            sd.stop()
        except Exception:
            pass

    def run(self):
        if not self.text:
            return
        try:
            if self.voice_preference == "elevenlabs":
                # Optional cloud voice. Without a key, or if the call fails, this
                # falls back to exactly the offline path it used before.
                try:
                    self._speak_elevenlabs()
                except Exception as cloud_error:
                    if self._stop_requested.is_set():
                        return
                    try:
                        self._speak_piper()
                    except Exception as piper_error:
                        try:
                            self._speak_windows_male()
                        except Exception as fallback_error:
                            raise RuntimeError(
                                "ElevenLabs speech failed: " + str(cloud_error)[:200]
                                + ". Offline Piper failed: " + str(piper_error)[:200]
                                + ". Windows male fallback also failed: "
                                + str(fallback_error)[:200]
                            ) from fallback_error
            elif self.voice_preference == "ultron":
                # The voice OpenUltron's orb speaks with: Edge Christopher with its
                # metallic chain. It needs the internet, so a failure here is not the
                # end of the sentence: Kokoro speaks next, then Piper, then Windows.
                from app.voice import ultron_voice

                try:
                    ultron_voice.speak(self.text, stop=self._stop_requested.is_set)
                except Exception as ultron_error:                 # noqa: BLE001
                    if self._stop_requested.is_set():
                        return
                    self.used_offline_fallback = True
                    self.fell_back.emit(str(ultron_error)[:200])
                    try:
                        self._speak_kokoro()
                    except Exception as kokoro_error:
                        try:
                            self._speak_piper()
                        except Exception as piper_error:
                            try:
                                self._speak_windows_male()
                            except Exception as fallback_error:
                                raise RuntimeError(
                                    "Ultron voice failed: " + str(ultron_error)[:120]
                                    + ". Kokoro failed: " + str(kokoro_error)[:120]
                                    + ". Piper failed: " + str(piper_error)[:120]
                                    + ". Windows male failed: "
                                    + str(fallback_error)[:120]
                                ) from fallback_error
            elif self.voice_preference == "kokoro":
                # OpenUltron's voice: the same engine, the same default voice, offline
                # and with no key. If it is not installed or cannot run, he is told and
                # the offline Piper voice speaks instead of silence.
                from app.voice import kokoro_voice

                try:
                    kokoro_voice.speak(
                        self.text, voice=self.voice_id or kokoro_voice.DEFAULT_VOICE,
                        stop=self._stop_requested.is_set)
                except Exception as kokoro_error:                # noqa: BLE001
                    if self._stop_requested.is_set():
                        return
                    self.used_offline_fallback = True
                    self.fell_back.emit(str(kokoro_error)[:200])
                    try:
                        self._speak_piper()
                    except Exception as piper_error:
                        try:
                            self._speak_windows_male()
                        except Exception as fallback_error:
                            raise RuntimeError(
                                "Kokoro voice failed: " + str(kokoro_error)[:160]
                                + ". Offline Piper failed: " + str(piper_error)[:160]
                                + ". Windows male fallback also failed: "
                                + str(fallback_error)[:160]
                            ) from fallback_error
            elif self.voice_preference == "neural":
                # The good voice, which needs the internet and no key at all. If it
                # cannot be had, he is told once and the offline voice speaks.
                from app.voice import neural_voice

                try:
                    if self._stop_requested.is_set():
                        return
                    neural_voice.speak(
                        self.text, voice=self.voice_id or neural_voice.DEFAULT_VOICE,
                        stop=self._stop_requested.is_set)
                except Exception as neural_error:                # noqa: BLE001
                    if self._stop_requested.is_set():
                        return
                    self.used_offline_fallback = True
                    self.fell_back.emit(str(neural_error)[:200])
                    try:
                        self._speak_piper()
                    except Exception as piper_error:
                        try:
                            self._speak_windows_male()
                        except Exception as fallback_error:
                            raise RuntimeError(
                                "Neural voice failed: " + str(neural_error)[:160]
                                + ". Offline Piper failed: " + str(piper_error)[:160]
                                + ". Windows male fallback also failed: "
                                + str(fallback_error)[:160]
                            ) from fallback_error
            elif self.voice_preference == "piper":
                try:
                    self._speak_piper()
                except Exception as piper_error:
                    if self._stop_requested.is_set():
                        return
                    try:
                        self._speak_windows_male()
                    except Exception as fallback_error:
                        raise RuntimeError(
                            "Offline Piper speech failed: "
                            + str(piper_error)[:240]
                            + ". Windows male fallback also failed: "
                            + str(fallback_error)[:240]
                        ) from fallback_error
            else:
                self._speak_windows_male()
        except Exception as error:
            self.failed.emit(str(error)[:700])

    def _speak_kokoro(self):
        from app.voice import kokoro_voice

        kokoro_voice.speak(self.text, voice=self.voice_id or kokoro_voice.DEFAULT_VOICE,
                           stop=self._stop_requested.is_set)

    def _speak_elevenlabs(self):
        import numpy as np
        import sounddevice as sd

        from app.voice.elevenlabs import synthesize

        audio = synthesize(self.text)
        if self._stop_requested.is_set() or not audio:
            return
        samples = np.frombuffer(audio, dtype=np.int16)
        if samples.size:
            sd.play(samples, samplerate=16000, blocking=True)

    def _speak_piper(self):
        import numpy as np
        import sounddevice as sd

        voice = _load_piper_voice()
        if self._stop_requested.is_set():
            return
        fd, wav_path = tempfile.mkstemp(prefix="nova-piper-", suffix=".wav")
        os.close(fd)
        try:
            with wave.open(wav_path, "wb") as wav_file:
                voice.synthesize_wav(self.text, wav_file)
            if self._stop_requested.is_set():
                return
            with wave.open(wav_path, "rb") as wav_file:
                channels = wav_file.getnchannels()
                sample_rate = wav_file.getframerate()
                sample_width = wav_file.getsampwidth()
                frames = wav_file.readframes(wav_file.getnframes())
            if sample_width != 2:
                raise RuntimeError("Piper returned an unsupported audio sample format.")
            audio = np.frombuffer(frames, dtype=np.int16)
            if channels > 1:
                audio = audio.reshape(-1, channels)
            if audio.size and not self._stop_requested.is_set():
                sd.play(audio, samplerate=sample_rate, blocking=True)
        finally:
            try:
                os.remove(wav_path)
            except OSError:
                pass

    def _speak_windows_male(self):
        pythoncom = None
        try:
            try:
                import pythoncom as com
                com.CoInitialize()
                pythoncom = com
            except ImportError:
                pass
            import pyttsx3
            engine = pyttsx3.init(driverName="sapi5")
            engine.setProperty("rate", 170)
            voices = engine.getProperty("voices") or []
            chosen = None
            if self.voice_id:
                chosen = next((voice for voice in voices
                               if str(getattr(voice, "id", "")) == self.voice_id), None)
            if chosen is None:
                chosen = select_voice(voices, "masculine")
            engine.setProperty("voice", chosen.id)
            engine.say(self.text)
            engine.startLoop(False)
            try:
                while engine.isBusy() and not self._stop_requested.is_set():
                    engine.iterate()
                    time.sleep(0.01)
            finally:
                engine.stop()
                engine.endLoop()
        finally:
            if pythoncom is not None:
                try:
                    pythoncom.CoUninitialize()
                except Exception:
                    pass
