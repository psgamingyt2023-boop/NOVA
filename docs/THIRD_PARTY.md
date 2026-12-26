# What NOVA borrowed, and from whom

NOVA is written for Poorav. Some of what it does was learned by reading other
people's work, and this file records exactly what, so the debt is visible and the
licences are respected.

## OpenUltron

- **Repository:** https://github.com/codeWithNitish01/OpenUltron
- **Licence:** Apache License 2.0
- **Read on:** 26 December 2026, from `src/ultron/server/pilot_mode.py`,
  `src/ultron/pilot_cursor.py`, `src/ultron/cursor_render.py` and
  `src/ultron/server/desktop_control.py`.

**What NOVA took: the approach, not the code.** No file, function or line from that
repository is copied into NOVA. What was learned and reimplemented in NOVA's own
terms:

1. **A named-action vocabulary instead of coordinates.** Pilot drives a PC by asking
   for a control's visible label ("click Save") and resolving it against the
   accessibility tree, rather than asking a model for a pixel. NOVA does the same in
   `app/platform/element_locator.py` and the `click_target` and `find_on_screen`
   tools, and adds a refusal when the name matches nothing or matches two things.
2. **A cursor that belongs to the assistant.** A pointer drawn in the assistant's own
   colour with its name on a pill, gliding to the target and marking the click, so an
   action is something the user watches rather than something that happens off
   screen. NOVA's version is `app/ui/action_overlay.py`, drawn with Qt rather than
   the layered-window and per-pixel-alpha approach Pilot uses on Windows.
3. **Checking the result rather than trusting the call.** Pilot re-reads the page
   after acting and reports a hold it could not get past. NOVA's `click_target` and
   `open_app` now compare the screen and the window list before and after, and say
   plainly when they cannot confirm what happened.

Apache 2.0 asks that a derivative work keep the notices and say what changed. NOVA is
not a derivative work of OpenUltron: nothing was copied, so no notice is carried into
the source. This file is the record of the reading, and the licence text is at
https://www.apache.org/licenses/LICENSE-2.0.

## Kokoro voice (OpenUltron's voice)

- **Engine:** `kokoro-onnx`, MIT licence. **Model:** Kokoro-82M, Apache License 2.0.
- **What NOVA uses it for:** the spoken voice, as `bm_george`, which is the default
  speaker in OpenUltron's speech stack. The two model files are downloaded once from
  the release the library publishes them from and kept in the app's folder; they are
  not redistributed with NOVA.
- **What is the same and what is not:** the engine, the default speaker and the
  language are the same. OpenUltron's style also comes from the reply text itself,
  which NOVA writes in his own register already. The rest of its speech stack (cloud
  OpenAI, Cartesia and ElevenLabs backends) is not used: NOVA speaks offline with
  Kokoro and falls back to Piper.

## Piper voices

NOVA speaks with Piper (`piper-tts`, MIT) offline, and with an online neural voice
when a key is present. The voice names offered in Settings, including the British
male voice that OpenUltron defaults to, are listed so he can choose what he hears;
no voice model from OpenUltron is bundled or downloaded by this build.

## Everything else

The rest of NOVA - the orb, the routing, the memory, the installer, the tests - is
written for this project. Where a library is used, it is named in `requirements*.txt`
with its licence in the usual place for that library.
