"""What NOVA checks about itself before he has to guess.

Every row answers one question with a green tick or a single line saying what to
do. The sentence he should never have to work out on his own: "Hey NOVA"
answered and nothing happened, because there was no key, or no microphone, or no
speech model.
"""
import logging
import sqlite3
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("NOVA.health")


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str
    action: str = ""

    @property
    def line(self):
        head = ("OK   " if self.ok else "FIX  ") + self.name + ": "
        if self.ok:
            return head + self.detail
        return head + (self.detail + " " + self.action).strip()


def check_key(status):
    """Is any AI key configured at all?"""
    if status.get("groq_configured"):
        return Check("AI key", True, "Groq key is set.")
    if status.get("gemini_configured"):
        return Check("AI key", True, "Gemini key is set.")
    if status.get("openrouter_configured"):
        return Check("AI key", True, "OpenRouter key is set.")
    if status.get("local_llama_enabled") and status.get("local_llama_available"):
        return Check("AI key", True, "No cloud key, using the local llama.cpp server.")
    return Check(
        "AI key", False, "No AI key yet, so NOVA cannot answer anything.",
        "Add a free Groq key in Settings, no card needed.",
    )


def check_model(ping):
    """One tiny live call: the key is present, but is it accepted and reachable?"""
    try:
        ok, detail = ping()
    except Exception as error:                                 # noqa: BLE001
        log.warning("Health ping raised: %s", error)
        return Check(
            "Model", False, "Could not reach the model provider: " + str(error),
            "Check the internet connection, then try again.",
        )
    if ok:
        return Check("Model", True, detail or "The model answered.")
    return Check("Model", False, detail, "Check the key in Settings.")


def check_microphone(devices=None, probe=None):
    """A device that exists, and, when asked, a device that actually opens."""
    if probe is not None:
        try:
            ok, detail = probe()
        except Exception as error:                             # noqa: BLE001
            return Check(
                "Microphone", False, "The microphone could not be opened: " + str(error),
                "Settings > Privacy & security > Microphone, allow desktop apps.",
            )
        return Check("Microphone", bool(ok), detail, "" if ok else
                     "Pick another input device in Settings > Advanced.")
    try:
        import sounddevice as sd

        info = sd.query_devices(None, "input")
        channels = int(info.get("max_input_channels", 0))
        if channels < 1:
            return Check("Microphone", False, "The default device has no input.",
                         "Pick another input device in Settings > Advanced.")
        return Check("Microphone", True, "Found: " + str(info.get("name") or "default input"))
    except Exception as error:                                 # noqa: BLE001
        return Check(
            "Microphone", False, "No microphone was found (" + str(error) + ").",
            "Plug one in, then check again.",
        )


def check_speakers(voice_model=None, sapi_voices=None):
    """A voice NOVA can actually speak with."""
    if voice_model and Path(voice_model).is_file():
        return Check("Speakers", True, "Bundled offline voice is installed.")
    if sapi_voices is None:
        # Asking Windows for its voices takes about a second, so it happens here,
        # inside the check, never on the UI thread.
        try:
            import pyttsx3

            engine = pyttsx3.init()
            sapi_voices = list(engine.getProperty("voices") or [])
            engine.stop()
        except Exception:                                  # noqa: BLE001
            sapi_voices = []
    if sapi_voices:
        return Check("Speakers", True, "Windows voices available: " + str(len(sapi_voices)))
    return Check(
        "Speakers", False, "No speech voice found, so NOVA can only write.",
        "Install the bundled voice in Settings > Advanced, or use text replies.",
    )


def check_wake_phrase(phrase, model_dir):
    """The wake phrase is set and the offline model it needs is present."""
    if not str(phrase or "").strip():
        return Check("Wake word", False, "No wake phrase is set.",
                     "Set one in Settings, for example hey nova.")
    if not model_dir or not (Path(model_dir) / "am").is_dir():
        return Check(
            "Wake word", False, 'The phrase "' + str(phrase) + '" is set, but the offline '
            "speech model is not installed, so NOVA cannot hear it.",
            "Install the speech model in Settings > Advanced.",
        )
    return Check("Wake word", True, 'Listening for "' + str(phrase) + '".')


def check_memory(path, personal_path=None):
    """Can NOVA actually write what it learns?"""
    targets = [path] + ([personal_path] if personal_path else [])
    for target in targets:
        try:
            folder = Path(target).parent
            folder.mkdir(parents=True, exist_ok=True)
            probe = folder / ".nova-write-test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
        except OSError as error:
            return Check(
                "Memory", False, "NOVA cannot write to " + str(Path(target).parent)
                + " (" + str(error) + ").",
                "Free up space or fix folder permissions, then check again.",
            )
        try:
            connection = sqlite3.connect(target, timeout=5)
            try:
                # SELECT 1 never touches the file, so it would call a corrupt
                # database healthy. Reading the schema does.
                connection.execute("SELECT count(*) FROM sqlite_master").fetchone()
            finally:
                connection.close()
        except sqlite3.DatabaseError as error:
            return Check(
                "Memory", False, "The memory file is unreadable (" + str(error) + ").",
                "It will be set aside on next launch and a clean one created.",
            )
    return Check("Memory", True, "Memory files are writable.")


def run_checks(status=None, ping=None, devices=None, probe=None, voice_model=None,
               sapi_voices=None, phrase=None, model_dir=None, memory_path=None,
               personal_path=None):
    """Every check, in the order a person would want to fix them."""
    if status is None:
        from app.intelligence.providers import provider_status

        status = provider_status()
    checks = [check_key(status)]
    if ping is not None:
        checks.append(check_model(ping))
    checks.append(check_microphone(devices=devices, probe=probe))
    checks.append(check_speakers(voice_model=voice_model, sapi_voices=sapi_voices))
    checks.append(check_wake_phrase(phrase, model_dir))
    if memory_path:
        checks.append(check_memory(memory_path, personal_path))
    return checks
