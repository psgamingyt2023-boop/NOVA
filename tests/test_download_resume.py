"""A stopped download must cost the pause, not the whole file.

The 3B arrives in the background on a home connection, so it will be interrupted.
These tests hold the two things that make that survivable: the bytes already here
are kept, and the next request asks the server only for the rest.
"""

import hashlib
import http.server
import threading

import pytest

from app.intelligence import local_brain


def _serve(payload, honour_range=True):
    seen = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):                                       # noqa: N802
            seen.append(self.headers.get("Range"))
            start = 0
            header = self.headers.get("Range")
            if honour_range and header and header.startswith("bytes="):
                start = int(header.split("=")[1].split("-")[0])
            body = payload[start:]
            self.send_response(206 if start else 200)
            self.send_header("Content-Length", str(len(body)))
            if start:
                self.send_header("Content-Range",
                                 "bytes %d-%d/%d" % (start, len(payload) - 1, len(payload)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, seen


def _url(server):
    return "http://127.0.0.1:%d/model.gguf" % server.server_address[1]


def test_a_paused_download_keeps_its_bytes_and_the_next_run_asks_for_the_rest(tmp_path):
    payload = bytes(range(256)) * 4000
    sha = hashlib.sha256(payload).hexdigest()
    server, seen = _serve(payload)
    target = tmp_path / "model.gguf"
    try:
        calls = {"n": 0}

        def stop_after_a_bit():
            calls["n"] += 1
            return calls["n"] > 3

        with pytest.raises(local_brain.DownloadStopped):
            local_brain.download(_url(server), target, sha, len(payload),
                                 should_stop=stop_after_a_bit)
        partial = target.with_suffix(target.suffix + ".part")
        assert partial.exists() and partial.stat().st_size > 0
        assert not target.exists()
        kept = partial.stat().st_size

        local_brain.download(_url(server), target, sha, len(payload))
        assert target.read_bytes() == payload
        assert hashlib.sha256(target.read_bytes()).hexdigest() == sha
        assert seen[0] is None, "the first request should be a plain GET"
        assert seen[-1] == "bytes=%d-" % kept, "the second must ask for the rest"
    finally:
        server.shutdown()


def test_a_server_that_ignores_the_range_header_does_not_corrupt_the_file(tmp_path):
    payload = b"x" * 200000
    sha = hashlib.sha256(payload).hexdigest()
    server, _ = _serve(payload, honour_range=False)
    target = tmp_path / "model.gguf"
    partial = target.with_suffix(target.suffix + ".part")
    partial.write_bytes(b"y" * 50000)                # a leftover from a lost run
    try:
        local_brain.download(_url(server), target, sha, len(payload))
        assert target.read_bytes() == payload
    finally:
        server.shutdown()


def test_a_checksum_mismatch_is_still_thrown_away(tmp_path):
    payload = b"z" * 1000
    server, _ = _serve(payload)
    target = tmp_path / "model.gguf"
    try:
        with pytest.raises(ValueError):
            local_brain.download(_url(server), target, "0" * 64, len(payload))
        assert not target.exists()
        assert not target.with_suffix(target.suffix + ".part").exists()
    finally:
        server.shutdown()


def test_the_bigger_brain_can_be_paused_and_continued_in_plain_words():
    from app.platform import quick_actions

    for phrase in ("pause the brain", "stop the brain download", "pause the model",
                   "band karo brain"):
        assert quick_actions.parse_quick_action(phrase) == ("brain_pause", None), phrase
    for phrase in ("resume the brain", "continue the brain download",
                   "start the model", "shuru karo model"):
        assert quick_actions.parse_quick_action(phrase) == ("brain_resume", None), phrase
    # An ordinary sentence that happens to contain the word is still a question.
    assert quick_actions.parse_quick_action("why is my brain so tired today") is None
