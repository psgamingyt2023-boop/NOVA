"""Optional local Windows speech output with explicit voice selection."""
from PySide6.QtCore import QThread, Signal
from threading import Event
import time

MALE_VOICE_HINTS = (
    "male", "david", "mark", "guy", "ryan", "james", "george",
    "daniel", "thomas", "aaron", "liam", "oliver",
)

FEMALE_VOICE_HINTS = (
    "female", "zira", "susan", "hazel", "aria", "jenny",
    "samantha", "heera", "kalpana", "neerja", "sonia",
)


def select_voice(voices, preference="female"):
    """Return a matching SAPI voice or fail clearly when the preference is unavailable."""
    if preference == "default":
        return None
    hints = MALE_VOICE_HINTS if preference == "masculine" else FEMALE_VOICE_HINTS
    expected = "male" if preference == "masculine" else "female"
    candidates = []
    preferred_names = (
        ("david", "mark", "guy", "ryan", "james", "george", "daniel", "thomas", "aaron", "liam", "oliver")
        if preference == "masculine"
        else ("zira", "susan", "hazel", "aria", "jenny", "samantha", "heera", "kalpana", "neerja", "sonia")
    )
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
        "Install a matching voice in Windows Settings > Time & language > Speech, "
        "or select Windows default voice in NOVA."
    )


class SpeechWorker(QThread):
    failed = Signal(str)

    def __init__(self, text, voice_preference="female", parent=None):
        super().__init__(parent)
        self.text = str(text)[:2500]
        self.voice_preference = voice_preference
        self._stop_requested = Event()

    def stop(self):
        self._stop_requested.set()

    def run(self):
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
            engine.setProperty("rate", 178)
            voices = engine.getProperty("voices") or []
            selected = select_voice(voices, self.voice_preference)
            if selected is not None:
                engine.setProperty("voice", selected.id)
            engine.say(self.text)
            engine.startLoop(False)
            try:
                while engine.isBusy() and not self._stop_requested.is_set():
                    engine.iterate()
                    time.sleep(0.01)
            finally:
                engine.stop()
                engine.endLoop()
        except Exception as error:
            self.failed.emit(str(error))
        finally:
            if pythoncom is not None:
                try:
                    pythoncom.CoUninitialize()
                except Exception:
                    pass
