"""Guards against the classes of fault NOVA has actually shipped and been bitten by.

Every test here stands for a real failure on his machine, not a style preference:

1. the interface told him to open a terminal, in a windowed app with no terminal;
2. a page called itself "Ultron" after he named it NOVA;
3. the app claimed a source it was not using ("bundled Ollama default");
4. a build could be served from a cached page, so an update looked like nothing;
5. something could exit non-zero at startup with no readable reason;
6. a key existed and the failure was swallowed into a silent local fallback;
7. a multi-step job could claim work it did not do.

They are static where a static check is honest (text in the bundle) and behavioural
where only behaviour can prove it (jobs, fallbacks, version reporting).
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend" / "src"
BUNDLE = ROOT / "src" / "ultron" / "server" / "static" / "assets"

BANNED_IN_UI = [
    "uv sync",
    "docker compose",
    "Start NOVA.cmd",
    "ollama pull",
    "ngrok http",
    "tailscale serve",
    "in your terminal",
    "Open a terminal",
    "Bundled Ollama",
    "cost comparison",
]


def _ui_sources() -> list[Path]:
    return [
        p
        for p in FRONTEND.rglob("*")
        if p.suffix in (".tsx", ".ts") and "node_modules" not in p.parts
    ]


def _code_only(path: Path) -> str:
    """The file without comment lines: what renders, not what explains."""
    keep = []
    in_block = False
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = line.strip()
        if in_block:
            if "*/" in stripped:
                in_block = False
            continue
        if stripped.startswith("/*"):
            in_block = "*/" not in stripped
            continue
        if stripped.startswith(("//", "*")):
            continue
        keep.append(line)
    text = "\n".join(keep)
    return re.sub(r"\{/\*.*?\*/\}", "", text, flags=re.S)


def test_the_interface_never_tells_him_to_open_a_terminal():
    """He uses a windowed app. A command to type is a dead end, not an instruction."""
    offenders = []
    for path in _ui_sources():
        if path.name.endswith((".test.ts", ".test.tsx")):
            continue  # a test that checks the old wording is allowed to name it
        text = _code_only(path)
        for phrase in BANNED_IN_UI:
            if phrase.lower() in text.lower():
                offenders.append(f"{path.relative_to(ROOT)}: {phrase}")
    assert not offenders, "terminal/obsolete instructions in the interface:\n" + "\n".join(
        offenders
    )


def test_the_built_bundle_carries_none_of_them_either():
    """The source can be clean and the bundle stale; the bundle is what he sees."""
    if not BUNDLE.is_dir():
        return  # a checkout without a frontend build: nothing to inspect
    offenders = []
    for path in BUNDLE.glob("*.js"):
        text = path.read_text(encoding="utf-8", errors="replace")
        for phrase in BANNED_IN_UI:
            if phrase.lower() in text.lower():
                offenders.append(f"{path.name}: {phrase}")
    assert not offenders, "obsolete instructions in the built bundle:\n" + "\n".join(offenders)


def test_the_interface_does_not_call_itself_ultron():
    """He named it NOVA. The upstream name is only allowed where it is credited."""
    # Identifiers may keep the upstream name (UltronPage is a component, X-Ultron-Phone
    # is a header). What must not happen is the app calling itself Ultron in words.
    pattern = re.compile(r"\bUltron\b(?!\w)")
    allowed = ("OpenUltron", "openultron", "codeWithNitish01", "Open Ultron", "X-Ultron-")
    offenders = []
    for path in _ui_sources():
        if path.name.endswith((".test.ts", ".test.tsx")):
            continue
        for number, line in enumerate(_code_only(path).splitlines(), 1):
            if not pattern.search(line):
                continue
            if any(a in line for a in allowed):
                continue
            if "import " in line or " from " in line:
                continue
            offenders.append(f"{path.relative_to(ROOT)}:{number}: {line.strip()[:90]}")
    assert not offenders, "the interface still says Ultron:\n" + "\n".join(offenders)


def test_the_window_can_tell_it_is_showing_an_old_page():
    """A cached page must be visible, not invisible: both versions are reported."""
    source = (ROOT / "src" / "ultron" / "server" / "ultron_brain.py").read_text(
        encoding="utf-8"
    )
    assert '"desktop"' in source, "the version route must report the app's own build"
    assert "desktop-version" in source, "the app must publish the build it is running"
    chat = (FRONTEND / "components" / "Chat" / "ChatArea.tsx").read_text(encoding="utf-8")
    assert "buildStale" in chat, "the window must notice a version disagreement"
    assert "reopen NOVA" in chat, "and say what to do about it"


def test_a_startup_failure_has_a_place_to_land():
    """No console, so the reason must reach a file and a window."""
    desktop = (ROOT / "src" / "ultron" / "ultron_desktop.py").read_text(encoding="utf-8")
    assert "def fatal(" in desktop, "a fatal startup path must exist"
    assert "startup-error.txt" in desktop, "and leave the traceback somewhere readable"
    entry = (ROOT / "backend" / "nova_server.py").read_text(encoding="utf-8")
    assert "server-crash.log" in entry, "the frozen server must log its own death"
    assert "faulthandler" in entry


def test_a_key_that_fails_is_said_out_loud():
    """A silent drop to a local model that may not exist is the failure he hated."""
    source = (ROOT / "src" / "ultron" / "server" / "ultron_brain.py").read_text(
        encoding="utf-8"
    )
    assert "def _fallback_note(" in source
    assert "didn't answer" in source
    assert "Answering with the small local model instead" in source


# -- jobs: behaviour, not text ---------------------------------------------------------


def test_a_job_runs_its_steps_in_order_and_stops_at_the_first_failure(tmp_path):
    from ultron.server import jobs

    jobs.configure(tmp_path / "jobs.json")
    ran: list[str] = []

    def runner(text: str, n: int, total: int):
        ran.append(text)
        if text == "step two":
            return False, "the button was not there"
        return True, f"did {text}"

    job = jobs.create("a real job", ["step one", "step two", "step three"])
    thread = jobs.start(job, runner, speak=False)
    thread.join(timeout=5)

    assert ran == ["step one", "step two"], "nothing after a failure may run"
    assert job.status == jobs.FAILED
    assert job.steps[0].status == jobs.DONE
    assert job.steps[1].status == jobs.FAILED
    assert job.steps[2].status == jobs.PENDING
    assert "the button was not there" in job.note
    assert "step 2" in job.line()


def test_a_job_that_finishes_says_so_and_survives_a_restart(tmp_path):
    from ultron.server import jobs

    store = tmp_path / "jobs.json"
    jobs.configure(store)

    def runner(text: str, n: int, total: int):
        return True, "done"

    job = jobs.create("small job", ["a", "b"])
    jobs.start(job, runner, speak=False).join(timeout=5)
    assert job.status == jobs.DONE

    jobs.JOBS.clear()
    jobs.configure(store)  # the same file, as after a restart
    again = jobs.get(job.id)
    assert again is not None and again.status == jobs.DONE
    assert again.as_dict()["done_count"] == 2


def test_a_job_running_when_nova_stopped_is_reported_as_interrupted(tmp_path):
    from ultron.server import jobs

    store = tmp_path / "jobs.json"
    jobs.configure(store)
    job = jobs.create("long job", ["a", "b", "c"])
    job.status = jobs.RUNNING
    job.steps[0].status = jobs.DONE
    job.steps[1].status = jobs.RUNNING
    jobs._persist()

    jobs.JOBS.clear()
    jobs.configure(store)
    again = jobs.get(job.id)
    assert again is not None and again.status == jobs.INTERRUPTED
    assert again.steps[1].status == jobs.INTERRUPTED
    assert "interrupted" in again.line()


# -- the welcome back: never invent activity ------------------------------------------


def test_the_greeting_stays_silent_when_nothing_happened(tmp_path, monkeypatch):
    from ultron.server import jobs, welcome_back

    jobs.configure(tmp_path / "jobs.json")
    monkeypatch.setattr(welcome_back, "_facts_since", lambda when: {
        "jobs_finished": [],
        "jobs_unfinished": [],
        "actions": [],
        "count": 0,
    })
    assert welcome_back.compose(0.0) == "", "silence beats invented activity"


def test_the_greeting_says_what_actually_happened(tmp_path, monkeypatch):
    from ultron.server import jobs, welcome_back

    jobs.configure(tmp_path / "jobs.json")
    monkeypatch.setattr(
        welcome_back,
        "_facts_since",
        lambda when: {
            "jobs_finished": ["research job"],
            "jobs_unfinished": ["long job: step 2 of 5"],
            "actions": [],
            "count": 1,
        },
    )

    def no_brain(*_a, **_k):
        raise RuntimeError("no brain")  # the template path, which must also be true

    monkeypatch.setattr(welcome_back, "compose", welcome_back.compose)
    import ultron.server.ultron_brain as brain

    monkeypatch.setattr(brain, "_chat", no_brain)
    text = welcome_back.compose(0.0)
    assert "research job" in text
    assert len(text) < 400


def test_a_stopped_job_carries_on_without_repeating_what_worked(tmp_path):
    """A long job that failed at step 2 of 3 used to be a dead record."""
    from ultron.server import jobs

    jobs.configure(tmp_path / "jobs.json")
    ran: list[str] = []

    def first(text: str, n: int, total: int):
        ran.append(text)
        return (text != "step two"), ("did " + text if text != "step two" else "no button")

    job = jobs.create("carry on", ["step one", "step two", "step three"])
    jobs.start(job, first, speak=False).join(timeout=5)
    assert job.status == jobs.FAILED

    def second(text: str, n: int, total: int):
        ran.append(text)
        return True, "did " + text

    jobs.resume(job.id, second, speak=False)
    for _ in range(100):  # the runner thread finishes in milliseconds
        if job.status in (jobs.DONE, jobs.FAILED):
            break
        import time as _t

        _t.sleep(0.02)
    assert ran == ["step one", "step two", "step two", "step three"], "step one must not run twice"
    assert job.status == jobs.DONE
    assert all(s.status == jobs.DONE for s in job.steps)


def test_a_job_stops_when_a_step_needs_his_yes(monkeypatch):
    """A risky PC action inside a background job must ask, not slide past."""
    import ultron.server.ultron_brain as brain

    conv = "job-safety-test"
    brain._DRAFTS.pop(conv, None)

    def fake_instant(c: str, said: str):
        brain._DRAFTS[c] = {"kind": "pc", "say": "Shall I delete the folder?"}
        return "Shall I delete the folder?"

    monkeypatch.setattr(brain, "_instant", fake_instant)
    monkeypatch.setattr(brain, "_model_step", lambda c, t: (True, "did it"))
    runner = brain._job_runner(conv)
    ok, why = runner("delete the folder", 1, 3)
    assert ok is False
    assert "needs your yes" in why
    assert "delete the folder" in why
    brain._DRAFTS.pop(conv, None)


def test_the_pc_check_is_reachable_from_settings_and_from_the_tray(tmp_path, monkeypatch):
    """He looks in Settings for everything: a check only the tray can run reads as missing.

    The window cannot touch the microphone or the tray itself, so it asks the desktop app
    through a request file and reads back the report it writes - the same way the voice
    and microphone items already work.
    """
    import ultron.server.ultron_brain as brain

    monkeypatch.setattr(brain, "get_config_dir", lambda: tmp_path, raising=False)
    monkeypatch.setattr("ultron.core.paths.get_config_dir", lambda: tmp_path)
    monkeypatch.setattr(brain, "_check", lambda *_a, **_k: None)

    asked = brain.nova_pc_check(request=None)
    assert asked == {"requested": True}
    assert (tmp_path / "pc-check.request").is_file(), "the desktop app polls this file"

    empty = brain.nova_pc_check_report(request=None)
    assert empty["report"] == "" and empty["at"] == 0.0, "not run yet is not an error"

    (tmp_path / "pc-check.txt").write_text("server answering: yes\n", encoding="utf-8")
    got = brain.nova_pc_check_report(request=None)
    assert "server answering: yes" in got["report"]
    assert got["at"] > 0


def test_the_pc_check_asks_the_things_that_only_his_machine_can_answer():
    """A check that cannot say no is decoration. Each of these was a silent failure."""
    import ultron.ultron_desktop as desktop

    seen: list[str] = []

    def fake_add(what: str, ok, detail: str = "") -> None:  # noqa: ANN001 - mirrors the closure
        seen.append(what)

    source = Path(desktop.__file__).read_text(encoding="utf-8")
    body = source[source.index("def pc_report(") : source.index("def checks(")]
    for asked in (
        "server answering",
        "AI key set",
        "microphone",
        "push to talk",
        "window page",
        "tray",
        "orb",
    ):
        assert asked in body, f"the check never asks about the {asked}"
    assert "pc-check.txt" in source, "the answer has to land in a file he can send"
    assert callable(fake_add) and seen == []


def test_an_update_checks_itself_once_and_speaks_only_when_something_is_off(tmp_path, monkeypatch):
    """A half-landed update was our most-shipped fault, and its only sign was silence.

    The check runs once per installed build, writes the report, and interrupts him only
    when a line says no. A check that nagged on every start would be turned off.
    """
    import ultron.ultron_desktop as desktop

    monkeypatch.setattr(desktop, "HOME_DIR", tmp_path)
    monkeypatch.setattr(desktop, "installed_build", lambda: ("v9.9.9", "/x/BUILD.txt"))
    monkeypatch.setattr(
        desktop,
        "pc_report",
        lambda app=None: ["server answering: yes", "microphone: no - OSError"],
    )
    monkeypatch.setattr(desktop, "save_settings", lambda _s: None)
    # The real method waits for the server to settle; the test does not need to.
    monkeypatch.setattr(desktop.time, "sleep", lambda _s: None)

    said: list[str] = []

    class App:
        s: dict = {"checked_build": ""}

        def notify(self, text: str) -> None:
            said.append(text)

    app = App()
    desktop.UltronApp._check_after_update(app)
    assert len(said) == 1 and "microphone" in said[0], "it must say which check is off"
    assert (tmp_path / "pc-check.txt").is_file(), "and leave the report where Settings reads it"
    assert app.s["checked_build"] == "v9.9.9"

    desktop.UltronApp._check_after_update(app)  # same build, second start
    assert len(said) == 1, "the same build must not be checked twice"


def test_a_clean_update_says_nothing_at_all(tmp_path, monkeypatch):
    import ultron.ultron_desktop as desktop

    monkeypatch.setattr(desktop, "HOME_DIR", tmp_path)
    monkeypatch.setattr(desktop, "installed_build", lambda: ("v9.9.9", "/x/BUILD.txt"))
    monkeypatch.setattr(desktop, "pc_report", lambda app=None: ["server answering: yes"])
    monkeypatch.setattr(desktop, "save_settings", lambda _s: None)
    monkeypatch.setattr(desktop.time, "sleep", lambda _s: None)

    said: list[str] = []

    class App:
        s: dict = {"checked_build": ""}

        def notify(self, text: str) -> None:
            said.append(text)

    desktop.UltronApp._check_after_update(App())
    assert said == [], "nothing to report means no notification"


def test_what_it_did_comes_from_the_records_and_not_from_imagination(tmp_path, monkeypatch):
    """Asked "what did you do today", an assistant that pads is worse than one that says
    "nothing". This tool reads jobs and fired reminders, and nothing else."""
    from ultron.server import assistant_tools, jobs

    import contextlib
    import sqlite3
    import time

    jobs.configure(tmp_path / "jobs.json")
    jobs.JOBS.clear()  # the store is module-wide: another test's jobs must not leak in

    # A real sqlite file with the one table the reminders half reads.
    con = sqlite3.connect(tmp_path / "nova.db")
    con.execute(
        "CREATE TABLE reminders (id INTEGER PRIMARY KEY, due INTEGER, text TEXT, "
        "done INTEGER DEFAULT 0)"
    )
    con.execute(
        "INSERT INTO reminders (due, text, done) VALUES (?,?,1)",
        (int(time.time()) - 30, "call the electrician"),
    )
    con.commit()

    @contextlib.contextmanager
    def fake_db():
        yield con

    monkeypatch.setattr(assistant_tools, "db", fake_db)

    def ok(_t, _n, _total):
        return True, "did it"

    job = jobs.create("tidy the downloads", ["one", "two"])
    jobs.start(job, ok, speak=False).join(timeout=5)

    out = assistant_tools.run("what_i_did", {"hours": 12}, "")
    assert out["jobs_finished"] and "tidy the downloads" in out["jobs_finished"][0]
    assert out["reminders_fired"] == ["call the electrician"]
    assert out["jobs_open"] == []
    assert "say so plainly" in out["note"]


def test_no_menu_item_still_calls_it_ultron():
    """He named it NOVA. The tray said "Quit Ultron" and "Support Ultron" long after.

    The bundle check covers the page; this covers the strings the app shows from Python,
    which no bundle scan ever reaches.
    """
    source = (ROOT / "src" / "ultron" / "ultron_desktop.py").read_text(encoding="utf-8")
    labels = re.findall(r'Item\(\s*\n?\s*"([^"]{2,60})"', source)
    assert labels, "the tray items should be findable"
    offending = [lbl for lbl in labels if "ultron" in lbl.lower()]
    assert not offending, f"the tray still says Ultron in: {offending}"


def test_the_tray_can_restart_nova_without_hunting_for_a_shortcut():
    source = (ROOT / "src" / "ultron" / "ultron_desktop.py").read_text(encoding="utf-8")
    assert 'Item("Restart NOVA"' in source
    assert 'Item("Quit NOVA"' in source


def test_the_tray_and_settings_can_say_what_it_did_in_one_sentence():
    """From the records only: what it finished, what is open, what it reminded him of."""
    import ultron.server.ultron_brain as brain

    said = brain.what_i_did_said(
        {
            "jobs_finished": ["tidy the downloads: finished, 2 steps"],
            "jobs_open": [],
            "reminders_fired": ["call the electrician"],
        }
    )
    assert said.startswith("I finished tidy the downloads")
    assert "call the electrician" in said
    # The old bug: .capitalize() lowercased everything after the first letter.
    assert "I reminded you about call the electrician" in said

    nothing = brain.what_i_did_said({"jobs_finished": [], "jobs_open": [], "reminders_fired": []})
    assert nothing == "Nothing yet. Nothing has run since I came up."

    open_job = brain.what_i_did_said(
        {"jobs_finished": [], "jobs_open": ["a job: step 2 of 5"], "reminders_fired": []}
    )
    assert "still open" in open_job and "step 2 of 5" in open_job


def test_the_job_record_stays_bounded_and_keeps_the_one_he_may_carry_on(tmp_path):
    """Written in full on every step and never trimmed, the record grew for no reason.

    What it must never drop is the job he can still carry on.
    """
    from ultron.server import jobs

    jobs.configure(tmp_path / "jobs.json")
    jobs.JOBS.clear()

    def ok(_t, _n, _total):
        return True, "x"

    for i in range(jobs.KEEP + 10):
        job = jobs.create(f"job {i}", ["one"])
        jobs.start(job, ok, speak=False).join(timeout=5)
    open_job = jobs.create("still open", ["a", "b"])
    jobs.stop(open_job.id)
    jobs._persist()

    assert len(jobs.JOBS) <= jobs.KEEP + 1, "finished jobs are trimmed to the limit"
    assert jobs.get(open_job.id) is not None, "the job he can carry on is never dropped"


def test_the_logs_are_reachable_from_settings_and_never_a_path_of_its_own(tmp_path, monkeypatch):
    """The logs were only reachable by knowing which folder to open."""
    import ultron.server.ultron_brain as brain

    monkeypatch.setattr("ultron.core.paths.get_config_dir", lambda: tmp_path)
    monkeypatch.setattr(brain, "_check", lambda *_a, **_k: None)
    (tmp_path / "desktop.log").write_text("one\ntwo\nthree\n", encoding="utf-8")

    got = brain.nova_logs(request=None, name="desktop", lines=2)
    assert got["lines"] == ["two", "three"] and got["exists"] is True

    missing = brain.nova_logs(request=None, name="services", lines=5)
    assert missing["lines"] == [] and missing["exists"] is False

    import pytest

    with pytest.raises(Exception):
        brain.nova_logs(request=None, name="../../etc/passwd", lines=5)


def test_the_job_routes_work_end_to_end(tmp_path, monkeypatch):
    """The window and Settings talk to these routes; nothing tested them before.

    A real router, a real jobs store, and a stand-in for the model runner - the parts that
    could break the feature he actually uses (start, list, stop, carry on).
    """
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import ultron.server.ultron_brain as brain
    from ultron.server import jobs

    jobs.configure(tmp_path / "jobs.json")
    jobs.JOBS.clear()
    monkeypatch.setattr(brain, "_check", lambda *_a, **_k: None)

    ran: list[str] = []

    def fake_runner(_conv):
        def step(text, _n, _total):
            ran.append(text)
            return True, "did " + text

        return step

    monkeypatch.setattr(brain, "_job_runner", fake_runner)

    app = FastAPI()
    app.include_router(brain.ultron_router)
    client = TestClient(app)

    started = client.post(
        "/v1/ultron/jobs", json={"title": "tidy", "steps": ["one", "two"]}
    )
    assert started.status_code == 200
    job_id = started.json()["id"]
    for _ in range(100):
        if jobs.get(job_id).status in (jobs.DONE, jobs.FAILED):
            break
        import time as _t

        _t.sleep(0.02)

    listing = client.get("/v1/ultron/jobs").json()
    assert any(j["id"] == job_id and j["status"] == jobs.DONE for j in listing["jobs"])
    assert ran == ["one", "two"]

    assert client.post(f"/v1/ultron/jobs/{job_id}/stop", json={}).status_code == 200
    assert client.post("/v1/ultron/jobs", json={"steps": []}).status_code == 400


def test_the_settings_routes_all_answer(tmp_path, monkeypatch):
    """Settings fetches these three; a wrong path would fail silently in the page."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import ultron.server.ultron_brain as brain
    from ultron.server import jobs

    jobs.configure(tmp_path / "jobs.json")
    jobs.JOBS.clear()
    monkeypatch.setattr(brain, "_check", lambda *_a, **_k: None)
    monkeypatch.setattr("ultron.core.paths.get_config_dir", lambda: tmp_path)

    app = FastAPI()
    app.include_router(brain.ultron_router)
    client = TestClient(app)

    assert client.post("/v1/ultron/pc-check", json={}).json() == {"requested": True}
    assert (tmp_path / "pc-check.request").is_file()

    empty = client.get("/v1/ultron/pc-check").json()
    assert empty["report"] == "" and empty["at"] == 0.0

    (tmp_path / "desktop.log").write_text("hello\n", encoding="utf-8")
    logs = client.get("/v1/ultron/logs?name=desktop&lines=5").json()
    assert logs["lines"] == ["hello"] and logs["exists"] is True
    assert client.get("/v1/ultron/logs?name=secret").status_code == 404

    did = client.get("/v1/ultron/what-i-did?hours=24").json()
    assert set(did) == {"facts", "say"}
    assert isinstance(did["say"], str) and did["say"]


