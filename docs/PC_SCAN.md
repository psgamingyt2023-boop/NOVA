# Virus scan and the second opinion

NOVA does not ship a virus engine. It drives the one Windows already has, and it
looks in the places a signature scanner does not.

## What it drives: Windows Defender

Through Defender's own interfaces (`Get-MpComputerStatus`, `Get-MpThreat`,
`Get-MpThreatDetection`, `MpCmdRun.exe`):

- quick and full scans, with real progress when Defender reports a percentage and
  an honest "still working" when it does not
- the threat list, each one turned into a plain sentence
- scan history
- plainly, when Defender is off, when another antivirus has taken over, and when
  elevation is needed

Removal happens only for one threat you pick, after a dialog that names it.

## The second opinion Defender does not give

- **Start-up entries**: registry Run/RunOnce keys and both Startup folders, with
  the exact path each one runs.
- **Scheduled tasks**: created in the last two weeks, or running from a temp,
  downloads or public folder.
- **Recently changed executables and scripts** in Desktop, Downloads, Documents
  and Temp, with signature status where Windows can report it.
- **Browser extensions** added to Chrome, Edge or Brave in the last month.
- **Unusual listeners**: ports listening from a program in a temp folder, or one
  NOVA cannot name.
- **Hosts file edits**: entries pointing real names at another address.

Each finding is one sentence, the exact location, a risk level, and a line in the
audit log at `%LOCALAPPDATA%\NOVA\audit\pcscan.jsonl`.

## What it will not do

It reports. It does not remove, disable or "clean" anything. The single action
available is moving one confirmed file into a reversible quarantine: a false
positive that deletes a file is worse than a virus it reports.

## Honest limits

This is a Defender driver plus a persistence and change scan. It has no signature
database of its own, so it will miss things a dedicated product catches. The
checks are heuristics: a new task in a temp folder is suspicious, not guilty.

## Where the code lives

`app/platform/defender.py` and `app/platform/persistence_scan.py`, with the panel
in PC tools.
