# Spoken approval, proactive conversation, and the audit log

Third change set, on branch `nova-spoken-and-proactive`, based on
`nova-safety-and-live-view`. Review order stays #6, #7, #8.

## 1. Spoken approval

`app/voice/spoken_approval.py` asks the question out loud, listens, and answers a
*confirm* only.

- The question names the action and the exact target: "Sir, shall I delete file
  on notes.txt? Say yes or no."
- A clear yes allows it. A clear no refuses it. Silence, "maybe", or anything
  mixed ("no, do it") refuses it, and the question is asked once more before
  giving up.
- **A spoken yes can never widen the floor.** If the safety policy returned deny,
  this module refuses without even offering the question, and says so. A voice is
  the easiest thing in a room to fake, so it is not a way past the floor.
- Hinglish is understood: "haan", "haan kar do", "theek hai", "nahi", "mat karo".
- Every answer is written to the audit log with route `spoken`.

`app/voice/approval_bridge.py` carries the words from the Qt voice listener on
the UI thread to the worker that is waiting for an answer. Anything said before
the question is dropped, a disarmed bridge ignores speech, and silence times out
instead of hanging.

The Voice tab has one checkbox: *Ask me out loud before any destructive action*.
When it is on and the listener is running, the coding harness asks out loud for
destructive steps. When it is off, those steps are refused instead of run.

## 2. Proactive conversation, with a dial

`app/core/proactive.py` decides whether NOVA may speak first, and what it would
say. Default is **rarely**.

- **Modes:** off, rarely (after a 180-minute stretch), normal (after 90 minutes).
- **Suppression wins over every trigger:** off, quiet hours (22:00 to 08:00,
  wrapping midnight), a snooze, a call, a full-screen app, being away from the
  desk, a 45-minute minimum gap, and one line an hour.
- **A reason is required:** a long stretch in one app, a project NOVA remembers
  from the foreground window, or the user coming back after a break. No reason,
  no line. It does not fill silence.
- **Never the same opening twice** while alternatives are unused; the used
  openings persist across restarts.
- **Trivially silenceable:** the mode combo has Off, and *Silence for an hour*
  sits next to it. Off is persisted and survives a restart.

`app/platform/activity_context.py` is what it may read: the foreground window's
title and process name, whether that window covers the screen, whether the title
looks like a call, seconds since the last input, and how long this session has
run. No keystrokes, no screen contents, no history.

## 3. The audit log

`app/core/audit_log.py` writes two files side by side in the app data folder:

- `actions.log`, one readable line per action: time, OK or FAIL, action, target,
  decision (allow / confirm / deny / stopped), route (policy / spoken / dialog /
  auto), and a short detail.
- `actions.jsonl`, the same records for machines.

Secrets are redacted before anything is written: API keys, GitHub tokens, Google
keys, bearer values, `password=` style pairs and long base64 blobs. The file
rotates at 1 MB and keeps the previous one as `.1`. *Open audit log* in the Voice
tab opens the readable file.

## Tests

`python -m pytest -q --ignore=cloud`

- `nova-safety-and-live-view`: 299 passed
- `nova-spoken-and-proactive`: **360 passed, 0 failed**

New here: 5 for the audit log, 24 for spoken approval (including the
deny-cannot-be-approved case and the Hinglish answers), 18 for the proactive
engine, 4 for the answer bridge.

## What a proactive assistant gets wrong in practice

- **It interrupts at the worst moment.** Full-screen detection and call detection
  catch the obvious cases. A shared screen in a windowed call, a recording, or a
  quiet room where speech is unwelcome are not detectable, which is why the
  default is rarely and Off is one click away.
- **Repetition is what makes it hateful.** Three phrasings per trigger is thin.
  After the third line it starts reusing them, and that is the point where most
  people turn it off. The right fix is more phrasings and a memory of which ones
  the user ignored, not a louder voice.
- **Its reasons are shallow.** A long stretch in one window is not the same as
  being stuck. It will sometimes be wrong about whether you want company.
- **Timing follows a timer, not a conversation.** The tick is once a minute, so a
  line can arrive a little after the moment it would have been welcome.

## What is untested on Windows

- `activity_context.py` calls `GetForegroundWindow`, `GetWindowTextW`,
  `GetWindowRect`, `GetSystemMetrics` and `GetLastInputInfo` through ctypes, and
  `psutil` for the process name. On this machine it returns empty fields, which
  is why every probe is guarded and the engine stays quiet when it has no
  context. It has never run against a real Windows desktop.
- The spoken round trip depends on the existing Vosk listener being enabled and
  recognising the answer. I have not been able to run the microphone path at all;
  the parsing, the bridge, the default-to-no behaviour and the audit entries are
  tested with injected speech.
- `psutil` is already a NOVA dependency for diagnostics; if it is missing, the app
  name comes back empty and the long-focus trigger simply does not fire.