def test_the_window_is_told_which_job_is_running_so_it_can_stop_it(tmp_path, monkeypatch):
    """A Stop button needs the id, not just the sentence."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import ultron.server.ultron_brain as brain
    from ultron.server import jobs

    jobs.configure(tmp_path / "jobs.json")
    jobs.JOBS.clear()
    monkeypatch.setattr(brain, "_check", lambda *_a, **_k: None)
    monkeypatch.setattr(brain, "jobs", jobs, raising=False)

    app = FastAPI()
    app.include_router(brain.ultron_router)
    client = TestClient(app)

    idle = client.get("/v1/ultron/events?client=hud&listening=0").json()
    assert idle["job"] == "" and idle["job_id"] == ""

    import time as _t

    def slow(_t2, _n, _total):
        _t.sleep(0.4)
        return True, "x"

    job = jobs.create("tidy", ["one", "two"])
    jobs.start(job, slow, speak=False)
    _t.sleep(0.1)
    running = client.get("/v1/ultron/events?client=hud&listening=0").json()
    assert running["job_id"] == job.id
    assert "step 1 of 2" in running["job"]
    jobs.stop(job.id)


def test_the_greeting_is_kept_for_the_window(tmp_path, monkeypatch):
    """Spoken only, the welcome back was lost with the sound off. It is kept once."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import ultron.server.ultron_brain as brain
    from ultron.server import assistant_tools, welcome_back

    monkeypatch.setattr(brain, "_check", lambda *_a, **_k: None)
    store: dict[str, str] = {}

    def fake_kv(key, value=None):
        if value is None:
            return store.get(key)
        store[key] = value
        return value

    monkeypatch.setattr(assistant_tools, "_kv", fake_kv)
    monkeypatch.setattr(welcome_back, "compose", lambda since: "I finished two jobs.")

    app = FastAPI()
    app.include_router(brain.ultron_router)
    client = TestClient(app)

    assert client.get("/v1/ultron/welcome").json()["text"] == ""

    import time as _t

    posted = client.post("/v1/ultron/welcome", json={"since": _t.time() - 3 * 3600})
    assert posted.json()["greeting"] == "I finished two jobs."
    kept = client.get("/v1/ultron/welcome").json()
    assert kept["text"] == "I finished two jobs." and kept["at"] > 0


