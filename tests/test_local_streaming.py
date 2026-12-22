"""Words should appear as they are produced.

A 3B model on a laptop CPU takes seconds to finish a sentence, and waiting for the
last token to show the first one is most of what "it takes too long to respond"
means. These tests hold the stream, and the plain answer for a server that ignores
the stream flag.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.intelligence import local_brain


def _serve(chunks=None, plain=None):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):                                     # noqa: N802
            length = int(self.headers.get("Content-Length") or 0)
            self.rfile.read(length)
            if plain is not None:
                body = json.dumps({"choices": [{"message": {"content": plain}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for piece in chunks:
                event = {"choices": [{"delta": {"content": piece}}]}
                self.wfile.write(b"data: " + json.dumps(event).encode() + b"\n\n")
                self.wfile.flush()
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()

        def log_message(self, *args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _brain(server):
    brain = local_brain.LocalBrain()
    brain.port = server.server_address[1]
    brain.process = object()          # pretend the server is running
    return brain


def test_the_answer_arrives_a_piece_at_a_time():
    server = _serve(chunks=["Hello", " there", ", sir."])
    seen = []
    try:
        text = _brain(server).chat_stream("hi", on_delta=seen.append)
        assert text == "Hello there, sir."
        assert seen == ["Hello", " there", ", sir."]
        assert len(seen) == 3, "the window should have been fed three times, not once"
    finally:
        server.shutdown()


def test_a_server_that_ignores_the_stream_flag_still_answers():
    server = _serve(plain="One piece, as usual.")
    seen = []
    try:
        text = _brain(server).chat_stream("hi", on_delta=seen.append)
        assert text == "One piece, as usual."
        assert seen == ["One piece, as usual."]
    finally:
        server.shutdown()


def test_the_provider_path_passes_the_delta_through(monkeypatch):
    """If the wiring drops on_delta, the window goes back to waiting in silence.

    The local brain is opt-in now (NOVA_USE_LOCAL_BRAIN), because the cloud answers
    in about a second and the local model did not.
    """
    from app.intelligence import providers

    monkeypatch.setenv("NOVA_USE_LOCAL_BRAIN", "1")
    monkeypatch.setattr(providers, "provider_status",
                        lambda: {"local_brain_ready": True})
    seen = []

    def fake_answer(prompt, history=None, on_delta=None):
        for piece in ("a", "b"):
            on_delta(piece)
        return local_brain.Answer(text="ab")

    monkeypatch.setattr(local_brain, "answer", fake_answer)
    label, text = providers.stream_chat("hi", on_delta=seen.append)
    assert seen == ["a", "b"]
    assert text == "ab"
    assert "NOVA Local" in label


def test_threads_follow_physical_cores_not_hyperthreads(monkeypatch):
    """More threads than real cores makes llama.cpp slower, not faster."""
    from app.intelligence import local_brain

    monkeypatch.delenv("NOVA_BRAIN_THREADS", raising=False)
    monkeypatch.setattr(local_brain.os, "cpu_count", lambda: 8)
    monkeypatch.setattr(local_brain, "physical_cores", lambda: 4)
    assert local_brain.brain_threads() == 4


def test_without_topology_half_of_an_hyperthreaded_machine_is_the_guess(monkeypatch):
    from app.intelligence import local_brain

    monkeypatch.delenv("NOVA_BRAIN_THREADS", raising=False)
    monkeypatch.setattr(local_brain.os, "cpu_count", lambda: 8)
    monkeypatch.setattr(local_brain, "physical_cores", lambda: None)
    assert local_brain.brain_threads() == 4


def test_a_single_core_machine_is_not_given_two_threads(monkeypatch):
    from app.intelligence import local_brain

    monkeypatch.delenv("NOVA_BRAIN_THREADS", raising=False)
    monkeypatch.setattr(local_brain.os, "cpu_count", lambda: 1)
    monkeypatch.setattr(local_brain, "physical_cores", lambda: None)
    assert local_brain.brain_threads() == 1


def test_he_can_override_the_thread_count(monkeypatch):
    from app.intelligence import local_brain

    monkeypatch.setenv("NOVA_BRAIN_THREADS", "6")
    assert local_brain.brain_threads() == 6
