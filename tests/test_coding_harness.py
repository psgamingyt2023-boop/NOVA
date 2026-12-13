"""The coding harness must prove its own honesty gate.

These tests run offline: a scripted stand-in plays the model, so what is under
test is the loop (map, edit, validate, verify, report), not a provider.
"""
import dataclasses
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import nova_coding as nc  # noqa: E402


CART_BUG = '''"""Cart maths."""


def line_total(item):
    return item["price"]


def total(items):
    return sum(line_total(i) for i in items)
'''

CART_TEST = '''import unittest

from shop.cart import total


class CartTest(unittest.TestCase):
    def test_total_respects_quantity(self):
        items = [{"price": 10, "qty": 2}, {"price": 5, "qty": 4}]
        self.assertEqual(total(items), 40)
'''

FIX = {
    "action": "edit_file",
    "args": {
        "path": "shop/cart.py",
        "find": 'def line_total(item):\n    return item["price"]\n',
        "replace": 'def line_total(item):\n    return item["price"] * item.get("qty", 1)\n',
    },
}


def _project(tmp_path):
    (tmp_path / "shop").mkdir()
    (tmp_path / "shop" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "shop" / "cart.py").write_text(CART_BUG, encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_cart.py").write_text(CART_TEST, encoding="utf-8")
    return tmp_path


class Script:
    def __init__(self, steps):
        self.steps = list(steps)
        self.index = 0
        self.seen = []

    def __call__(self, messages):
        last = str((messages[-1] if messages else {}).get("content") or "")
        if "Baseline verification" in last:
            return nc.Reply(text=json.dumps({"goal": "make the test pass",
                                             "steps": ["read", "fix", "verify"],
                                             "files": ["shop/cart.py"]}))
        self.seen.append(last[:200])
        step = self.steps[self.index] if self.index < len(self.steps) else {
            "action": "finish", "args": {"summary": "script exhausted"}}
        self.index += 1
        return nc.Reply(text=json.dumps(step))


def _coder(repo, script):
    config = dataclasses.replace(nc.Config(), provider="scripted", tool_mode="json",
                                 checkpoint=False, max_steps=10)
    client = nc.ModelClient(config)
    client.scripted_handlers.append(script)
    return nc.NOVACoder(repo=repo, config=config, client=client)


def test_harness_fixes_a_failing_test_and_verifies_it(tmp_path):
    repo = _project(tmp_path)
    script = Script([{"action": "read_file", "args": {"path": "shop/cart.py"}}, FIX])
    result = _coder(repo, script).run("Make the failing cart test pass")

    assert result.status == "ok"
    assert result.tests_before is not None and not result.tests_before.ok
    assert result.tests_after is not None and result.tests_after.ok
    assert [change.path for change in result.changes] == ["shop/cart.py"]
    assert 'item.get("qty", 1)' in (repo / "shop" / "cart.py").read_text(encoding="utf-8")
    assert result.as_brain_result()["status"] == "ok"


def test_success_without_edits_is_refused(tmp_path):
    repo = _project(tmp_path)
    script = Script([{"action": "finish", "args": {"summary": "all done"}}])
    result = _coder(repo, script).run("Make the failing cart test pass")

    assert result.status == "failed"
    assert "no files were changed" in result.error.lower()


def test_failing_tests_are_reported_as_failure(tmp_path):
    repo = _project(tmp_path)
    cosmetic = {"action": "edit_file", "args": {
        "path": "shop/cart.py", "find": '"""Cart maths."""',
        "replace": '"""Cart maths. Reviewed."""'}}
    script = Script([{"action": "read_file", "args": {"path": "shop/cart.py"}},
                     cosmetic, {"action": "finish", "args": {"summary": "fixed"}}])
    result = _coder(repo, script).run("Make the failing cart test pass")

    assert result.status == "failed"
    assert "test_total_respects_quantity" in result.tests_after.output
    assert "NOT DONE" in result.text


def test_no_test_command_means_unverified(tmp_path):
    repo = tmp_path
    (repo / "lib.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    script = Script([{"action": "read_file", "args": {"path": "lib.py"}},
                     {"action": "edit_file", "args": {
                         "path": "lib.py", "find": "    return 1",
                         "replace": "    return 2"}}])
    result = _coder(repo, script).run("Change the return value")

    assert result.status == "unverified"