def test_the_key_can_be_tested_and_says_what_happened(monkeypatch):
    """"A key is set" and "it answers" are different facts; Settings can now check both."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import ultron.server.ultron_brain as brain

    monkeypatch.setattr(brain, "_check", lambda *_a, **_k: None)
    app = FastAPI()
    app.include_router(brain.ultron_router)
    client = TestClient(app)

    monkeypatch.setattr(
        brain, "_chat", lambda messages, tools: {"content": "ready", "model": "test-model"}
    )
    ok = client.post("/v1/ultron/keys/test", json={}).json()
    assert ok["ok"] is True and ok["answer"] == "ready" and ok["model"] == "test-model"

    def broken(*_a, **_k):
        raise RuntimeError("401 from the provider")

    monkeypatch.setattr(brain, "_chat", broken)
    bad = client.post("/v1/ultron/keys/test", json={}).json()
    assert bad["ok"] is False and "401" in bad["error"]


def test_the_window_does_not_call_itself_ultron_in_its_own_header():
    """He named it NOVA. The window's header and splash still spelled U·L·T·R·O·N."""
    page = (FRONTEND / "pages" / "UltronPage.tsx").read_text(encoding="utf-8")
    assert "U·L·T·R·O·N" not in page, "the brand in the header must be NOVA"
    assert page.count("N·O·V·A") >= 2, "header and splash both carry the name"
    assert "ULTRON //" not in page


