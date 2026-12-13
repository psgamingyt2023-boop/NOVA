# Building an app from a sentence

Type or say what you want ("build me an app that keeps my notes and shows them
back") and NOVA builds it in a real folder, runs it, and checks that it works.

## The five stages, each one visible

1. **Plan.** The stack, why that stack, the files it will write, the command that
   starts it, and how it will be checked. This appears in the live view before a
   single file is written.
2. **Scaffold.** A folder under `%LOCALAPPDATA%\NOVA\NOVA apps\<name>` (or
   `~/NOVA apps` on Linux), with the files written from the plan.
3. **Install.** Dependencies go into that folder's own `.venv`. The system Python
   is never touched.
4. **Verify.** It starts the app, waits for it to answer, and checks that something
   actually rendered, not just that the process survived.
5. **Fix.** If the check fails, it reads the error, proposes one patch, applies it,
   and checks again. Three rounds, then it stops and tells you what is still broken.

## What it will not pretend

- **A desktop window cannot be proved here.** The process can be started, but a
  window needs a screen. Those builds come back marked "unverified", with the
  reason, never as done.
- **A paid service cannot be finished.** If the description needs Stripe, Twilio,
  a paid API or an account, the plan names it, builds a local stand-in, and lists
  that part under "not finished".
- **Stop is immediate.** The stop button kills the running app process, not just
  the next step in the loop.

## What you get at the end

Where the folder is, how to start it, what it needs, and anything still unfinished.
A packaged build on request.

## Where the code lives

`app/coding/app_builder.py` (plan, scaffold, install, verify, fix), with the live
view in Code Studio and the worker in `app/coding/app_builder_worker.py`.
