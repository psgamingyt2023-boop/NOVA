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
    assert nc.selftest(verbose=False) == 0