def test_a_cloud_failure_is_said_in_plain_words_and_never_with_the_url():
    """He was shown "Client error '404 Not Found' for url https://integrate.api.nvidia.com/...".

    The provider's address and a Python exception are not an answer. Four things can go
    wrong, and each gets its own sentence.
    """
    import httpx

    import ultron.server.ultron_brain as brain

    def failure(status: int) -> httpx.HTTPStatusError:
        request = httpx.Request("POST", "https://integrate.api.nvidia.com/v1/chat/completions")
        response = httpx.Response(status, request=request)
        return httpx.HTTPStatusError(f"Client error '{status}'", request=request, response=response)

    assert "key was rejected" in brain._plain_reason(failure(401))
    assert "available on this key" in brain._plain_reason(failure(404))
    assert "rate limited" in brain._plain_reason(failure(429))
    assert "provider had a problem" in brain._plain_reason(failure(503))
    assert "reach" in brain._plain_reason(httpx.ConnectError("no route"))

    for status in (401, 404, 429, 500):
        said = brain._plain_reason(failure(status))
        assert "http" not in said.lower() and "integrate.api" not in said


def test_only_chat_models_are_offered_and_the_completion_one_is_not():
    """bigcode/starcoder2-15b is a completion model: it 404s on the chat route."""
    import ultron.server.ultron_brain as brain

    offered = {m["id"] for m in brain.chat_models_for("nvidia")}
    assert "bigcode/starcoder2-15b" not in offered
    assert "nvidia/nemotron-3.5-lightning-30b-a3b" in offered
    assert offered, "the picker must have something to offer"
    for model_id in offered:
        assert "embed" not in model_id.lower(), f"{model_id} is an embedding model"
        assert "guard" not in model_id.lower(), f"{model_id} is a guardrail, not a chat model"


