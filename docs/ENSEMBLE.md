# The multi-model ensemble

Hard turns are answered by more than one free model. This is what it does, what
it costs, and what it deliberately cannot do.

## How a turn flows

```
prompt
  |
  +-- difficulty gate ------------------------------------------------+
  |     trivial: one model, one call, exactly as before               |
  |     hard:    fan out                                              |
  |
  +-- candidates, in parallel, same context, same tools
  |     groq / openai/gpt-oss-120b
  |     gemini / gemini-3.8-flash
  |     openrouter / whatever free model is configured
  |
  +-- reviewer: compares against the request, picks one, one line why
  |
  +-- proposal  (verified = False, always)
        |
        +-- the tests still decide whether the work is done
```

## The gate

`difficulty()` is a pure function, no model call. It scores hard signals
(refactor, debug, root cause, prove, compare, failing test, code fences, named
files) and subtracts for small talk. One hard signal plus a concrete target
clears the threshold; "hello" scores zero.

| Turn | Example | Models asked | Calls |
| --- | --- | --- | --- |
| Trivial | "thanks", "what time is it" | 1 | 1 |
| Ordinary | "what does this error mean" | 1 | 1 |
| Hard | "refactor the checkout module so the failing test passes, and prove it" | 2-3 | 3-4 |

Setting: **Off / Hard turns only (default) / Always**, in the provider row of the
main window, stored as `intelligence/ensemble` and read from
`NOVA_ENSEMBLE_MODE`. With one key configured the whole thing degrades to a
single call, whatever the setting says.

## The reviewer

One extra call, given the request and every candidate, asked to reply with JSON
only: `{"choice": n, "reason": "one short sentence"}`. The reason goes to the
audit log (`ensemble:choice`) and to the status line, so the choice is visible
rather than silent. If the review comes back unreadable, the fullest answer is
kept and the reason says the review could not be read, rather than pretending a
judgement happened.

Candidates are **not** merged. Merging text is easy to do badly and merging tool
calls would be dangerous: two models each proposing a different edit is not a
better edit, it is an ambiguous one. The reviewer picks one whole answer.

## The verifier still wins

`EnsembleResult.verified` is `False` and there is no field a model could fill in
to claim success. The ensemble returns `status == "proposed"`. In the coding flow
the harness's test run decides, exactly as before. An ensemble cannot vote itself
into claiming a task is done, and there is a test that says so.

## The honest cost

Numbers below come from the providers' published free-tier tables, not from a
measured run with a live key. They are the arithmetic, not a promise.

**Calls per turn.** A hard turn is at most 4 calls: 3 candidates in parallel plus
1 review. A trivial turn is still 1.

**Per-minute caps.** Groq's published free table is 30 requests/minute and 8,000
tokens/minute per model. Four calls inside a minute is 13% of the request cap,
which is fine. The binding constraint is tokens: every candidate receives the
same context, so a 6,000-token prompt sent to three candidates is 18,000 tokens
in a minute, which is over one provider's 8K TPM on its own. That is the reason
the three candidates come from **three different providers**: each one sees about
a third of the load. With only Groq and Gemini configured, a hard turn with a big
context will hit Gemini's per-minute tokens too, and the answer will come back
with a failure note rather than a silent retry loop.

**Per-day caps.** Groq's free plan is 1,000 requests/day. If Groq carried every
hard turn alone that is about 250 hard turns a day. Spread across three
providers it is roughly three times that, and the 20-request/minute OpenRouter
free limit is the next thing to bite on a busy day.

**Latency.** The fan-out is genuinely parallel, so the candidates cost about as
long as the slowest one, not the sum. The reviewer is one more sequential call.
So a hard turn is roughly **two model latencies instead of one** — noticeably
slower, not three times slower. On a free tier that is typically 2-6 seconds per
call, so a hard turn lands around 4-12 seconds. A trivial turn is unchanged.

**What it buys.** Two or three independent attempts at the same request, and a
review pass that has to justify its pick in a sentence. On genuinely hard work
that is worth the extra call. On ordinary chat it is not, which is why the gate
is there and the default is hard-turns-only.

## Where the note appears

- The status line in the main window, e.g. *Models asked: groq, gemini. Chosen
  gemini: it names the failing test. 4 calls this turn. Not verified here: only
  the tests can say it works.*
- The Code Studio activity feed.
- The audit log as `ensemble:choice`, with the reason as the detail.

## What is not wired

The coding loop itself stays single-model per step. A tool call has to come from
one model; fanning out mid-loop would produce competing edits to the same file.
The ensemble applies to the answer, not to the edits. That is a design choice, not
an omission, and it is the reason a coding run's cost is unchanged.
