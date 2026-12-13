# The check panel repairs itself

A red row is a thing to fix, not a thing to hand over. Every failing check gets a
repair attempt, and the row turns green on its own when the repair works.

| Check | What NOVA does |
| --- | --- |
| Config missing or malformed | Rebuilds it from defaults, keeps every value that still works, never overwrites a working key. The previous file is kept, so it can be undone. |
| Memory file locked, corrupt or unwritable | Copies the broken file aside, rebuilds it, copies back the rows that still read, and says what was recovered. Undo restores the original. |
| Provider unreachable or key rejected | Tries the next configured provider, then says exactly which error came back from which provider. |
| Microphone permission or device problem | Reopens the device; when Windows privacy is blocking it, names the exact setting and its registry path. |
| Wake phrase model missing | Downloads it, or switches to the fallback listener and says so. |
| No speech voice | Switches to written replies. |
| Missing dependency | Installs it into NOVA's own environment. |

Each repair is one line in the panel and one line in the audit trail. Nothing
touches personal data without a copy that can be put back.

## When nothing can be repaired

The panel offers one file: a diagnostic report with the NOVA version, the OS build,
every check result, the repairs attempted, the last errors with credentials
scrubbed, and how to reproduce it. It contains no keys and no saved memory, so it
can be sent as it is.

Written to `%LOCALAPPDATA%\NOVA\reports\NOVA-diagnostic-<version>-<time>.md`.

## Where the code lives

`app/core/self_heal.py` (the repairs), `app/core/diagnostics_report.py` (the file),
`app/ui/health_dialog.py` (the panel).