def test_a_model_this_key_cannot_call_falls_back_instead_of_failing(monkeypatch):
    """A stale model name in cloud-keys.env used to end the answer outright."""
    import httpx

    import ultron.server.ultron_brain as brain

    calls: list[str] = []

    class FakeResponse:
        def __init__(self, status: int, payload: dict | None = None):
            self.status_code = status
            self._payload = payload or {}
            self.request = httpx.Request("POST", "https://integrate.api.nvidia.com/v1/chat/completions")

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise httpx.HTTPStatusError(
                    f"Client error '{self.status_code}'", request=self.request, response=self  # type: ignore[arg-type]
                )

        def json(self) -> dict:
            return self._payload

    def fake_post(url, json=None, headers=None, timeout=None):  # noqa: ANN001 - mirrors httpx
        model = (json or {}).get("model", "")
        calls.append(model)
        if model == "bigcode/starcoder2-15b":
            return FakeResponse(404)
        return FakeResponse(200, {"model": model, "choices": [{"message": {"content": "hello"}}]})

    monkeypatch.setattr(brain.httpx, "post", fake_post)
    monkeypatch.setattr(brain, "_endpoint", lambda model: (
        "https://integrate.api.nvidia.com/v1/chat/completions",
        {"Authorization": "Bearer test"},
        "bigcode/starcoder2-15b",
    ))
    monkeypatch.setattr(brain, "_named_provider", lambda: "nvidia")
    monkeypatch.setattr(brain, "_say_route", lambda *_a, **_k: None)

    reply = brain._chat([{"role": "user", "content": "hi"}], tools=False)
    assert calls == ["bigcode/starcoder2-15b", "nvidia/nemotron-3.5-lightning-30b-a3b"]
    assert "hello" in reply["content"]
    assert "doesn't offer bigcode/starcoder2-15b" in reply["content"]


