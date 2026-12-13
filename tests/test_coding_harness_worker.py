"""The Qt worker must stream live events and land a stop mid-run."""
import dataclasses
import json
import os
import time

import pytest

pytest.importorskip("PySide6")

# A QApplication (not just QCoreApplication) so the widget tests that run later
# in the same process have one; creating a widget without it aborts Qt.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


def _application():
    return QApplication.instance() or QApplication([])

import nova_coding as nc  # noqa: E402
import app.coding.harness_worker as harness_worker  # noqa: E402


CART_BUG = 'def line_total(item):\n    return item["price"]\n'
CART_TEST = (
    "import unittest\n\nfrom shop.cart import line_total\n\n\n"
    "class CartTest(unittest.TestCase):\n"
    "    def test_line_total(self):\n"
    "        self.assertEqual(line_total({'price': 10, 'qty': 2}), 20)\n"
)
FIX = {"action": "edit_file", "args": {
    "path": "shop/cart.py",
    "find": 'def line_total(item):\n    return item["price"]\n',
    "replace": 'def line_total(item):\n    return item["price"] * item.get("qty", 1)\n'}}


def _project(tmp_path):
    (tmp_path / "shop").mkdir()
    (tmp_path / "shop" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "shop" / "cart.py").write_text(CART_BUG, encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_cart.py").write_text(CART_TEST, encoding="utf-8")
    return tmp_path


def _scripted(steps):
    class Script:
        def __init__(self):
            self.index = 0

        def __call__(self, messages):
            last = str((messages[-1] if messages else {}).get("content") or "")
            if "Baseline verification" in last:
                return nc.Reply(text=json.dumps({"goal": "fix", "steps": ["read"],
                                                 "files": ["shop/cart.py"]}))
            time.sleep(0.02)
            step = steps[self.index] if self.index < len(steps) else {
                "action": "finish", "args": {"summary": "done"}}
            self.index += 1
            return nc.Reply(text=json.dumps(step))
    return Script()


def _factory(steps, monkeypatch):
    script = _scripted(steps)

    def build(**kwargs):
        config = dataclasses.replace(nc.Config(), provider="scripted", tool_mode="json",
                                     checkpoint=False, max_steps=8)
        client = nc.ModelClient(config)
        client.scripted_handlers.append(script)
        return nc.NOVACoder(repo=kwargs["repo"], config=config, client=client,
                            on_event=kwargs.get("on_event"))

    monkeypatch.setattr(harness_worker, "NOVACoder", build)
    return script


def _run(worker, timeout_ms=60000):
    worker.start()
    loop = QEventLoop()
    worker.finished.connect(loop.quit)
    QTimer.singleShot(timeout_ms, loop.quit)
    loop.exec()


def test_worker_streams_events_and_reports_verified(tmp_path, monkeypatch):
    _application()
    repo = _project(tmp_path)
    _factory([{"action": "read_file", "args": {"path": "shop/cart.py"}}, FIX], monkeypatch)

    worker = harness_worker.CodeHarnessWorker(str(repo), "fix the cart total")
    events, results = [], []
    worker.event.connect(events.append)
    worker.completed.connect(results.append)
    _run(worker)

    assert results and results[0].status == "ok"
    stages = [event["stage"] for event in events]
    assert "map" in stages and "plan" in stages and "act" in stages and "tests" in stages
    assert any(event.get("target") for event in events)


def test_worker_stop_lands_mid_run(tmp_path, monkeypatch):
    _application()
    repo = _project(tmp_path)
    loop_step = {"action": "read_file", "args": {"path": "shop/cart.py"}}
    _factory([loop_step] * 40, monkeypatch)

    worker = harness_worker.CodeHarnessWorker(str(repo), "keep reading")
    events, results = [], []
    worker.event.connect(events.append)
    worker.completed.connect(results.append)
    worker.start()
    deadline = time.time() + 10
    while len(events) < 3 and time.time() < deadline:
        QApplication.processEvents()
        time.sleep(0.02)
    worker.cancel()
    loop = QEventLoop()
    worker.finished.connect(loop.quit)
    QTimer.singleShot(20000, loop.quit)
    loop.exec()

    assert results, "the worker never reported a result"
    assert results[0].status == "failed"
    assert "stopped" in (results[0].error or "").lower()
