# Upgrade, December 2026

Four commits on `nova-core-3.0`, based on `main` at `9811cde`
("feat(ai): make local Qwen brain default").

| Commit | What it does |
| --- | --- |
| `feat(coding)` | Adds `nova_coding.py`, a one-file coding harness, plus its tests. |
| `feat(providers)` | Free-tier defaults, Groq and OpenRouter alternates, `.env.example`, `docs/FREE_PROVIDERS.md`. |
| `refactor(brain)` | Removes Ollama entirely, adds an opt-in llama.cpp fallback, rewrites the provider status UI. |
| `feat(brain)` | Registers the desktop tools and adds native tool calling so the loop can act on the PC. |

## Apply

```bash
git checkout main
git pull
git checkout -b nova-core-3.0
git am 0001-*.patch 0002-*.patch 0003-*.patch 0004-*.patch
```

If `git am` stops, `git am --abort` puts you back exactly where you were. For one
patch at a time, `git am 0002-*.patch`; to see it before committing,
`git apply --check 0002-*.patch` then `git apply 0002-*.patch`.

Manual fallback: every patch is a normal unified diff. `git apply -3 <patch>`
three-way merges it, or copy the new files by hand (`nova_coding.py`,
`app/brain/desktop_tools.py`, `app/brain/tool_router.py`,
`docs/FREE_PROVIDERS.md`, `.env.example`) and apply the smaller edits to
`app/intelligence/providers.py`, `app/brain/contracts.py`,
`app/intelligence/worker.py` and `app/ui/main_window.py`.

## Tests

```bash
python -m pytest -q --ignore=cloud
```

- Before on `main`: 242 passed.
- After on `nova-core-3.0`: 276 passed, 0 failed.

34 new tests: the coding harness (9), the free providers (7), the desktop tools
(8), the tool router (11), minus the Ollama test that no longer applies.

## What the user has to do once

1. Create one free key and put it in `.env`. Google AI Studio is the default and
   needs no card: https://aistudio.google.com/apikey
2. Or use Groq / OpenRouter (also no card), one line each in `.env`.
3. Nothing else. The Ollama install and the 3-4 GB model download are gone.

## What is honest about this change

- **Free means a free account.** No provider serves a useful model with no
  account at all. Every free tier in `docs/FREE_PROVIDERS.md` needs one free
  signup and one key, and none of them needs a card.
- **The zero-key path is a real trade-off.** llama.cpp on this laptop needs no
  account and no network after the download, and it is slow and weak: a few
  tokens per second and worse answers than the free cloud tiers. It is off by
  default (`NOVA_ENABLE_LOCAL_LLAMA=false`).
- **Chat can now inspect the PC, not change it.** `list_windows` and the fixed
  read-only diagnostics run from chat. Anything that opens, types, clicks or
  sends a shortcut stays in the reviewed desktop task flow, because the approval
  round is not wired into the chat window yet. The brain already returns those as
  `pending_approvals`; wiring the dialog is the next step, not a hidden switch.
- **The Charon voice is not in this change.** It was cloud TTS, and Google's
  pricing page does not list the TTS models, so its free-tier status is
  unconfirmed. Assume it needs a key that can bill. The free voice stays Piper.
- **Windows is still untested by me.** These changes were built and tested on
  Linux, with PySide6 installed so the whole desktop suite runs. Run
  `python -m pytest -q --ignore=cloud` and `python nova_coding.py --selftest` on
  the laptop first; both are quick and neither needs a key.

## Rollback

```bash
git checkout main
```

Nothing outside the repository is modified by these commits. The coding harness
writes its checkpoints under `.nova_coding/checkpoints/` inside whichever project
it works on, and `NOVACoder.restore(checkpoint)` undoes a run.