def test_the_orb_lives_in_the_taskbar_and_is_never_topmost():
    """He said it twice: the orb covers his applications, it belongs in the taskbar.

    A topmost window is the mechanism of that fault, so the orb may not be topmost at
    all - docked or not. Docking is attempted, and a refusal withdraws the orb and
    leaves the tray icon, never a floating window.
    """
    import ultron.ultron_desktop as desktop
    import ultron.taskbar_dock as dock

    source = Path(desktop.__file__).read_text(encoding="utf-8")
    assert 'self.win.attributes("-topmost"' not in source, (
        "the orb window is topmost again: that is what put it over his apps"
    )
    assert "taskbar_dock.dock(" in source, "nothing tries to dock the orb"
    assert "taskbar_dock.still_docked(" in source, "nothing notices an explorer restart"
    assert "self.fallback_tray = True" in source, "docking cannot fall back"
    assert "self.win.withdraw()" in source, "the fallback does not take the orb away"
    # the taskbar's own windows are never touched
    dsource = Path(dock.__file__).read_text(encoding="utf-8")
    # no call shape that could act on the taskbar's own windows
    for forbidden in ("DestroyWindow(", "PostMessageW(", "SendMessageW(",
                      "SetWindowLongW(taskbar", "SetWindowPos(taskbar"):
        assert forbidden not in dsource, f"the docking code calls {forbidden}"""