def test_broken_edit_is_rejected_before_it_lands(tmp_path):
    repo = _project(tmp_path)
    broken = {"action": "edit_file", "args": {
        "path": "shop/cart.py", "find": 'return item["price"]',
        "replace": 'return item["price" * 2'}}
    script = Script([{"action": "read_file", "args": {"path": "shop/cart.py"}},
                     broken, FIX])
    result = _coder(repo, script).run("Make the failing cart test pass")

    assert result.status == "ok"
    assert 'return item["price" * 2' not in (repo / "shop" / "cart.py").read_text(encoding="utf-8")
    assert any("EDIT REJECTED" in seen for seen in script.seen)


def test_editing_an_unread_file_is_refused(tmp_path):
    repo = _project(tmp_path)
    script = Script([FIX])
    result = _coder(repo, script).run("Make the failing cart test pass")

    assert result.status == "failed"
    assert any("READ FIRST" in seen for seen in script.seen)


def test_path_escape_and_ambiguous_edits_are_refused(tmp_path):
    repo = _project(tmp_path)
    with pytest.raises(nc.HarnessError):
        nc.norm_rel("../../etc/passwd")

    config = nc.Config()
    engine = nc.EditEngine(repo, config, nc.Validator(config))
    with pytest.raises(nc.EditRejected):
        engine.replace("shop/cart.py", "return", "RETURN")
    assert "RETURN" not in (repo / "shop" / "cart.py").read_text(encoding="utf-8")


def test_command_policy_blocks_dangerous_and_offline_commands():
    config = nc.Config()
    assert nc.command_policy("rm -rf /", config) is not None
    assert nc.command_policy("pip install requests", config) is not None
    assert nc.command_policy("python -m pytest -q", config) is None


def test_selftest_suite_passes():
    # verbose=True so a failure on another platform names the checks that failed
    # instead of only "assert 1 == 0". The exit code is what is being tested.
    import contextlib
    import io

    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        code = nc.selftest(verbose=True)
    lines = output.getvalue().splitlines()
    detail = []
    for index, line in enumerate(lines):
        if line.startswith("FAIL"):
            detail.append(line + " :: " + " ".join(lines[index + 1:index + 2]).strip())
    assert code == 0, "the harness selftest failed: " + " | ".join(detail[:4])


# -- stop, safety floor, dependencies, background ---------------------------

class LoopForever:
    """A scripted model that never finishes, so stop() has something to stop."""

    def __init__(self):
        self.calls = 0

    def __call__(self, messages):
        import time
        last = str((messages[-1] if messages else {}).get("content") or "")
        if "Baseline verification" in last:
            return nc.Reply(text=json.dumps({"goal": "loop", "steps": ["read"],
                                             "files": []}))
        time.sleep(0.05)          # slow enough that a stop lands mid-run
        self.calls += 1
        return nc.Reply(text=json.dumps({"action": "read_file",
                                         "args": {"path": "shop/cart.py"}}))


def test_stop_lands_mid_run(tmp_path):
    import threading
    import time

    repo = _project(tmp_path)
    script = LoopForever()
    coder = _coder(repo, script)
    box = {}

    def work():
        box["result"] = coder.run("keep reading forever")

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    deadline = time.time() + 5
    while script.calls < 3 and time.time() < deadline:
        time.sleep(0.02)
    coder.harness.stop()
    thread.join(10)

    assert not thread.is_alive(), "the loop did not stop"
    result = box["result"]
    assert result.status == "failed"
    assert "stopped by the user" in result.error.lower()


