"""A spoken yes answers a confirm. It never widens the floor, and silence is no."""
import pytest

from app.platform.safety_policy import CONFIRM, DENY, DESTRUCTIVE, SENSITIVE, Verdict
from app.voice.spoken_approval import SpokenApproval, parse_yes_no


@pytest.mark.parametrize("said", ["yes", "Yes please", "yeah", "do it", "go ahead",
                                  "haan", "haan kar do", "theek hai", "sure"])
def test_clear_yes(said):
    assert parse_yes_no(said) == "yes"


@pytest.mark.parametrize("said", ["no", "No.", "nope", "stop", "cancel",
                                  "nahi", "mat karo", "don't do it", "no, do it"])
def test_clear_no(said):
    assert parse_yes_no(said) == "no"


@pytest.mark.parametrize("said", ["", "   ", "maybe", "yes and no",
                                  "what do you think", "hmm"])
def test_ambiguous_is_not_a_yes(said):
    assert parse_yes_no(said) == "unclear"


class Recorder:
    def __init__(self, answers):
        self.answers = list(answers)
        self.spoken = []
        self.asked = 0

    def speak(self, text):
        self.spoken.append(text)

    def listen(self, timeout):
        self.asked += 1
        return self.answers.pop(0) if self.answers else None


def test_a_clear_yes_is_accepted():
    rec = Recorder(["yes"])
    assert SpokenApproval(rec.speak, rec.listen).confirm("open app", "notepad")
    assert rec.asked == 1
    assert "notepad" in rec.spoken[0]


def test_a_clear_no_is_respected():
    rec = Recorder(["no"])
    assert not SpokenApproval(rec.speak, rec.listen).confirm("delete file", "notes.txt")
    assert rec.asked == 1


def test_unclear_asks_once_more_then_defaults_to_no():
    rec = Recorder(["maybe", "hmm"])
    assert not SpokenApproval(rec.speak, rec.listen).confirm("type text", "hello")
    assert rec.asked == 2
    assert any("did not get a clear yes" in line for line in rec.spoken)


def test_silence_is_a_no():
    rec = Recorder([])
    assert not SpokenApproval(rec.speak, rec.listen).confirm("click", "10,20")
    assert rec.asked == 2


def test_unclear_then_yes_is_accepted():
    rec = Recorder(["what", "yes"])
    assert SpokenApproval(rec.speak, rec.listen).confirm("open app", "calculator")


def test_a_spoken_yes_can_never_widen_the_floor():
    rec = Recorder(["yes", "yes"])
    denied = Verdict(DENY, DESTRUCTIVE, "registry writes", "reg add HKLM")
    assert not SpokenApproval(rec.speak, rec.listen).confirm("reg add", "HKLM",
                                                            verdict=denied)
    assert rec.asked == 0, "a denied action must not even be offered to the user"
    assert any("blocked" in line for line in rec.spoken)


def test_a_confirm_verdict_is_asked_normally():
    rec = Recorder(["yes"])
    confirmable = Verdict(CONFIRM, SENSITIVE, "installs software", "npm install")
    assert SpokenApproval(rec.speak, rec.listen).confirm(
        "npm install", "package.json", verdict=confirmable
    )


def test_every_decision_is_written_to_the_audit_log(tmp_path):
    from app.core.audit_log import AuditLog

    audit = AuditLog(tmp_path)
    rec = Recorder(["no"])
    SpokenApproval(rec.speak, rec.listen, audit=audit).confirm("delete file", "a.txt")
    line = audit.path.read_text(encoding="utf-8")
    assert "delete file" in line and "spoken" in line and "deny" in line
