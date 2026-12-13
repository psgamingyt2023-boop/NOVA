"""From a description to something that runs, or an honest "it does not"."""
import json
import threading

from app.coding.app_builder import (
    AppBuilder, BuildPlan, choose_stack, looks_rendered, paid_dependency,
    parse_patch, parse_plan,
)

HELLO = '''import sys


def main():
    print("hello from the app")
    return 0


if __name__ == "__main__":
    sys.exit(main())
'''

WEB_OK = '''import http.server
import os
import socketserver


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"<html><body><h1>NOVA app is up</h1></body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


port = int(os.environ.get("PORT", "8000"))
with socketserver.TCPServer(("127.0.0.1", port), Handler) as httpd:
    httpd.serve_forever()
'''

WEB_EMPTY = '''import http.server
import os
import socketserver


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):
        pass


port = int(os.environ.get("PORT", "8000"))
with socketserver.TCPServer(("127.0.0.1", port), Handler) as httpd:
    httpd.serve_forever()
'''

BROKEN = "def main(:\n    print('broken')\n"


def _plan(stack="python", kind="exit", target="python main.py"):
    return json.dumps({
        "goal": "a tiny app", "stack": stack, "why": "smallest thing that works",
        "files": [{"path": "main.py", "purpose": "the app"}],
        "run_command": "python main.py",
        "verify": {"kind": kind, "target": target, "expect": ""},
        "dependencies": [], "steps": ["write it", "run it"],
        "limits": [],
    })


def _files(content, path="main.py"):
    return json.dumps({"files": [{"path": path, "content": content}]})


def test_a_python_app_is_built_and_proved_to_run(tmp_path):
    replies = [_plan(), _files(HELLO)]
    builder = AppBuilder(tmp_path, ask=lambda prompt: replies.pop(0))
    result = builder.build("a tiny python app that prints hello")
    assert result.status == "ok", result.summary()
    assert "exited 0" in result.verified
    assert result.files == ["main.py"]
    assert "To start it: python main.py" in result.summary()


def test_a_web_app_that_renders_is_verified(tmp_path):
    replies = [_plan(stack="web", kind="http", target=""), _files(WEB_OK)]
    builder = AppBuilder(tmp_path, ask=lambda prompt: replies.pop(0), timeout=20)
    result = builder.build("a small web page")
    assert result.status == "ok", result.summary()
    assert "rendered" in result.verified


def test_a_web_app_that_answers_nothing_is_not_done(tmp_path):
    replies = [_plan(stack="web", kind="http", target=""), _files(WEB_EMPTY),
               "not json at all", "still not json"]
    builder = AppBuilder(tmp_path, ask=lambda prompt: replies.pop(0), timeout=3)
    result = builder.build("a web page that renders nothing")
    assert result.status == "failed"
    assert result.error


def test_one_fix_round_can_make_it_run(tmp_path):
    patch = json.dumps({"find": "def main(:", "replace": "def main():",
                        "path": "main.py", "why": "fixed the syntax error"})
    replies = [_plan(), _files(BROKEN), patch]
    builder = AppBuilder(tmp_path, ask=lambda prompt: replies.pop(0), timeout=5)
    result = builder.build("an app with a typo")
    assert result.fixes, result.summary()
    assert result.status in ("ok", "failed")


def test_a_paid_service_is_named_and_left_unfinished(tmp_path):
    replies = [_plan(), _files(HELLO)]
    builder = AppBuilder(tmp_path, ask=lambda prompt: replies.pop(0))
    result = builder.build("a shop that takes payments with Stripe")
    assert any("stripe" in item.lower() for item in result.unfinished)


class _Image:
    def __init__(self, values=None):
        self._values = values if values is not None else list(range(0, 200, 3))

    def convert(self, mode):
        return self

    def resize(self, size):
        return self

    def getdata(self):
        return list(self._values)


class _Desktop:
    """A stand-in for the window layer, so each outcome can be tested anywhere."""

    def __init__(self, title="Notes", text="My notes app is running", image=None,
                 appears=True):
        self.title = title
        self.text = text
        self.image = image if image is not None else _Image()
        self.appears = appears

    def find_window(self, needle, timeout=None):
        if not self.appears:
            raise LookupError("no visible window matched")
        return self.title

    def activate(self, title):
        return "focused " + title

    def read_window_text(self, title):
        return self.text

    def screenshot(self, path):
        return {"path": str(path), "size": (1280, 720), "image": self.image}


