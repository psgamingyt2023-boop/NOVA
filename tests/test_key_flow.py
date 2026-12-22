"""One paste, then a real check.

Saving a key is not the same as the key working: a typo, a revoked key and an
expired one all look identical until something is asked. So the app asks Groq.
"""

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.intelligence import providers


def _serve(status):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):                                      # noqa: N802
            body = json.dumps({"data": []}).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _url(server):
    return "http://127.0.0.1:%d/openai/v1/models" % server.server_address[1]


def test_a_working_key_is_reported_as_working(monkeypatch):
    server = _serve(200)
    try:
        ok, sentence = providers.verify_groq_key("gsk_" + "a" * 50, base_url=_url(server))
        assert ok is True
        assert "works" in sentence
    finally:
        server.shutdown()


def test_a_refused_key_says_so_in_plain_words(monkeypatch):
    server = _serve(401)
    try:
        ok, sentence = providers.verify_groq_key("gsk_" + "b" * 50, base_url=_url(server))
        assert ok is False
        assert "refused" in sentence and "401" in sentence
        assert "console.groq.com/keys" in sentence
    finally:
        server.shutdown()


def test_an_empty_box_is_not_sent_anywhere():
    ok, sentence = providers.verify_groq_key("")
    assert ok is False
    assert "no key" in sentence.lower()


def test_the_dialog_fills_itself_from_the_clipboard():
    from PySide6.QtWidgets import QApplication

    from app.ui.key_dialog import GroqKeyDialog, clipboard_key

    app = QApplication.instance() or QApplication([])
    QApplication.clipboard().setText("gsk_" + "c" * 48)
    assert clipboard_key() == "gsk_" + "c" * 48
    dialog = GroqKeyDialog()
    assert dialog.key() == "gsk_" + "c" * 48, "a copied key should already be in the box"
    QApplication.clipboard().setText("just some text")
    dialog.field.clear()
    assert dialog.paste_from_clipboard() is False
    assert "starts with gsk_" in dialog.note.text()
    dialog.close()
