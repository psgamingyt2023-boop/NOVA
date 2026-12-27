# NOVA upgrades, as they land

A running list. Each line is something that changed how NOVA behaves, not how it
looks. Numbered in the order they landed; nothing is added to make a number.

## Round 1 - the twenty he approved

1. Updates itself from the tray: downloads the new build, checks it against the
   published SHA-256 and byte size, installs silently and restarts. A failed
   download leaves the old install untouched.
2. Asks for the AI key in a window when none is set, and says so in the tray until
   it is done, instead of quietly answering with the slow local model.
3. Memory works at all: the store no longer needs a native extension that was
   never in the package.
4. "Set brightness to 40" actually changes it, or says plainly that the monitor
   will not allow it.
5. Natural voice: no dropped pitch, no slowed rate, no metallic effect.
6. The orb leaves the screen when nothing is happening and slides up from the
   middle of the taskbar when NOVA listens, thinks or speaks.
7. Push-to-talk: hold a key (right Alt by default, changeable) anywhere in Windows,
   release to be answered, and it cuts off speech when pressed.
8. The tray and the About page show which build this is.
9. Nothing in the app can open the original Ultron any more.
10. The cost comparison panel is gone.
11. Automatic memory: durable facts are extracted from ordinary conversation, kept
    locally, and can be read and deleted.
12. Background tasks: give NOVA a job, close the window, and it reports through the
    tray when it is done.
13. PC commands that match the fast path answer in 0.04 s instead of 4.79 s.
14. Long text is pasted rather than typed character by character.
15. "What can you do" is built from the tool list, not from a sentence that can
    drift.
16. Failures say what failed and what can be done instead of "Unknown action".
17. "What's this?" reads the window he is looking at, locally, with no screenshot
    upload.
18. Clipboard actions are recognised ("summarise what I copied"), and a clipboard
    that cannot be read no longer takes the reply down with it.
19. Volume and media control by voice.
20. Screen capture photographs the monitor the cursor is on.

## Round 2 - from testing v1.1.27

21. Compound commands: a sentence with more than one action is split into steps,
    run in order, and each step is reported. It stops at the first failure and
    names that step instead of claiming the rest worked.
22. "Open WhatsApp in Chrome" opens it in that browser instead of searching Google
    for the words.
23. The AI key has three ways in: the startup window, the tray item, and
    "set my NVIDIA key to nvapi-..." in chat, which saves it without a restart.
24. The startup log says whether a key was found and where it looked.
25. The orb is the size of a taskbar icon instead of a 96 px badge.
26. Learn my voice: three read-aloud lines build a voiceprint that stays on this
    PC; NOVA then answers only him.
27. A separate switch to stop answering only him without throwing the voiceprint
    away, and a separate "forget my voice" that deletes it.
28. Push-to-talk always answers, whatever the voiceprint decides.
29. The tray says where the voiceprint lives and that it never leaves the machine.
30. Every update step is written to desktop.log, and the version row in the tray is
    a real row that answers when clicked.

## Round 3 - the updater test build

31. When another voice speaks and the voiceprint is on, NOVA says "I only answer
    sir." once, instead of ignoring it in silence every time.
32. desktop.log rotates at 4 MB, keeping one previous file, so the file that
    diagnoses his machine cannot grow until it is useless.
