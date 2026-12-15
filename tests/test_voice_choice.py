"""A better-sounding voice: list what is installed, and speak with the chosen one."""
from app.voice import speaker


def test_the_voice_list_is_empty_rather_than_invented_when_none_exist(monkeypatch):
    def explode(*args, **kwargs):
        raise RuntimeError("no speech engine here")

    monkeypatch.setattr("builtins.__import__", explode)
    assert speaker.installed_windows_voices() == []


def test_the_chosen_voice_reaches_the_engine(monkeypatch):
    class Voice:
        def __init__(self, identifier, name):
            self.id = identifier
            self.name = name

    spoken = {}

    class Engine:
        def getProperty(self, name):
            return [Voice("HKEY/a", "Microsoft David"), Voice("HKEY/b", "Microsoft Ryan")]

        def setProperty(self, name, value):
            spoken[name] = value

        def say(self, text):
            spoken["text"] = text

        def startLoop(self, flag):
            return None

        def isBusy(self):
            return False

        def iterate(self):
            return None

        def stop(self):
            return None

        def endLoop(self):
            return None

    import sys
    import types

    fake_pyttsx3 = types.SimpleNamespace(init=lambda driverName=None: Engine())
    monkeypatch.setitem(sys.modules, "pyttsx3", fake_pyttsx3)

    worker = speaker.SpeechWorker("hello sir", "masculine", voice_id="HKEY/b")
    worker._speak_windows_male()
    assert spoken["voice"] == "HKEY/b"


def test_an_unknown_voice_falls_back_to_the_automatic_male_choice(monkeypatch):
    class Voice:
        def __init__(self, identifier, name, gender="male"):
            self.id = identifier
            self.name = name
            self.gender = gender

    spoken = {}

    class Engine:
        def getProperty(self, name):
            return [Voice("HKEY/a", "Microsoft David")]

        def setProperty(self, name, value):
            spoken[name] = value

        def say(self, text):
            spoken["text"] = text

        def startLoop(self, flag):
            return None

        def isBusy(self):
            return False

        def iterate(self):
            return None

        def stop(self):
            return None

        def endLoop(self):
            return None

    import sys
    import types

    monkeypatch.setitem(sys.modules, "pyttsx3",
                        types.SimpleNamespace(init=lambda driverName=None: Engine()))
    worker = speaker.SpeechWorker("hello sir", "masculine", voice_id="HKEY/gone")
    worker._speak_windows_male()
    assert spoken["voice"] == "HKEY/a"