def test_editing_outside_the_work_roots_is_refused(tmp_path):
    repo = _project(tmp_path)
    elsewhere = tmp_path / "not-the-project"
    elsewhere.mkdir()
    script = Script([{"action": "read_file", "args": {"path": "shop/cart.py"}}, FIX])
    coder = _coder(repo, script)
    coder.harness.cfg.work_roots = (str(elsewhere),)
    result = coder.run("Make the failing cart test pass")

    assert result.status == "failed"
    assert any("safety floor" in seen for seen in script.seen)
    assert 'item.get("qty", 1)' not in (repo / "shop" / "cart.py").read_text()


def test_dependency_manifest_detection(tmp_path):
    config = dataclasses.replace(nc.Config())
    (tmp_path / "requirements.txt").write_text("requests\n", encoding="utf-8")
    assert nc.Toolchain(tmp_path, config).dependency_manifest() == ("python", "requirements.txt")

    (tmp_path / "requirements.txt").unlink()
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "x"\ndependencies = ["requests"]\n', encoding="utf-8")
    assert nc.Toolchain(tmp_path, config).dependency_manifest() == ("python", "pyproject.toml")

    (tmp_path / "pyproject.toml").unlink()
    (tmp_path / "package.json").write_text('{"dependencies": {}}', encoding="utf-8")
    assert nc.Toolchain(tmp_path, config).dependency_manifest() == ("node", "package.json")

    (tmp_path / "package.json").unlink()
    assert nc.Toolchain(tmp_path, config).dependency_manifest() is None


def test_dependency_install_respects_the_switch(tmp_path):
    (tmp_path / "requirements.txt").write_text("requests\n", encoding="utf-8")
    config = dataclasses.replace(nc.Config(), allow_dependency_install=False)
    message = nc.Toolchain(tmp_path, config).ensure_dependencies()
    assert "disabled" in message.lower()


def test_missing_module_triggers_one_manifest_install(tmp_path):
    repo = tmp_path
    (repo / "shop").mkdir()
    (repo / "shop" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "shop" / "cart.py").write_text("def total(items):\n    return 0\n", encoding="utf-8")
    (repo / "requirements.txt").write_text("requests\n", encoding="utf-8")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_needs_dep.py").write_text(
        "import unittest\nimport definitely_not_installed_package\n\n\n"
        "class T(unittest.TestCase):\n    def test_x(self):\n        self.assertTrue(True)\n",
        encoding="utf-8")

    script = Script([{"action": "read_file", "args": {"path": "shop/cart.py"}},
                     {"action": "edit_file", "args": {
                         "path": "shop/cart.py", "find": "    return 0",
                         "replace": "    return 1"}}])
    coder = _coder(repo, script)
    calls = []
    coder.harness.toolchain.ensure_dependencies = (
        lambda cancel=None, progress=None: calls.append("install") or "Installed (stubbed)."
    )
    result = coder.run("Make the test pass")

    assert calls == ["install"]
    assert any(event["stage"] == "install" for event in result.events)
    assert result.status == "failed"      # the stub installed nothing, so the suite stays red


def test_background_run_reports_when_it_settles(tmp_path):
    repo = _project(tmp_path)
    script = Script([{"action": "read_file", "args": {"path": "shop/cart.py"}}, FIX])
    coder = _coder(repo, script)
    seen = []
    run = coder.background("Make the failing cart test pass",
                           on_finish=lambda result: seen.append(result.status),
                           on_event=lambda event: seen.append(event["stage"]))
    result = run.wait(60)

    assert result is not None and result.status == "ok"
    assert run.status()["state"] == "finished"
    assert "plan" in seen and "ok" in seen


def test_background_stop_is_honest(tmp_path):
    import time

    repo = _project(tmp_path)
    coder = _coder(repo, LoopForever())
    run = coder.background("keep reading forever")
    deadline = time.time() + 5
    while run.status()["events"] < 3 and time.time() < deadline:
        time.sleep(0.02)
    run.stop()
    result = run.wait(15)

    assert run.status()["state"] == "stopped"
    assert result is not None and result.status == "failed"
