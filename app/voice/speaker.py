"""Optional local Windows speech output with best-effort female voice selection."""
from PySide6.QtCore import QThread, Signal

FEMALE_VOICE_HINTS = (
    "female", "zira", "susan", "hazel", "aria", "jenny",
    "samantha", "heera", "kalpana", "neerja", "sonia",
)

class SpeechWorker(QThread):
    failed = Signal(str)

    def __init__(self, text, voice_preference="female", parent=None):
        super().__init__(parent)
        self.text = str(text)[:2500]
        self.voice_preference = voice_preference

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
            if self.voice_preference == "female":
                selected = None
                for voice in voices:
                    name = str(getattr(voice, "name", "")).lower()
                    gender = str(getattr(voice, "gender", "")).lower()
                    if gender == "female" or any(hint in name for hint in FEMALE_VOICE_HINTS):
                        selected = voice
                        break
                if selected is None:
                    raise RuntimeError(
                        "No installed female Windows speech voice was found. "
                        "Install a female voice in Windows Settings > Time & language > Speech, then restart NOVA."
                    )
                engine.setProperty("voice", selected.id)
            engine.say(self.text)
            engine.runAndWait()
            engine.stop()
        except Exception as error:
            self.failed.emit(str(error))
        finally:
            if pythoncom is not None:
                try:
                    pythoncom.CoUninitialize()
                except Exception:
                    pass
