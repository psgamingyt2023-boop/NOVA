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
        body = self.detail.strip()
        if body and not body.endswith((".", "!", "?")):
            body += "."
        return head + (body + " " + self.action.strip()).strip()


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


# -- the live paths ----------------------------------------------------------
# Each of these exercises one thing NOVA actually does on his machine, rather
# than one thing it has configured. They are written to be handed a probe so the
# suite can drive them without a microphone, a screen or a key.


def check_named_provider(label, configured, row, alternative_ok=False,
                         add_action="Add a free key in Settings, then run the checks again."):
    """One provider by name: is the key there, and did it answer?

    A provider that is not connected is only a problem when nothing else is: two
    red rows for one working setup would teach him to ignore red rows.
    """
    if not configured:
        if alternative_ok:
            return Check(label, True, "Not connected; another provider is answering instead.")
        return Check(
            label, False, "No key is set, so NOVA cannot answer anything yet.", add_action)
    if row is None:
        return Check(
            label, False, "The key is set but the live call did not run.",
            "Run the checks again with an internet connection.",
        )
    ok = bool(row[1])
    detail = str(row[2] or "").strip()
    if ok:
        return Check(label, True, "Key accepted and answered" + ((" " + detail) if detail else "."))
    return Check(
        label, False, "The key was refused or unreachable: " + detail,
        "Check the key in Settings, and the internet connection.",
    )


def check_vision_key(provider):
    """Can NOVA read a screenshot at all?"""
    if provider:
        return Check("Screenshot reading", True, "Reading pictures with " + str(provider) + ".")
    return Check(
        "Screenshot reading", False,
        "No key that can see images is connected, so a dropped screenshot cannot be read.",
        "Add a free Gemini key in Settings, or an Anthropic or OpenAI key.",
    )


def check_screen_capture(capture=None):
    """Take one frame. This is the path the screenshot feature needs."""
    if capture is None:
        try:
            from app.platform.desktop_automation import capture_screen

            capture = capture_screen
        except Exception as error:                             # noqa: BLE001
            return Check(
                "Screen capture", False, "The screen capture tool did not load: " + str(error),
                "Reinstall NOVA, then run the checks again.",
            )
    try:
        image = capture()
        width = int(getattr(image, "width", 0) or 0)
        height = int(getattr(image, "height", 0) or 0)
    except Exception as error:                                 # noqa: BLE001
        return Check(
            "Screen capture", False, "NOVA could not take a picture of the screen: " + str(error),
            "On Windows this needs a normal desktop session, not a locked screen.",
        )
    if width <= 0 or height <= 0:
        return Check(
            "Screen capture", False, "The screen came back empty.",
            "Unlock the PC, then run the checks again.",
        )
    return Check("Screen capture", True, "Captured a frame at %dx%d." % (width, height))


def check_pc_control(probe=None):
    """Can NOVA actually drive the mouse and keyboard on this desktop?"""
    if probe is None:
        def probe():
            import pyautogui

            point = pyautogui.position()
            size = pyautogui.size()
            return (True, "Mouse and keyboard are reachable; the screen is %dx%d."
                    % (int(size[0]), int(size[1])))

    try:
        ok, detail = probe()
    except Exception as error:                                 # noqa: BLE001
        return Check(
            "PC control", False, "NOVA cannot reach the mouse and keyboard: " + str(error),
            "Install the automation components in Settings > Advanced, and allow desktop apps "
            "in Settings > Privacy & security.",
        )
    if ok:
        return Check("PC control", True, detail)
    return Check(
        "PC control", False, detail or "The desktop did not answer.",
        "Unlock the PC and try again; automation cannot run on a locked screen.",
    )


def check_calendar(source, reader=None, today=None):
    """The morning brief's calendar: set up, and readable."""
    source = str(source or "").strip()
    if not source:
        return Check(
            "Calendar feed", False,
            "No calendar is connected, so the morning brief has no diary to read.",
            "Export your calendar as an .ics file, or copy its https feed, and run "
            "/brief source <file or link>.",
        )
    if reader is None:
        from app.core.brief import read_calendar as reader  # noqa: N813
    try:
        events = reader(source, today) if today is not None else reader(source)
    except TypeError:
        events = reader(source)
    except Exception as error:                                 # noqa: BLE001
        return Check(
            "Calendar feed", False, "The calendar could not be read: " + str(error),
            "Check that the file still exists, or that the link still opens in a browser.",
        )
    if not events:
        return Check(
            "Calendar feed", True,
            "The calendar opened and has nothing on it today, so tomorrow's brief will say so.",
        )
    return Check("Calendar feed", True, "Read %d event(s) for today." % len(events))


