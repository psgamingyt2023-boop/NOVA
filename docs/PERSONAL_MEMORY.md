# NOVA's personal memory

NOVA keeps a record of the things you tell it about your life, on your PC, and
shows you every row of it. The difference between a companion and spyware is
entirely in the visibility and the restraint, so both are enforced in the code
rather than promised here.

## What is stored

One SQLite file: `%LOCALAPPDATA%\NOVA\NOVA\personal.sqlite3`.

Each row is one fact, with a kind, a subject, the date, and where it came from:

| kind | what it is | example |
| --- | --- | --- |
| `person` | someone you mentioned and what they are to you | `my sister Riya` |
| `preference` | something you like, dislike or prefer | `I love filter coffee` |
| `thread` | something you are carrying | `I'm working on the installer` |
| `day` | a notable day, in your words | `today was rough` |
| `self` | something you said about yourself | `I'm 26 and I live in Delhi` |

`source` is `said` when it came from your own message. Nothing is recorded from
keystrokes, screen contents or app usage, and no mood is ever inferred from
behaviour. If a mood is ever recorded, it is because you said it.

## How private it is

Every row has a sensitivity:

- `normal`: may be included in a request when it is relevant to that turn.
- `personal`: family, relationships. Kept on this PC, never sent in an ordinary
  prompt.
- `sensitive`: health, money, conflict. Same, and excluded even from most
  explicit retrievals.

Three rules hold in the code:

1. Retrieval for an ordinary turn reads only `normal` rows
   (`PersonalMemory.format_context` with `allow_personal=False`).
2. Only the rows that match the current turn are retrieved, never the whole
   store. A question about something unrelated retrieves nothing.
3. There is no export, share or send path in `app/core/personal_memory.py`. Not
   a disabled one: none exists.

## Seeing, correcting, deleting

The Memory tab lists every row with its kind, subject and sensitivity. You can
edit any row, delete any row, or clear everything from Settings.

Deletion is a real `DELETE`. No tombstones, no soft flags, no copy kept.

## Care check-ins

Two observable things, nothing inferred: how long NOVA has been open, and the
time of day.

- A long session gets one short line. Late at night gets one nudge.
- `Rarely` (default) nudges after 2.5 hours; `Normal` after 1.5 hours. At most
  one line per 90 minutes (45 in Normal).
- No line is ever repeated. Every line said is recorded in `care_log`, and a
  used line is never chosen again.
- No lectures, no health advice, no comments about sleep every night, no
  exclamation marks. Turn it off in Settings and it says nothing at all.

## The setting

Settings > Memory: `Keep a personal record` (on by default, plainly visible, not
buried under Advanced) and `Care check-ins` (Off / Rarely / Normal).

Turning the record off stops new captures and stops personal context from
reaching a prompt. It does not delete what is already there; the Memory tab
does that, on purpose, as a separate act.
