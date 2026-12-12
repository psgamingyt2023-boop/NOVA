"""The live code view: real streamed deltas, real diffs, real command output.

Two halves. The first half proves the wire: server-sent events from a real local
HTTP server turn into callbacks and a parsed Reply, and a harness edit emits the
diff that actually landed. The second half proves the panes: text arrives
character by character with the caret at the end, the file name follows the run,
and the diff pane shows the real change.
"""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

import nova_coding
from app.coding.stream_decode import CodeFragmentDecoder


# ---------------------------------------------------------------- decoder
def test_decoder_returns_code_as_it_arrives_and_resolves_escapes():
    decoder = CodeFragmentDecoder()
    pieces = ['{"path": "app/ma', 'in.py", "content": "def f():\\n    ret',
              'urn 1\\n"', "}"]
    out = "".join(decoder.feed(piece) for piece in pieces)
    assert out == "def f():\n    return 1\n"
    assert decoder.path() == "app/main.py"


def test_decoder_waits_for_a_split_escape_instead_of_guessing():
    decoder = CodeFragmentDecoder()
    assert decoder.feed('{"path": "a.py", "content": "one\\') == "one"
    # The rest of the escape arrives next; nothing was invented in between.
    assert decoder.feed('ntwo"}') == "\ntwo"


def test_decoder_handles_edit_file_replace_field():
    decoder = CodeFragmentDecoder()
    text = decoder.feed('{"path": "b.py", "find": "x", "replace": "y = 2\\n"}')
    assert text == "y = 2\n"


def test_decoder_stops_at_the_end_of_the_value():
    decoder = CodeFragmentDecoder()
    decoder.feed('{"content": "abc", "other": "ignored"}')
    assert decoder.feed('"still ignored"}') == ""


def test_decoder_ignores_objects_without_a_code_field():
    decoder = CodeFragmentDecoder()
    assert decoder.feed('{"path": "c.py", "start": 1}') == ""


# ------------------------------------------------------- real SSE streaming
class _SSEHandler(BaseHTTPRequestHandler):
    body = b""
    seen = {}

    def do_POST(self):                                  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        _SSEHandler.seen["payload"] = json.loads(self.rfile.read(length) or b"{}")
        _SSEHandler.seen["auth"] = self.headers.get("Authorization")
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for chunk in _SSEHandler.body:
            self.wfile.write(chunk)
            self.wfile.flush()

    def log_message(self, *args):                       # keep pytest quiet
        return


@pytest.fixture()
def sse_server():
    server = HTTPServer(("127.0.0.1", 0), _SSEHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}/v1"
    server.shutdown()
    server.server_close()


def _sse(*events):
    out = []
    for event in events:
        out.append(b"data: " + json.dumps(event).encode("utf-8") + b"\n\n")
    out.append(b"data: [DONE]\n\n")
    return out


def test_model_client_streams_deltas_and_tool_calls_from_a_real_socket(sse_server, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    _SSEHandler.body = _sse(
        {"choices": [{"delta": {"content": "Read"}}]},
        {"choices": [{"delta": {"content": "ing it."}}]},
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "call_1",
                                                "function": {"name": "read_file",
                                                             "arguments": '{"path": '}}]}}]},
        {"choices": [{"delta": {"tool_calls": [{"index": 0,
                                                "function": {"arguments": '"a.py"}'}}]}}]},
        {"usage": {"prompt_tokens": 11, "completion_tokens": 4}},
    )
    deltas, tool_fragments = [], []
    cfg = nova_coding.Config(provider="openai", base_url=sse_server,
                             api_key_env="GROQ_API_KEY", model="test-model",
                             on_delta=deltas.append,
                             on_tool_delta=lambda frag, index, started:
                                 tool_fragments.append((frag, index, started)))
    reply = nova_coding.ModelClient(cfg).complete([{"role": "user", "content": "go"}])

    assert deltas == ["Read", "ing it."]
    assert reply.text == "Reading it."
    assert reply.tool_calls == [{"id": "call_1", "name": "read_file",
                                 "arguments": {"path": "a.py"}}]
    assert _SSEHandler.seen["payload"]["stream"] is True
    assert _SSEHandler.seen["auth"] == "Bearer test-key"
    assert tool_fragments[0][2] is True          # first fragment of the call
    assert "".join(frag for frag, _, _ in tool_fragments) == '{"path": "a.py"}'


