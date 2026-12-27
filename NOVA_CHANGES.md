# What NOVA changed from Open Ultron

NOVA is a fork of [Ultron (Open Ultron)](https://github.com/codeWithNitish01/OpenUltron),
used under the Apache License, Version 2.0. The upstream `LICENSE` and `NOTICE` are
kept, and the upstream copyright notices are retained unchanged in both.

Copyright 2026 Poorav Solanki. NOVA is not affiliated with or endorsed by Ultron,
OpenJarvis, Hazy Research, the Scaling Intelligence Lab or Stanford University.

## Files changed so far

Every file listed here carries a notice at the top saying it was changed for NOVA.

| File | Change |
| --- | --- |
| `pyproject.toml` | Project name is `nova`, description and authors updated, a `nova` console command added alongside `ultron` |
| `NOTICE` | NOVA's copyright and the fork statement added, upstream text untouched |
| `frontend/index.html` | Window title is NOVA |
| `src/ultron/launcher.py` | The messages a person reads while it starts say NOVA |
| `src/ultron/ultron_desktop.py` | The docstrings that name the assistant and its wake word say NOVA |
| `Start NOVA.cmd` | Renamed from `Start Ultron.cmd`; its messages say NOVA |
| `src/ultron/core/config.py` | The default system prompt is NOVA's: it names itself NOVA, addresses the user as "sir", and replies in Hinglish by default with a plain-English switch |
| `src/ultron/migration/from_nova030.py` | New: on first start, the memories the old NOVA kept in its `memory.sqlite3` are carried into this NOVA's fact store, once, read-only, no duplicates |
| `tests/test_nova030_import.py` | New: five tests for that import - the old database is never modified, a restart does not duplicate, existing facts win, a missing old database is not an error, a dry run writes nothing |
| `src/ultron/launcher.py` | Also: the console's own words say NOVA (shortcut name, window title line, progress lines), and it runs the memory carry-over before starting the app |
| `configs/ultron/prompts/personas/nova.md` | New: the bundled persona, rebranded and with the Hinglish and "sir" rules |
| `README.md` | New header: NOVA, what it is, made by Poorav Solanki, a fork of Open Ultron under Apache 2.0 with their notices intact, not affiliated. The rest is upstream's documentation, kept and labelled as theirs |
| `frontend/src/pages/SettingsPage.tsx` | Its About section is now the shared `AboutSection` component |
| `frontend/src/pages/UltronPage.tsx` | Also: the orb page's own system prompt says NOVA and who made it, addresses him as sir, and replies in Hinglish by default with plain English on request; the spoken-output clean-up renames the model to NOVA and never to Ultron |
| `frontend/src/components/InferenceSourceSetup.tsx` | Also: first start offers NVIDIA Nemotron first, by name, above the local brain; it takes an nvapi- key, tells him where to get one, and submits the engine and model the backend already knows |
| `frontend/src/components/NvidiaNemotronSetup.test.tsx` | New: three tests - it names the provider and where to get a key, it uses the engine and model the backend knows, and it does not call itself Ultron |
| `frontend/src/components/About.tsx` | New: the About section - NOVA, made by Poorav Solanki, a fork of Open Ultron under Apache 2.0 with the upstream notices kept |
| `frontend/src/lib/authorship.ts` | New: the product name, the author and the upstream credit in one place |
| `frontend/src/components/About.test.tsx` | New: three tests - it names him, it keeps the upstream credit and licence, and it does not claim to be upstream |
| `src/ultron/local_brain.py` | New: the offline brain (Ollama) is downloaded only when he asks - temp file, size and zip check, unpack to a temp folder, one move into place, so an interrupted download never leaves half a brain |
| `tests/test_nova_local_brain.py` | New: six tests - it installs a whole archive, refuses a short one, a damaged one and one without ollama.exe, does not download twice, and never damages an installed copy |
| `backend/nova_server.py` | New: the entry point of the backend the installer carries |
| `backend/NOVA-backend.spec` | New: freezes the backend into a folder, so an installed NOVA needs no Python, uv or git |
| `frontend/src-tauri/src/lib.rs` | Also: prefers the bundled backend beside the executable and skips uv, cargo, uv sync, the Rust extension check and the first-run clone when it is there; the clone it still offers for developers points at NOVA, never Open Ultron |
| `frontend/src/lib/update.ts`, `frontend/src/lib/errorReport.ts`, `frontend/src/pages/GetStartedPage.tsx`, `frontend/src/pages/UltronPage.tsx`, `frontend/src-tauri/tauri.conf.json` | Their repo links, update feed and issue URL point at NOVA's repo |
| `src/ultron/server/ultron_brain.py` | Also: a provider key on its own names its provider (NVIDIA first), so a missing ULTRON_PROVIDER line cannot leave him on the local model |
| `src/ultron/server/app.py` | Also: the old NOVA's memories are carried over on the server's own startup, so it happens however NOVA is started - installed app, portable copy, or the console launcher |
| `tests/test_nova_open_site_verifies.py` | New: three tests for the site-open check |
| `src/ultron/server/typing_check.py` | New: judges whether the text NOVA typed reached the field, whether a saved click point still holds the control it was chosen for, and what to say about each - anything it cannot read is not called a failure |
| `src/ultron/server/desktop_control.py` | Also: typing reads the focused field afterwards and says plainly when the text is not there, instead of always reporting "Typed into X" |
| `tests/test_nova_typed_check.py` | New: ten tests - typing, stale click points and scrolling |
| `src/ultron/server/pc_control.py` | Opening an app now waits up to 8 seconds for its window and answers with what it saw; if nothing comes up it says so instead of claiming it opened |
| `src/ultron/server/desktop_control.py` | Added `visible_windows()` so that launch check has something to look at |
| `tests/test_nova_open_app_verifies.py` | New: four tests - the window's title is reported, a missing window is said plainly, a differently named window still counts, and a machine that cannot be checked keeps the old answer |
| `frontend/src-tauri/src/lib.rs` | The bundled Ollama is now preferred beside the executable on x64 as well as ARM64; upstream only did it on ARM64, so an x64 install ignored its own sidecar |
| `frontend/src-tauri/tauri.conf.json` | Also: the Windows bundle says explicitly that it fetches the WebView2 runtime when a machine lacks it, and that it installs for the current user only - the two things that decide whether it starts for him at all |
| `frontend/src-tauri/tauri.conf.json` | Product name NOVA, identifier com.nova.desktop, NSIS-only bundles, description names the fork |
| `.github/workflows/nova-windows.yml` | New: builds the Windows app and publishes `NOVA-Setup-x64.exe` |
| `.github/workflows/{desktop,pypi-publish,autotag,docker-validation,track-clones,claude-issues,claude-review,take-assign}.yml` | Removed: upstream release, PyPI, Docker and bot automation for a product NOVA does not publish |

## What has not been touched yet

The Python package namespace is still `ultron`, and the upstream module names,
tests, docs and CI are unchanged. Renaming an import namespace across a repo this
size breaks things in ways that only show up at run time, so it is done last, after
the fork builds, tests and installs as NOVA.

## What NOVA adds on top of upstream

- PC control by name with a safety floor: look before clicking, refuse when nothing
  or two things match, check the screen before and after, and ask before anything
  destructive with the exact target shown.
- Its own installer, `NOVA-Setup-x64.exe`, which installs over the previous NOVA and
  carries the user's settings and memory across.
- The NOVA voice chain and the offline fallbacks.
