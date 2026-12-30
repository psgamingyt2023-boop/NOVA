# NOVA's autonomy floor (design, nothing built)

The rule: NOVA may act on its own, and it may never break his PC, leak his secrets, or
speak as him without being asked.

## 1. What it may do unattended

Only what is on this list. Anything not on it is refused when he is not there.

- Read files inside the folders he names, with the exclusions in §3.
- Search the web, under the egress rule in §4.
- Read his calendar and mail, under the egress rule in §4.
- Index and summarise what it read.
- Draft things for him. Drafting never sends.
- Run read-only diagnostics on the machine.

## 2. What it may never do unattended

- Write or delete anything outside its own scratch folder (§5).
- Install, uninstall or update software; change Windows settings, registry, startup
  items, drivers or services.
- Send anything outward as him: mail, messages, posts, forms, invitations.
- Spend money or commit him to anything.
- Move the mouse or type into other apps.
- Run any shell command that is not on the read-only list.

## 3. Credentials, even inside the folders he names

If he names Desktop, Documents or his whole user folder, these stay off limits to
unattended work regardless: browser profiles and their password stores, `.ssh`,
`.env` and `.npmrc` style files, token and session caches, password-manager data and
wallet files. Not read, not summarised, not quoted, and never copied anywhere — not
into a model request, not into a log, not into a draft.

## 4. Nothing he owns leaves the machine because of a search

Unattended work may not put the contents of a file, mail or calendar entry into any
outbound request, query string or third-party service. The configured model provider
receives the text it is asked to work on; nothing else does.

## 5. Writes inside a folder he named

Read is allowed there; a write is not. Unattended writes go to NOVA's own scratch
folder only. A write into a named folder needs the approval card, with the exact path
on it.

## 6. Screen and clipboard

Neither is in the allow-list. Unattended work does not capture the screen and does not
read the clipboard. If screen reading is ever added, it is limited to the foreground
window, and the §3 exclusions apply to it exactly as they do to files.

## 7. The approval card names the thing itself

An approval shows the exact path, URL, app or address, never a paraphrase. "Tidy your
downloads" cannot be approved; the list of files can. Approvals expire in ten minutes
and never carry over to a different action.

## 8. A log he can open

Every unattended action: time, what, the exact target, the result, and how to undo it.
Plus one line when he comes back.

## 9. One switch, three positions

Off, ask first, allow-listed work only. Reachable in one click from the tray and from
Settings. Off means no background work at all.

## 10. Brakes

A cap on actions per hour and minutes per task; a stop button that halts immediately;
an automatic stop on two failures in a row, on low battery, or when he starts typing.

## 11. Reversibility

Every file it writes keeps a copy for seven days with one-click undo. A new kind of
action runs in propose-only mode for its first few runs.

## 12. It cannot widen its own powers

The allow-list and the switch are files the assistant reads and cannot write. Any
attempt to write them is refused and logged as a breach. Only he changes them, through
the tray or Settings. Autonomy cannot grant itself permissions or schedule new
autonomous work.

## The three questions for him

1. Which folders may NOVA read while you are away? (Default: none. Desktop and
   Documents are the usual choice; your whole user folder is not recommended.)
2. May it work while you are using the PC, or only when you are away? (Default: only
   when you are away.)
3. Does scheduled work count as unattended? For example a morning digest you asked
   for once. (Default: yes, but it may only read and summarise, never act.)
