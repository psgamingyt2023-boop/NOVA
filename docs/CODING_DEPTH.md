# What NOVA's coding harness actually understands

A file list is not understanding. This is what the harness knows before it
changes anything, what it checks before it says done, and where the limits are.

## 1. The code graph

`app/coding/code_graph.py` reads the project and builds:

- **definitions**: every function, method and class, with file and line;
- **imports**: what each file imports, and what imports it;
- **call sites**: which symbols call which.

Python is parsed with `ast`, so those three are exact. JavaScript, TypeScript,
Go, Rust, C/C++ and Java get a pattern reader: it finds definitions, imports and
call shapes, but it cannot resolve a method on an object. When any file was read
that way the graph says `exact = False`, and the plan says "patterns only".

Cached in `.nova/graph.json`, keyed by the size and mtime of every file read, so
a second run costs nothing and an edited file invalidates it.

The question it answers, for the symbols a task names:

```
- validate_token defined in app/core/auth.py:5
  called by: login, handle_request, Session.refresh
  files that feel it: app/api/routes.py, app/core/auth.py
```

## 2. A plan he can read first

Before the first edit, the plan card shows: the goal, the steps, the files, what
the graph says the change reaches, anything this repo has already refused, and
what the tests should say afterwards ("the failures in the baseline must be
gone, and nothing that passed before may fail afterwards"). It has its own pane
in the live view.

## 3. Self-review before "done"

After the tests run, `app/coding/self_review.py` reads the run's own diff and
reports what a green suite will not catch:

| rule | what it catches |
| --- | --- |
| `debug-output` | a print or console.log left in the change |
| `bare-except` | an except that hides every error |
| `swallowed-error` | an except whose whole body is `pass` |
| `secret` | a key, token or password written into the source |
| `signature-change` | a changed signature whose callers were not touched |
| `skipped-test` | a test skipped to make the run pass |
| `breakpoint` | a debugger statement going in |
| `todo`, `commented-code`, `untested` | notes, not demands |

Every finding quotes a line that is really in the diff, so it cannot invent
work. Findings appear in the result summary; a `fix` finding is the harness
telling the truth about its own change, not a claim that it fixed it.

## 4. Failure memory per repo

`.nova/failures.json` records a refused edit or a failing test with a signature
that ignores line numbers. The next plan in that repo gets:

```
This project has already refused these attempts. Do not repeat them:
- edit on shop/cart.py failed twice: find text appears 0 times
```

It stores failures only: no code, no secrets, nothing from outside the project.
Deleting the file is safe.

## 5. One operation, not a pile of edits

On a green tree the harness applies up to `test_batch` edits (default 3) before
running the suite, so a change that spans files is one checkpoint, one review
and one summary. On a red tree every edit is tested immediately, because that is
a repair loop and each edit has to be measured.

## What this does not do

- It cannot resolve a method called on an object in a non-Python file, or a
  dynamic import, or a string-built function name.
- The self-review is rule based, not a second model reading the diff. It will
  miss a design problem.
- Multi-file batching means a broken intermediate state is possible on a green
  tree; the suite runs at the end of the burst, not after each file.
- None of this has been run on his Windows machine yet. It is tested here and on
  the Windows CI runner, which is not the same as a real project of his.
