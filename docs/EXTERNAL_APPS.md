# Working in the user's own applications

NOVA can now act where the user actually works: VS Code, a terminal, Chrome and
WhatsApp. This document says what is built, what it refuses to do, and what has
not been run on a real Windows desktop yet.

## The control hierarchy

Every action uses the first tier that can reach the target, in this order:

1. **The accessibility tree.** The app's own published structure: names, roles,
   values. This is how a person using a screen reader would drive it, and it is
   the only tier that survives a window being moved.
2. **Keyboard and clipboard.** Real keystrokes and a real paste, when the app
   publishes nothing usable.
3. **Coordinates.** A pixel click, last. It is last because it hits whatever is
   under the pixel when a dialog opens or a theme changes.

`driver.py` records which tier each action used (`last_tier`), so the audit log
can show when NOVA fell back. On Windows the tree comes from UI Automation via
the optional `uiautomation` package; without it, NOVA says the tree tier is
unavailable and uses keys and clipboard instead of pretending.

## What is real, and what is not simulated

- **Files are edited by NOVA's own engine, not by typing into the editor.** The
  engine has the safety floor, the syntax check, the checkpoint and the diff.
  Keystrokes have none of those, and a keystroke can land in the wrong window.
  VS Code is opened with `code --goto file:line` so the caret lands on the line
  that changed, and the user watches it happen where he works.
- **Commands run in a visible terminal**, through the fixed-argument runner and
  the same `safety_policy.check_command` the rest of NOVA uses. A command the
  floor denies never reaches the terminal, whatever the model asked for.
- **Reading a page is an allow** (it types nothing, sends nothing). **Typing,
  clicking and sending are confirms**, every time, with the exact target and the
  exact words on screen before the yes.
- **Nothing posts in the background.** `WhatsAppAgent.compose()` types a draft and
  says it has not been sent; `send()` asks first. There is no setting that turns
  the question off.

## The four parts

| Part | Module | What it does |
| --- | --- | --- |
| External coding agent | `coding_agent.py` | Opens the project in the editor and a terminal, keeps the editor on each changed line while the harness works, and reports what opened, what changed and what ran |
| App control | `browser.py` | Chrome: open a URL, search, read the page, fill a field, click. WhatsApp: open a chat, compose, send after approval |
| Brief to prompt | `brief.py` | Turns a plain-English brief into a real prompt for a chat model, a coding tool, a freelancer, or a GitHub issue, then hands it back (clipboard, file, or opens the site without sending) |
| Multi-AI collaboration | `multi_ai.py` | Off by default. When on, asks ChatGPT and Claude in Chrome and assembles what it could read. See the warning below |

## The switch that stays off

Multi-AI collaboration is off until the user turns it on, and the checkbox says
what it is:

> Asks ChatGPT and Claude through their web pages in Chrome. This breaks their
> terms of use (an account can be limited or closed), it stops working whenever
> they change their page, and the code it collects is worse than the same models
> give through an API. Off by default, untested against their live sites, and not
> a supported path.

It has never been run against their live sites, and nothing here claims it works
today. The mechanism is real: it opens the pages, types the request (with an
approval), reads the accessibility tree and assembles the text it found.

## What has not been run on Windows

Everything below is written, guarded and tested against fakes, but has never met
a real Windows desktop:

- `GetForegroundWindow` and the other `ctypes` window probes in
  `app/platform/activity_context.py` (from the earlier round).
- The UI Automation calls in `driver.py`: `GetRootControl`, `WindowControl`,
  `Control(...).Exists`, `InvokePattern`, `ValuePattern`, `BoundingRectangle`.
- `pyautogui` keystrokes and `pyperclip` clipboard access.
- Launching VS Code, Windows Terminal, Chrome and WhatsApp through their real
  executables and their window titles.
- Reading Chrome's accessibility tree: Chrome publishes it only when a screen
  reader or UI Automation client asks, and the shape of the tree differs between
  versions.
- WhatsApp Desktop's element names ("Search", "Type a message") — these change
  between releases and are the most likely thing to break first.

## What the user has to run to check it

On the Windows laptop, in order, from the repo root:

1. `pip install -r requirements.txt uiautomation pyautogui pyperclip`
   (the three automation packages are optional and are not in `requirements.txt`
   because they are only needed for this layer).
2. `python -m pytest -q` — the suite must stay green on his machine.
3. `python -m nova_coding --doctor` — confirms the toolchain it can see.
4. Start NOVA, open **Code Studio**, tick *Let NOVA open and drive apps on this
   PC*, choose a small project folder, and press **Open project in VS Code**.
   Expected: VS Code opens that folder and the terminal opens in it, and a yes/no
   question appeared first.
5. Type a tiny task ("add a docstring to the first function in X"), press **Fix
   it**. Expected: the editor jumps to the changed line, the tests run in the
   visible terminal, and the live code pane streams the model.
6. With the same folder chosen, press **Copy prompt** after writing a brief:
   expected, the prompt lands in the clipboard and nothing is sent.

If any of steps 4 to 6 misbehaves, the useful detail is the audit log line for
the action (Voice tab → **Open audit log**) plus the window title it was trying to
reach.