def test_without_a_delta_callback_the_client_does_not_stream(sse_server, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    _SSEHandler.body = _sse({"choices": [{"delta": {"content": "x"}}]})
    cfg = nova_coding.Config(provider="openai", base_url=sse_server,
                             api_key_env="GROQ_API_KEY", model="test-model")
    with pytest.raises(Exception):
        # A plain JSON reader cannot parse event-stream framing, which is the
        # point: streaming only happens when something is listening.
        nova_coding.ModelClient(cfg).complete([{"role": "user", "content": "go"}])
    assert "stream" not in _SSEHandler.seen["payload"]


# ------------------------------------------------- the harness reports a diff
def _scripted_coder(root: Path, steps, **overrides):
    cfg = nova_coding.Config(provider="scripted", tool_mode="json", checkpoint=False,
                             verify_before_edit=True, max_steps=8)
    if overrides:
        import dataclasses
        cfg = dataclasses.replace(cfg, **overrides)
    client = nova_coding.ModelClient(cfg)
    client.scripted_handlers.append(nova_coding._Script(steps))
    return nova_coding.NOVACoder(repo=root, config=cfg, client=client)


def test_harness_emits_the_diff_that_landed_and_the_command_output(tmp_path):
    project = nova_coding._fixture(tmp_path / "proj")
    edit = {
        "action": "edit_file",
        "args": {
            "path": "shop/cart.py",
            "find": 'def line_total(item):\n    return item["price"]\n',
            "replace": 'def line_total(item):\n    return item["price"] * item.get("qty", 1)\n',
        },
    }
    events = []
    coder = _scripted_coder(
        project,
        [{"action": "read_file", "args": {"path": "shop/cart.py"}}, edit],
    )
    coder.harness.on_event = events.append
    coder.run("Make the failing cart test pass")

    edits = [e for e in events if e["stage"] == "edit"]
    assert edits, [e["stage"] for e in events]
    landed = edits[-1]
    assert landed["path"] == "shop/cart.py"
    assert landed["action"] == "updated"
    assert landed["added"] >= 1 and landed["removed"] >= 1
    assert landed["diff"].startswith("--- a/shop/cart.py")
    assert '+    return item["price"] * item.get("qty", 1)' in landed["diff"]
    assert '-    return item["price"]' in landed["diff"]
    # The content is the file as it is on disk after the edit, not a guess.
    assert 'item.get("qty", 1)' in landed["content"]

    outputs = [e for e in events if e.get("stage") == "tests" and e.get("output")]
    assert outputs, "the test run must report what the command printed"


def test_created_file_reports_every_line_as_added(tmp_path):
    project = tmp_path / "fresh"
    project.mkdir()
    (project / "README.md").write_text("hi\n", encoding="utf-8")
    events = []
    coder = _scripted_coder(project, [{
        "action": "write_file",
        "args": {"path": "app/new.py", "content": "x = 1\ny = 2\n"},
    }])
    coder.harness.on_event = events.append
    coder.run("add a module")
    landed = [e for e in events if e["stage"] == "edit"][-1]
    assert landed["action"] == "created"
    assert landed["diff"] == "+x = 1\n+y = 2\n"
    assert landed["content"] == "x = 1\ny = 2\n"


# ------------------------------------------------------------- the panes
def test_view_streams_code_character_by_character_with_the_caret_at_the_end():
    from PySide6.QtWidgets import QApplication
    from app.ui.code_stream import CodeStreamView

    app = QApplication.instance() or QApplication([])
    view = CodeStreamView()
    view.reset("fix the cart")
    for piece in ["def ", "line_", "total(", "item):\n", "    return 1\n"]:
        view.append_code(piece)
        assert view.editor.text().endswith(piece)
    assert view.editor.text() == "def line_total(item):\n    return 1\n"
    assert view.editor.textCursor().position() == len(view.editor.text())
    view.close()
    app.processEvents()


def test_view_follows_the_file_the_run_is_writing():
    from PySide6.QtWidgets import QApplication
    from app.ui.code_stream import CodeStreamView

    app = QApplication.instance() or QApplication([])
    view = CodeStreamView()
    view.stream_file("app/main.py")
    view.append_code("print(1)\n")
    assert view.file_label.text() == "app/main.py"
    view.stream_file("app/other.py")
    assert view.file_label.text() == "app/other.py"
    assert view.editor.text() == ""          # a new file starts clean
    view.close()
    app.processEvents()


def test_view_shows_the_real_diff_not_a_retyped_file():
    from PySide6.QtWidgets import QApplication
    from app.ui.code_stream import CodeStreamView

    app = QApplication.instance() or QApplication([])
    view = CodeStreamView()
    diff = ("--- a/shop/cart.py\n+++ b/shop/cart.py\n@@ -1,2 +1,2 @@\n"
            '-    return item["price"]\n+    return item["price"] * item.get("qty", 1)\n')
    view.land_edit("shop/cart.py", "updated", diff,
                   'def line_total(item):\n    return item["price"] * item.get("qty", 1)\n',
                   added=1, removed=1)
    assert '-    return item["price"]' in view.diff.toPlainText()
    assert '+    return item["price"] * item.get("qty", 1)' in view.diff.toPlainText()
    # The editor is reset to the file on disk, because the stream and the file
    # disagreed (the stream carried nothing here).
    assert 'item.get("qty", 1)' in view.editor.text()
    assert "shop/cart.py" in view.file_label.text()
    view.close()
    app.processEvents()


def test_view_keeps_activity_and_command_output_in_the_same_workspace():
    from PySide6.QtWidgets import QApplication
    from app.ui.code_stream import CodeStreamView

    app = QApplication.instance() or QApplication([])
    view = CodeStreamView()
    view.add_activity("Editing · shop/cart.py")
    view.add_output("2 passed in 0.11s")
    assert view.activity.count() == 1
    assert "2 passed" in view.output.toPlainText()
    view.finish("Verified · tests pass")
    assert "Verified" in view.status_label.text()
    view.close()
    app.processEvents()
