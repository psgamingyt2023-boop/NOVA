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

## Round 4 - the brain, in his words

33. NOVA answers with NVIDIA whenever an NVIDIA key exists anywhere, including the
    keys file his old Ultron install left in C:\Users\<name>\OpenUltron. The key is
    copied into NOVA's own file on first start; nothing is asked of him.
34. A line in the keys file saying "ollama" or "local" no longer sends the brain to
    OmniRoute, which is not installed. A provider name that names no cloud provider
    is ignored, and the key decides.
35. Settings > AI provider comes first, NVIDIA at the top, with the key box on the
    same row. It shows the active source in plain words and never says "bundled
    Ollama default" - that string is gone from the code and the bundle.
36. When no key is set and no local model is installed, the screen says exactly that
    instead of naming a local brain that is not there.
37. The chat window carries one line at the top: "Brain: NVIDIA (model)" or "Brain:
    no key set", so what answers is visible without opening Settings.
38. When a key exists but the provider fails, NOVA says so in the reply ("NVIDIA
    didn't answer (401 ...)") before using any local model, instead of falling back
    silently.
39. "Learn my voice", "Answer only me" and "Forget my voice" are in Settings, not
    only the tray, and say where the voiceprint is stored.
40. A new build on disk no longer serves the old page from the webview cache: the
    window compares its build with the server's and reloads itself once.
41. "Learn my voice" in Settings really opens the window on his PC: the frozen server
    is nova-server.exe, so it asks the running desktop app through a request file the
    app polls, and also tries the NOVA.exe beside it. An old request cannot pop the
    window at launch.
42. The brain and its own failure message read keys through one lookup, so a reply can
    no longer say "no key set" while a key is sitting in the file.
43. The key window no longer asks again on every start, and the tray no longer says
    the key is missing, when the key is sitting in an Ultron-era folder: the desktop's
    own key check now imports it the same way the brain does.
44. The updater now proves what it did instead of guessing: a rewritten apply-update.cmd
    waits for NOVA.exe and nova-server.exe to actually disappear (tasklist, and ping
    instead of timeout, which refuses to run with redirected input), runs the installer
    silently, reads the installed BUILD.txt back, and writes every step with a time and
    an exit code to .openjarvis\update.log. The result goes to update-result.txt, and
    the next start tells him "installed" or "did not install" in the tray.
45. The download reports progress in the tray every 20%, so a slow 200 MB download no
    longer looks like a stuck update.
46. If NOVA is still running 25 seconds after handing over to the installer, it says so
    instead of sitting on "updating".
47. The window shows the version it is rendering next to the app's own version, in the
    chat header and in About, and says "reopen NOVA" when they disagree - a stale page
    is now visible instead of invisible.
48. Settings > Updates: this build, the newest release, a Check button, an Update now
    button when there is one, and the last lines of update.log on screen. GitHub being
    unreachable is said as that, not as "you are up to date".
49. Test microphone in Settings > Your voice: records two seconds, says the peak level
    and the device name, and tells him plainly when it recorded silence. "It cannot
    hear me" is now a number instead of a guess.
50. When no AI key is set, the chat window says so in a banner with an Add a key
    button, instead of only a line of small text at the top.
51. Push-to-talk works: the hook failed with error 126 (ERROR_MOD_NOT_FOUND) because
    ctypes assumed a 32-bit return for GetModuleHandleW, so on 64-bit Windows the module
    handle was truncated and SetWindowsHookExW was given a handle naming no module.
    Every signature the hook needs is now declared.
52. A server that dies at startup is retried on another port before it is called a
    failure, and the last lines of desktop-services.log go into the message instead of
    only into a file.
53. The frozen server writes every death to .openjarvis/server-crash.log with a
    traceback (faulthandler included), so a startup crash names itself.
54. If the port answers but is not NOVA (his old Ultron install), NOVA takes another
    port instead of talking to the old brain and serving the old page.
55. The app says "NOVA server" everywhere it used to say "Ultron server".
56. The build's own self-check now asks for the brain, the serve command and the keys
    module by name, so a package that would exit 1 at startup fails in the build.
57. Three failed server starts in a row say what it means: the files may be half
    replaced, run the installer again or read server-crash.log.
58. "Another server is already registered (PID 1648)" is fixed at the root: a recorded
    PID only counts when the process it names is actually a NOVA server. On Windows a
    PID is recycled the moment a process dies, so the record was naming a stranger and
    the guard refused to start. A record that names anything else is cleared and the
    server starts normally.
59. A server killed with taskkill never ran its cleanup, which is how the stale record
    survived. The desktop now recognises that message, clears the record and retries on
    the same port; if a real NOVA server is answering there, it uses it instead of
    starting a second one.
60. The refusal, when it is a real second server, now says so in words he can act on
    instead of an exit code 1 he cannot.
61. The three lines the enrollment window asks him to read say "Nova", not "Ultron".
62. The registration guard has tests: a recycled PID, a dead PID, a live NOVA server, a
    stale record and a real second server are all held to the behaviour fixed in 58-60.

## Round 5 - the day he was at school

63. The floating cursor is on screen for every PC action, not only inside Pilot mode:
    it glides to the target, shows the click ripple, counts what it typed, and stays
    red where it meant to click when an action fails. Always-on-top, never takes focus,
    gone when the action is done.
64. Long multi-step work is a job: the plan is written down before anything runs, the
    steps run in order, a failure stops the job and says which step, progress is
    spoken, the record is on disk so the window can close, and a job interrupted by a
    restart is reported as interrupted instead of forgotten.
65. The window shows the running job and its step, with a Stop button; Settings > Jobs
    lists recent jobs with what each one did.
66. The orb is drawn here, not copied: idle breathes, hearing sends out two rings,
    thinking orbits a comet, speaking is a five-bar envelope, acting sweeps a progress
    arc with a bright head, error is a broken ring.
67. A running job puts the orb in acting and the tray says which step.
68. Welcome back: after two hours away, NOVA says what it actually did in two sentences.
69. The cost comparison panel is gone from the side panel too, and the interface no
    longer calls itself Ultron.
70. A test suite for the classes of fault we have shipped.
71. The tray orb is the same canvas as the window's: rendered by scripts/make_orb_frames.py
    in five voice-level buckets per state, so the small orb swells with the microphone
    instead of looping one clip. Six hues, so the state reads at a glance.
72. The window's orb is the live canvas too: LiveOrb mounts public/orb.html where the old
    canvas was, the page's audio loop still runs (it drives the recorder and levels) but
    draws into a detached canvas, and the orb follows the phase and the microphone level.
73. A job that stopped carries on: the steps that worked stay done, the failed one and
    everything after it run again, and Settings has a "Carry on" button for it.
74. A job step that needs his yes stops the job and says what it was about to do,
    instead of turning into a draft nobody saw while the job carried on.
75. The tray has the job: a row naming the running job and its step, and a "Stop the
    job" item that works without opening anything.
76. The window's orb shows acting while a job runs on the PC, even when the chat is idle.
77. The welcome back also names a reminder it fired for him and a note he told it to keep.
78. "Check this PC" in the tray: it asks the server, the key, the microphone, the hook,
    the window, the tray and the orb, writes the answers to pc-check.txt and opens it,
    so what is broken on his machine is a file he can send rather than a guess.
79. The PC check is in Settings too, not only in the tray: the window asks the desktop
    app through a request file, waits for the report, and shows it in place.
80. The floating orb grows: a taskbar icon at rest, about 110 px while it is listening,
    thinking or talking, one step per frame so it swells rather than jumps, and back
    down when it is done. The bigger sizes are rendered on the drawing thread and the
    cache is bounded, so growing costs neither a freeze nor 100 MB of frames.
81. A job that stopped can be picked up from the tray, not only from Settings, and the
    PC check carries the last lines of both logs so a "no" explains itself.
82. Releases no longer fight over "latest": six tags building at once made one release
    call fail (v1.2.4 uploaded its assets and never published). Nothing reads "latest" -
    the updater reads the release list and compares versions - so it is off.
83. Check this PC also asks whether the PC can speak at all (which voice Windows has)
    and which brain is answering - "a key is set" and "it answers" are different facts.
84. The thinking comet is one continuous tail: thick at a bright head on the rim, thinning
    to a hairline about 150 degrees behind it, riding the rim instead of floating beside
    it, and the tray frames are rendered again from the same canvas.
85. The PC check report copies with one click, because the point of it is that he can
    send it.
86. Every "no" in the PC check carries what to do about it on the next line, so the report
    is useful to him and not only to whoever reads the file.
87. If the app does not answer the Settings check, Settings says so instead of leaving an
    old report looking like a fresh one.
88. The PC check names the installed build, read from the BUILD.txt the installer writes,
    so a report says which NOVA it came from.
89. After an update NOVA checks this PC by itself, once per installed build, writes the
    report, and says something only when a line says no.
90. The after-update check waits for the server to settle and asks again before calling a
    server-shaped check a failure, so a slow start is not reported as a broken update.
91. "What did you do today" is a real tool: it reads the jobs that finished, the ones still
    open, and the reminders it fired, and says so plainly - empty means empty.
92. A finished job says how long it took, in one message, and Settings shows that time in
    the jobs list.
93. The welcome back lands as a notification as well as speech, so it is not lost with the
    sound off.
94. "What did you do today" also lists the PC actions it took, with the lookups left out.
95. The PC check asks about disk space and whether NOVA's own folder can be written - the
    two ways an update fails while looking like nothing happened.
96. A clean check is one line, not a Notepad window: the report opens only when a check
    needs a look.
97. The tray stops calling itself Ultron: "Quit NOVA", "NOVA on GitHub", and the local
    model item no longer says Ultron either. A test now scans the tray's own labels.
98. The tray can restart NOVA without quitting and hunting for the shortcut.
99. Settings can stop a running job, not only carry on a stopped one.
100. The Windows build refuses to ship a frozen backend without orb.html: the page would
     load and the orb would simply be blank, which no test from source can catch.
101. If orb.html is missing from a build, the window shows a plain dot instead of the whole
     interface shrunk into the orb's circle.
102. Settings answers "what has NOVA done?": the sentence, the jobs it finished, the ones
     still open, the reminders it fired and the actions it took, all from the records.
103. The jobs list refreshes itself while a job runs, so a long job does not look stuck at
     step 1.
104. The job record is bounded: finished jobs are trimmed to the last fifty, and a job he
     can still carry on is never dropped.
105. Settings shows the last PC check as soon as it opens, instead of an empty box that
     read as a broken section.
106. A finished job's one line says how long it took.
107. Settings shows each job's plan: its steps, with the one that failed marked, so a
     stopped job says which step stopped it rather than only that it stopped.
108. Settings has the logs: NOVA, services, updates and crashes, the last forty lines
     each, from a fixed list of files - never a path the page chooses.
109. Settings says when each log was last written, and can copy it in one click.
110. The window's title shows the job while one runs ("NOVA - tidy the downloads: step 2
     of 5"), so it is visible in the taskbar when the window is behind something else.
111. Settings can show the whole job list, not only the five most recent.
112. The job routes have a test: start, list, stop and the refusal of an empty job, through
     the real router and a real job store.
113. The three routes Settings fetches (the PC check, the logs, what it did) are tested
     through the real router, because a wrong path there fails silently in the page.
114. A running job shows above the message box, in the window he is already looking at,
     with a Stop button - and the events payload now says which job, so Stop stops that
     one rather than guessing.
115. The welcome back also appears in the window, once, so it is not lost with the sound
     off: the server keeps the last greeting and the page shows it if it is fresh.
116. The About page points at the projects it is a fork of again: its credit links had all
     been rewritten to this fork, so Nitish's work and OpenJarvis were linked to a page
     that is not theirs. The whole frontend test suite is green: 465 tests.
117. The daemon lifecycle test matches the refusal he can act on ("another NOVA server is
     already running"), so the server suite is green apart from three tests that depend on
     a native extension this machine has and a build machine may not.
118. The memory tests assert this fork's contract: memory works without the native Rust
     extension, and when a backend genuinely cannot be built the error says why. The
     server suite is green: 720 tests.
119. The loop-guard test pins what both backends promise - a repeat is blocked and named -
     instead of the Rust backend's exact call index, which failed on every machine without
     the compiled extension.
120. Settings can test the key: one tiny question to the model, and the answer or the exact
     error back - "a key is set" and "it answers" are different facts.
121. Settings shows what each job step returned, so a failed step says its error there
     instead of only in the log.
122. The window's own header and splash say N·O·V·A. They had spelled U·L·T·R·O·N since
     the fork, which is the first thing he sees when he opens it.