def check_voice_out(voice_model=None, sapi_voices=None, elevenlabs=None, preference=""):
    """Speech out: the offline voice, and the cloud voice when a key is present."""
    local = check_speakers(voice_model=voice_model, sapi_voices=sapi_voices)
    if elevenlabs is None:
        try:
            from app.voice.elevenlabs import elevenlabs_configured as elevenlabs
        except Exception:                                      # noqa: BLE001
            elevenlabs = lambda: False                         # noqa: E731
    try:
        cloud = bool(elevenlabs())
    except Exception:                                          # noqa: BLE001
        cloud = False
    chosen = str(preference or "").strip()
    if local.ok and cloud:
        return Check("Voice out", True, local.detail + " ElevenLabs is also configured.")
    if local.ok:
        return Check("Voice out", True, local.detail)
    if cloud:
        return Check(
            "Voice out", True,
            "No offline voice, but ElevenLabs is configured, so speech uses the cloud voice.",
        )
    return Check(
        "Voice out", False, local.detail,
        local.action or "Install the bundled voice in Settings > Advanced.",
    )


def check_local_brain(ready, status_line=""):
    """NOVA's own model: installed, or a one-time download away from working."""
    if ready:
        return Check("NOVA's own brain", True, status_line or "The offline model is installed.")
    return Check(
        "NOVA's own brain", False,
        "No offline model yet, so NOVA needs a key to talk at all.",
        "Install it once in Settings, about 1 GB, and then no key is needed.",
    )


def run_diagnostics(*, status=None, provider_rows=None, vision=None, capture=None,
                    control=None, calendar_source=None, calendar_reader=None,
                    voice_model=None, sapi_voices=None, elevenlabs=None,
                    phrase=None, model_dir=None, memory_path=None,
                    personal_path=None, today=None, microphone_probe=None,
                    local_brain_ready=None, local_brain_line=""):
    """Every live path, in the order a person would want to fix them."""
    if status is None:
        from app.intelligence.providers import provider_status

        status = provider_status()
    rows = {}
    for row in provider_rows or []:
        if row:
            rows[str(row[0]).casefold()] = row
    if vision is None:
        try:
            from app.intelligence.vision import vision_provider

            vision = vision_provider()
        except Exception:                                      # noqa: BLE001
            vision = ""

    any_provider = bool(
        status.get("groq_configured") or status.get("gemini_configured")
        or status.get("openrouter_configured")
        or (status.get("local_llama_enabled") and status.get("local_llama_available"))
    )
    checks = [
        check_named_provider(
            "Groq key", status.get("groq_configured"), rows.get("groq"),
            alternative_ok=any_provider,
            add_action="Add a free Groq key in Settings, no card needed."),
        check_named_provider(
            "Google AI Studio key", status.get("gemini_configured"), rows.get("gemini"),
            alternative_ok=any_provider,
            add_action="Add a free Google AI Studio key in Settings, or fix the one there."),
    ]
    if status.get("openrouter_configured"):
        checks.append(check_named_provider("OpenRouter key", True, rows.get("openrouter")))
    if local_brain_ready is None:
        try:
            from app.intelligence import local_brain

            local_brain_ready = bool(local_brain.installed_model()
                                     and local_brain.server_installed())
            local_brain_line = local_brain.status_line()
        except Exception:                                      # noqa: BLE001
            local_brain_ready, local_brain_line = False, ""
    checks.extend([
        check_local_brain(local_brain_ready, local_brain_line),
        check_vision_key(vision),
        check_microphone(probe=microphone_probe or (lambda: _probe_microphone())),
        check_wake_phrase(phrase, model_dir),
        check_screen_capture(capture),
        check_pc_control(control),
        check_calendar(calendar_source, calendar_reader, today),
        check_voice_out(voice_model, sapi_voices, elevenlabs),
    ])
    if memory_path:
        checks.append(check_memory(memory_path, personal_path))
    return checks


def _probe_microphone():
    """Open the default input for a moment. Silence is not a failure."""
    import sounddevice as sd

    info = sd.query_devices(None, "input")
    channels = int(info.get("max_input_channels", 0))
    if channels < 1:
        return (False, "The default device has no input.")
    samplerate = int(info.get("default_samplerate") or 16000)
    stream = sd.InputStream(channels=1, samplerate=samplerate, blocksize=1024)
    try:
        stream.start()
        stream.stop()
    finally:
        stream.close()
    return (True, "Opened: " + str(info.get("name") or "default input"))


def diagnostics_report(checks, version="", when=None):
    """The text he can paste back, one line per check."""
    from datetime import datetime

    stamp = (when or datetime.now()).strftime("%Y-%m-%d %H:%M")
    head = "NOVA " + (str(version) + " " if version else "") + "diagnostics · " + stamp
    lines = [head]
    passed = sum(1 for check in checks if check.ok)
    lines.append("%d of %d passed." % (passed, len(checks)))
    for check in checks:
        lines.append(check.line)
    return "\n".join(lines)
