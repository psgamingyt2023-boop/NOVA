# The PC control self-test

One button, about ten seconds, and a straight answer about whether NOVA can drive
this PC.

## What it does

1. Opens Notepad.
2. Waits for its window to appear.
3. Focuses it.
4. Types a short marker line.
5. Reads the window title back (Notepad marks a changed document, which proves the
   text reached the window).
6. Captures the screen and refuses a blank capture.
7. Reads the marker back out of the window through UI Automation. If the
   accessibility tree cannot be read, the step says so instead of claiming success.
8. Closes Notepad without saving, and only ever presses the button that discards
   the document.

## What it reports

One line per step: green, or the exact call that failed with the Windows error it
returned (for example `winerror 5, Access is denied`). The screenshot path is
included, so the capture can be looked at.

## What it proves, and what it does not

It proves that on this machine, in this Windows, with this build: a process can be
started, a window can be found and focused, text can be typed into it, the window
can be read, and the screen can be captured.

It does not prove that every app behaves like Notepad, that a specific app's
controls are reachable, or that anything outside this desktop works. A green run
is a floor, not a guarantee.

## Where the code lives

`app/platform/pc_selftest.py`, with the button in PC tools.
