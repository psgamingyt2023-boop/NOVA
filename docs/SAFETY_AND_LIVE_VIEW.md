# Safety floor, dependency install, stop, live view, background mode

Second change set, on branch `nova-safety-and-live-view`, based on
`nova-core-3.0`. Merge the first PR before this one; GitHub retargets it to
`main` automatically.

## 1. The safety floor is code, not a prompt

`app/platform/safety_policy.py` answers one question for every action: allow,
confirm, or deny. It is pure functions over a path or an argv list, so it is
tested without Windows, without a shell and without a model.

**Denied outright, with no approval path:**

- any path outside the declared work roots (no roots declared means nothing is writable)
- Windows and system directories, Program Files, ProgramData, boot, EFI, drivers
- boot and driver file types (`.sys`, `.drv`, `.efi`, `.inf`, `.cat`, `.mui`)
- drive roots
- `format`, `diskpart`, `bcdedit`, `bootrec`, registry writes, `regedit`
- firewall changes, `Set-MpPreference`, disabling Windows Defender or services
- `vssadmin delete`, `cipher /w`, `takeown`, `icacls`, power state changes
- `rm -rf /`, recursive delete of a drive root, fork bombs

**Allowed only with the exact target shown first:** delete, move, copy, git
reset, git push, killing a process, package installs, network fetches, starting
programs, anything not on the read-only list.

**Allowed:** the project's own toolchain (pytest, unittest, npm, tsc, cargo,
cmake, make, compilers) and read-only inspection (dir, git status/diff/log,
tasklist, systeminfo, ipconfig).

The coding harness asks this module before every write and every command, and
falls back to an equivalent built-in copy when NOVA's package is not importable,
so the file stays standalone. A prompt cannot widen it: nothing here reads a
prompt.

## 2. Dependencies install themselves, from the manifest only

When a run fails because a module is missing, the harness installs the project's
own declared dependencies once, then retries:

- Python: `requirements.txt`, or `pyproject.toml` with a `[project]` table, into
  a project-local `.venv`
- Node: `package.json`, into the project's own `node_modules`
- Nothing is installed system-wide, and the command is built from the manifest's
  filename, never from text the model wrote.

Switch: `allow_dependency_install` in the config, on by default, and the harness
reports what it installed.

## 3. Auto-fix loop, bounded

Unchanged from the first PR and still honest: 40 steps, 60 edits, 12 test runs,
the same failure three times changes strategy, then a stronger model if one is
configured, then it stops and says why. Nothing reports success without a green
test run.

## 4. Stop that lands mid-run

`harness.stop()` sets an event checked before every model call and every action,
and every command now runs under a poll loop that kills the child process within
a second. A 300-second test suite stops when the button is pressed, not when it
finishes. A stopped run reports "Stopped by the user before the work was
verified", never a fake success.

## 5. Live view, on the existing UI

Code Studio already had an activity feed, a status line and a preview area. They
are now fed by the harness in real time:

- every stage arrives as an event: mapping, planning, thinking, doing, testing,
  installing, checkpoint, escalating, result
- the status line shows the stage and the current target (file or command)
- the activity feed keeps the last 40 actions with timestamps
- the progress bar follows the step budget
- the finished result is printed in full, with the test output when it failed

No new window, no new design language: it is the panel that was already there.

## 6. Background mode

`Code Studio -> Work in background` now applies to the harness too: the window
hides while the work runs, the run continues, and the window comes back with the
result when it finishes. On the API side,
`NOVACoder.background(task, on_finish=..., on_event=...)` returns a handle with
`stop()`, `status()` and `wait()`, so any caller can do the same without the UI.

## Tests

`python -m pytest -q --ignore=cloud`

- `nova-core-3.0`: 276 passed
- `nova-safety-and-live-view`: 299 passed, 0 failed

New here: 16 for the safety floor, 7 for the harness additions, 2 for the Qt
worker (real QThread, real signals, a real stop).

## What could still go wrong

- **Windows paths are checked by name and by the standard environment variables.**
  A junction or a UNC path that resolves oddly is caught by the resolve step, but
  this has not run on Windows yet. That is the first thing to test on the laptop.
- **The safety floor covers NOVA's own actions, not the programs it runs.** A test
  command from the project's manifest runs with the user's rights, as it would in
  any terminal. The floor stops NOVA from choosing a dangerous command; it cannot
  sandbox a project's own test suite.
- **Dependency install needs the network** and fails cleanly without it.
- **`npm install` runs the project's own scripts** if it has them, which is
  ordinary npm behaviour and outside what a path policy can inspect.
- **The approval dialog is still not in the chat window.** Open, type and click
  stay in the desktop task tab. The harness's own destructive actions are
  refused rather than approved.
