"""The audit log must be readable, complete and free of secrets."""
import json

from app.core.audit_log import AuditLog, redact


def test_records_a_readable_line_and_a_json_record(tmp_path):
    log = AuditLog(tmp_path)
    log.record("open_app", "notepad", decision="confirm", route="spoken",
               detail="user said yes")

    text = log.path.read_text(encoding="utf-8").splitlines()
    assert len(text) == 1
    assert "open_app" in text[0] and "notepad" in text[0]
    assert "confirm" in text[0] and "spoken" in text[0]

    records = [json.loads(line) for line in
               log.json_path.read_text(encoding="utf-8").splitlines()]
    assert records[0]["action"] == "open_app"
    assert records[0]["decision"] == "confirm"
    assert records[0]["route"] == "spoken"


def test_secrets_never_reach_the_log(tmp_path):
    log = AuditLog(tmp_path)
    log.record("run_command",
               "export GITHUB_TOKEN=ghp_abcdefghijklmnop && curl -H 'Authorization: "
               "Bearer abcdefghijklmnop' https://x",
               decision="deny", route="policy", detail="api_key=sk-abcdefgh12345678")
    written = log.path.read_text(encoding="utf-8") + \
        log.json_path.read_text(encoding="utf-8")

    for secret in ("ghp_abcdefghijklmnop", "sk-abcdefgh12345678",
                   "Bearer abcdefghijklmnop"):
        assert secret not in written
    assert "[redacted" in written


def test_redact_handles_common_shapes():
    assert "sk-" not in redact("key sk-abcdefgh12345678")
    assert "ghp_" not in redact("ghp_abcdefgh12345678")
    assert "hunter2" not in redact("password=hunter2")
    assert redact("") == ""


def test_tail_and_recent_report_the_latest(tmp_path):
    log = AuditLog(tmp_path)
    for index in range(5):
        log.record("action", f"target-{index}")
    assert len(log.tail(3)) == 3
    assert "target-4" in log.tail(1)[0]
    assert [record["target"] for record in log.recent(2)] == ["target-3", "target-4"]


def test_rotation_keeps_the_previous_file(tmp_path):
    import app.core.audit_log as module

    log = AuditLog(tmp_path)
    log.record("first", "one")
    original = module.MAX_BYTES
    module.MAX_BYTES = 1
    try:
        log.record("second", "two")
    finally:
        module.MAX_BYTES = original
    assert log.path.with_suffix(".log.1").exists()
    assert "first" in log.path.with_suffix(".log.1").read_text(encoding="utf-8")