def test_a_desktop_window_that_renders_is_verified(tmp_path):
    replies = [_plan(stack="desktop", kind="render", target=""), _files(HELLO)]
    builder = AppBuilder(tmp_path, ask=lambda prompt: replies.pop(0), desktop=_Desktop())
    result = builder.build("a desktop window app")
    assert result.status == "ok", result.summary()
    assert "drew something" in result.verified
    assert "window-check.png" in result.verified


def test_a_window_that_never_appears_stays_unverified(tmp_path):
    replies = [_plan(stack="desktop", kind="render", target=""), _files(HELLO)]
    builder = AppBuilder(tmp_path, ask=lambda prompt: replies.pop(0),
                         desktop=_Desktop(appears=False))
    result = builder.build("a desktop window app")
    assert result.status == "unverified"
    assert "no window" in result.verified


def test_a_window_showing_an_error_is_not_done(tmp_path):
    replies = [_plan(stack="desktop", kind="render", target=""), _files(HELLO),
               "no patch", "no patch", "no patch"]
    desktop = _Desktop(text="Traceback (most recent call last): ValueError")
    events = []
    builder = AppBuilder(tmp_path, ask=lambda prompt: replies.pop(0), desktop=desktop,
                         on_event=events.append)
    result = builder.build("a desktop window app")
    assert result.status == "failed"
    checks = [item["detail"] for item in events if item.get("stage") == "verify"]
    assert any("showed an error" in detail for detail in checks)


def test_a_blank_window_is_not_done(tmp_path):
    replies = [_plan(stack="desktop", kind="render", target=""), _files(HELLO),
               "no patch", "no patch", "no patch"]
    events = []
    builder = AppBuilder(tmp_path, ask=lambda prompt: replies.pop(0),
                         desktop=_Desktop(image=_Image([9] * 100)), on_event=events.append)
    result = builder.build("a desktop window app")
    assert result.status == "failed"
    checks = [item["detail"] for item in events if item.get("stage") == "verify"]
    assert any("drew nothing" in detail for detail in checks)


def test_a_plan_checked_over_http_is_started_even_if_it_calls_itself_python(tmp_path):
    plan = json.dumps({"goal": "a small page", "stack": "python", "why": "flask",
                       "files": [{"path": "main.py", "purpose": "server"}],
                       "run_command": "python main.py",
                       "verify": {"kind": "http", "target": "", "expect": ""},
                       "dependencies": [], "steps": [], "limits": []})
    replies = [plan, _files(WEB_OK)]
    builder = AppBuilder(tmp_path, ask=lambda prompt: replies.pop(0), timeout=20)
    result = builder.build("a small web page")
    assert result.status == "ok", result.summary()
    assert "rendered" in result.verified


def test_stop_before_it_starts_does_nothing(tmp_path):
    stop = threading.Event()
    stop.set()
    builder = AppBuilder(tmp_path, ask=lambda prompt: _plan(), stop_event=stop)
    result = builder.build("anything")
    assert result.status == "blocked"
    assert "Stopped" in result.error


def test_a_path_that_escapes_the_folder_is_refused(tmp_path):
    replies = [_plan(), _files("print('x')", path="../evil.py")]
    builder = AppBuilder(tmp_path, ask=lambda prompt: replies.pop(0))
    result = builder.build("an app that tries to escape")
    assert not (tmp_path.parent / "evil.py").exists()
    assert result.status == "failed"


def test_the_plan_screen_is_readable():
    plan = BuildPlan(goal="a notes app", stack="web", why="browser is enough",
                     files=[], run_command="python app.py", verify_kind="http",
                     verify_target="http://127.0.0.1:8000/", steps=["write", "run"],
                     limits=["no database server"])
    text = plan.render()
    assert "Goal: a notes app" in text
    assert "Stack: web" in text
    assert "Checked by: http" in text
    assert "Cannot be verified here" in text


def test_a_plan_without_a_model_still_makes_sense():
    plan = parse_plan("", "a website for my notes")
    assert plan.stack == "web"
    assert plan.run_command == "python app.py"
    assert plan.verify_kind == "http"


def test_the_small_helpers():
    assert choose_stack("a website") == "web"
    assert choose_stack("a python script") == "python"
    assert choose_stack("a desktop gui") == "desktop"
    assert paid_dependency("integrate Stripe") == "stripe"
    assert paid_dependency("a local notes app") == ""
    assert looks_rendered("<html><body><h1>NOVA app is up</h1><p>and it renders</p></body></html>")
    assert not looks_rendered("")
    assert parse_patch('{"find": "a", "replace": "b", "path": "x.py"}')["path"] == "x.py"
    assert parse_patch("nothing here") is None
