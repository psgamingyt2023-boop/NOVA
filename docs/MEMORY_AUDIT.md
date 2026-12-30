# Does a memory entry ever reach a cloud prompt?

The question is not "does the code look like it filters". It is: plant a memory
entry that says something about his health, money or family, run each path that
builds a model-facing prompt, and read the request body that actually left.

## What exists today

- `Fact` carries `text`, `source`, `created_at` and `trust`. **There is no
  privacy field.** `trust` is about prompt injection (`auto`, `trusted`,
  `untrusted`), not about how private a sentence is.
- `Fact.trusted_for_recall` withholds only `untrusted` entries.
- `ultron.memory.store.load_configured_facts()` returns
  `[fact for fact in store.list() if fact.trusted_for_recall]`.
- `ultron.tools.storage.context.inject_context()` filters again on the same
  property.

So a sentence like "he has been having chest pains" is stored with `trust=auto`,
counts as recallable, and is treated exactly like "he likes filter coffee".

## Paths that build a model-facing prompt (found so far)

| Path | Can it include a memory entry? | Excludes untrusted? | Excludes private? |
| --- | --- | --- | --- |
| `ultron/cli/ask.py` | yes, via `load_configured_facts` | yes | **no such rule** |
| `ultron/cli/chat_cmd.py` | yes, via `load_configured_facts` | yes | **no such rule** |
| `ultron/system/orchestrator.py` | yes, via `load_configured_facts` + `inject_context` | yes (twice) | **no such rule** |
| server brain (`ultron_brain.py`) | not yet established: it does not call `list_facts`; needs a check of its own prompt assembly | unknown | unknown |

## The finding to fix first

There is no notion of a private entry anywhere in the store or the filters. The
existing filter is an injection guard that happens to also catch a fact whose own
text tripped the scanner; it was never a privacy rule. So the answer to "are his
health, money and family entries kept local" is currently **no, unless they happen
to trip the injection scanner**, and that is not a property to rely on.

## What the proof has to look like (next run)

1. Add a privacy marker to `Fact` (for example `private: bool`, default set by the
   extractor for health/money/family, and settable from the memory screen).
2. Make every model-facing path drop private entries. The honest way is one
   function that every path already calls, not four separate filters:
   `load_configured_facts()` and `inject_context()` both route through
   `Fact.trusted_for_recall` today, so the exclusion belongs next to it.
3. For each path, plant a private entry and a normal one, run the path with the
   engine's HTTP call recorded, and paste the outgoing body into the evidence. A
   path that shows the normal entry and not the private one passes; anything else
   fails.
4. Check the server brain's own prompt assembly the same way before calling this
   done.

## The design, decided (so the next run does not re-litigate it)

Private means: **it never leaves the machine, and the local model can still use
it.** Both halves are the requirement. A rule that lives only inside
`trusted_for_recall` would hide a private fact from the local model too, which
makes the feature useless and teaches him not to record the things that matter.

So the exclusion belongs at the point where the provider is chosen: a prompt going
to a provider that is not local drops private entries; a prompt going to the local
model keeps them. `trusted_for_recall` stays what it is, an injection guard.

Pieces to build, in order:

1. A privacy marker on `Fact` (`private: bool`, default false), carried through the
   JSONL, the API and the memory screen.
2. The extractor sets it for health, money and family.
3. He can set and clear it himself from "What NOVA remembers".
4. One function, used by every prompt builder, that takes the provider and returns
   the facts that provider may see. Not four separate filters.
5. Proof, per path: CLI ask, CLI chat, orchestrator, server brain. For each, plant a
   private entry and a normal one, capture the outgoing request body, and paste it.
   Then the same for the local provider, showing the private entry kept. A path
   that shows the normal entry and not the private one to a cloud provider passes;
   anything else fails.
