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

## Kinds of record

| kind | what it is | example |
| --- | --- | --- |
| `person` | someone he mentioned, and what they are to him | `my sister Riya lives in Bangalore` |
| `place` | home, school, work, a city that matters | `I live in Delhi` |
| `preference` | something he likes, dislikes or prefers | `I love filter coffee` |
| `commitment` | something he said he would do | `I have to submit the installer by Friday` |
| `thread` | something he is carrying | `I'm working on the installer` |
| `day` | a notable day, in his words | `today was rough` |
| `self` | something he said about himself | `I'm 26 and I live in Delhi` |
| `state` | how he says he is doing, and when he said it | `I'm exhausted today` |

A `state` row is what he said. Nothing is inferred from behaviour, keystrokes or
how long a window was open.

## Capture is automatic

Every turn is read, with no command and nothing to remember to do:

- the pattern layer runs every time, for free, on the obvious things;
- a small model pass runs only on a turn that clearly contains personal content
  and only when the patterns found nothing;
- noise is dropped: greetings, questions, "ok", "thanks";
- the same person or preference is one row, updated with the new detail and the
  new date, with a mention count, not a second row;
- secrets never reach the store: keys, tokens, card numbers, OTPs and passwords
  are scrubbed before anything is written.

## Forgetting

- `forget that` removes the most recent fact.
- `forget about Riya` removes every row that mentions her, in any field.
- The Memory tab deletes any single row, and "Forget everything" clears the store.

All of it is a real `DELETE`, and the derived summary is rebuilt immediately, so
nothing survives in the condensed profile either.

## The condensed profile

Rows are folded into a short profile per section (people, places, preferences,
what he is carrying, how he has been). It is derived and rebuildable: the
originals are never replaced by it, and deleting a row removes it from the
summary too.

## Permanence

- The store lives at `%LOCALAPPDATA%\NOVA\NOVA\personal.sqlite3`.
- "Backup folder" in the Memory tab picks a place for copies; "Back up memory"
  writes one; "Restore from backup" puts one back, and refuses a file that is not
  a NOVA memory backup.
- Reinstalling or upgrading does not touch that folder, so a new build finds the
  same records.
- A database written by an older build is upgraded in place: new columns are
  added, no row is lost.

## What does not travel

Family, feelings, health and money are marked personal or sensitive and never
enter an ordinary prompt, even when he mentions the person by name. They inform
NOVA's own care and they are visible in the Memory tab; they are not handed to a
cloud model unless a turn explicitly asks about them.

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