def test_a_taskbar_slot_never_covers_the_clock_or_leaves_the_bar():
    """The geometry that keeps the orb inside the bar, computed rather than hardcoded."""
    from ultron.taskbar_dock import slot_rect

    bar = (0, 1040, 1920, 1080)          # bottom taskbar, 40 px tall
    notify = (1700, 1040, 1920, 1080)    # clock and tray icons
    x, y, size = slot_rect(bar, notify, 34)
    assert size <= 40 - 12, "the orb is taller than the bar: it would have to leave it"
    assert x >= bar[0] and x + size <= bar[2], "the orb left the taskbar"
    assert y >= bar[1] and y + size <= bar[3], "the orb left the taskbar"
    assert x + size <= notify[0], "the orb covers the clock and the tray icons"
    # a taskbar on another monitor, or with the notification area unknown
    x2, y2, size2 = slot_rect((1920, 0, 3840, 44), None, 34)
    assert 1920 <= x2 and x2 + size2 <= 3840 and 0 <= y2 and y2 + size2 <= 44
    # a notification rect that is not inside this bar must not be trusted
    x3, _, _ = slot_rect(bar, (4000, 0, 4100, 40), 34)
    assert x3 + 34 <= bar[2]


def test_docking_that_cannot_work_falls_back_to_the_tray_icon():
    """No taskbar, no handle, not Windows: every one of them answers the tray icon."""
    from ultron import taskbar_dock

    ok, note = taskbar_dock.dock(0, 34)
    assert ok is False and "tray icon" in note
    assert taskbar_dock.still_docked(0) is False
    assert taskbar_dock.undock(0) is False
    ok2, note2 = taskbar_dock.dock(1234, 34) if not taskbar_dock.IS_WIN else (False, "tray icon")
    if not taskbar_dock.IS_WIN:
        assert ok2 is False and "tray icon" in note2
