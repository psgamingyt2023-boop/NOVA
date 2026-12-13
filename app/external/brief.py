"""A brief in the user's own words, turned into a prompt for a named target.

Four targets, four genuinely different documents:

  chat_model    a working prompt for a chat model: role, task, context,
                constraints, the output shape, and what not to do
  coding_tool   a task spec for an agentic coding tool: files, behaviour,
                acceptance tests, how to verify
  freelancer    a brief a person can quote: scope, deliverables, what is out of
                scope, questions to answer before quoting
  repo_issue    a GitHub issue: title, context, reproduction, expected versus
                actual, acceptance criteria, notes

The point is not a template with blanks. It is the structure a good prompt needs
and a brief usually leaves out: the audience, the constraints, how the result
will be judged, and what must not change.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional, Sequence

TARGETS = ("chat_model", "coding_tool", "freelancer", "repo_issue")

TARGET_LABELS = {
    "chat_model": "A chat model (ChatGPT, Claude, Gemini)",
    "coding_tool": "A coding tool (agent, CLI, IDE assistant)",
    "freelancer": "A freelancer or agency",
    "repo_issue": "A GitHub issue",
}

_SENTENCE = re.compile(r"(?<=[.!?])\s+")


@dataclass
class Brief:
    """What the user said, kept as said, plus the parts worth separating out."""
    text: str
    project: str = ""
    goal: str = ""
    stack: str = ""
    constraints: Sequence[str] = field(default_factory=tuple)
    acceptance: Sequence[str] = field(default_factory=tuple)
    out_of_scope: Sequence[str] = field(default_factory=tuple)

    def summary(self) -> str:
        return (self.goal or self.text or "").strip()


def _sentences(text: str) -> list[str]:
    return [part.strip() for part in _SENTENCE.split(str(text or "").strip()) if part.strip()]


def parse_brief(text: str, project: str = "", stack: str = "") -> Brief:
    """Read a plain-English brief. Nothing is invented; empty stays empty."""
    body = str(text or "").strip()
    sentences = _sentences(body)
    constraints: list[str] = []
    acceptance: list[str] = []
    out_of_scope: list[str] = []
    keep: list[str] = []
    for sentence in sentences:
        low = sentence.casefold()
        if any(marker in low for marker in ("must not", "don't", "do not", "without",
                                            "no ", "only ", "keep ")):
            constraints.append(sentence)
        elif any(marker in low for marker in ("should pass", "works when", "test",
                                              "verify", "check that", "so that")):
            acceptance.append(sentence)
        elif any(marker in low for marker in ("not needed", "out of scope", "later",
                                              "skip ")):
            out_of_scope.append(sentence)
        else:
            keep.append(sentence)
    goal = keep[0] if keep else body
    return Brief(
        text=body, project=str(project or "").strip(), goal=goal,
        stack=str(stack or "").strip(),
        constraints=tuple(constraints), acceptance=tuple(acceptance),
        out_of_scope=tuple(out_of_scope),
    )


def _bullets(items: Sequence[str], fallback: str) -> str:
    values = [str(item).strip() for item in items if str(item).strip()]
    if not values:
        return fallback
    return "\n".join(f"- {value}" for value in values)


def build_prompt(brief: Brief, target: str) -> str:
    """The prompt for that target. Raises on a target nobody supports."""
    name = str(target or "").strip().casefold()
    if name not in TARGETS:
        raise ValueError(f"{target!r} is not a target. Known: " + ", ".join(TARGETS))

    goal = brief.summary() or "(no goal was given)"
    project = brief.project or "(not named)"
    stack = brief.stack or "(not specified)"
    opening = (f"You are helping me build: {project}." if brief.project
               else "You are helping me build something. The project name is below.")

    if name == "chat_model":
        return f"""{opening}

TASK
{goal}

CONTEXT
- Stack: {stack}
- Constraints I already know:
{_bullets(brief.constraints, "- (none stated; ask before assuming)")}

WHAT I WANT BACK
1. The approach in plain language, before any code.
2. The smallest working version that satisfies the constraints above.
3. The exact commands to run it, and how I check it works.
4. The failure modes you expect, and what you would do about each.

RULES
- Do not add libraries, services or paid APIs I did not name. If you think one is
  necessary, say why in one sentence and wait for my answer.
- If something in this brief is ambiguous, ask before writing code.
- Do not write files you were not asked for, and do not invent requirements."""

    if name == "coding_tool":
        return f"""# Task

{goal}

## Project

- Root: {project}
- Stack: {stack}

## Constraints

{_bullets(brief.constraints, "- Stay inside the project root. Do not touch anything outside it.")}

## Acceptance

{_bullets(brief.acceptance, "- The project's existing test command passes after the change.")}

## Out of scope

{_bullets(brief.out_of_scope, "- Nothing beyond the task above. No refactors nobody asked for.")}

## How to work

- Read the files you intend to change before changing them.
- Make the smallest edit that satisfies the acceptance criteria.
- Run the project's own test command after each change and paste the real output.
- If a test was already failing before your change, say so and do not claim it is fixed.
- If you cannot finish, say exactly what is blocking you. Do not claim success."""

    if name == "freelancer":
        return f"""Project brief: {project}

WHAT I NEED
{goal}

TECHNICAL CONTEXT
- Stack: {stack}

CONSTRAINTS
{_bullets(brief.constraints, "- (none stated)")}

DELIVERABLES I EXPECT
- Working code in a repository I own, with a README that explains how to run it.
- A short handover note: what you built, what you did not build, and what I need
  to do to run it.
- Source files, not screenshots or a hosted preview only.

HOW I WILL JUDGE IT
{_bullets(brief.acceptance, "- It does what this brief says, and I can run it myself.")}

NOT INCLUDED
{_bullets(brief.out_of_scope, "- Anything not named above.")}

BEFORE YOU QUOTE
Please answer these in your reply:
1. Which parts of this are you doing yourself, and which are subcontracted?
2. What is your estimate in hours and in price, and what would change it?
3. What do you need from me to start, and by when?
4. What happens if the work is late or does not work?"""

    return f"""# {brief.project or 'Task'}: {goal[:70]}

## What is wrong, or what is wanted

{goal}

## Context

- Project area: {brief.project or '(not named)'}
- Stack: {stack}

## Steps to reproduce / how to see it

1. (add the exact steps here)
2. (what you clicked, typed or ran)

## Expected

- (what should happen)

## Actual

- (what happens instead)

## Constraints

{_bullets(brief.constraints, "- No behaviour change outside the issue above.")}

## Acceptance criteria

{_bullets(brief.acceptance, "- A test covers the expected behaviour above, and the suite passes.")}

## Out of scope

{_bullets(brief.out_of_scope, "- Unrelated refactors.")}

## Notes

Filed from a brief. The reproduction steps and the expected/actual pair are the
parts a maintainer needs most; fill them in before opening this."""


def handoff_options() -> list[str]:
    return ["clipboard", "file", "chrome"]


def handoff(prompt: str, mode: str = "clipboard", driver=None,
            target_url: str = "", path: str = "") -> str:
    """Put the prompt where the user asked for it. Nothing is sent for him."""
    choice = str(mode or "clipboard").strip().casefold()
    text = str(prompt or "")
    if not text.strip():
        raise ValueError("There is no prompt to hand over.")
    if choice == "clipboard":
        if driver is None:
            raise ValueError("Copying needs a clipboard.")
        driver.clipboard_write(text)
        return ("Copied to your clipboard. Paste it wherever you like; NOVA has "
                "not sent it anywhere.")
    if choice == "file":
        if not str(path or "").strip():
            raise ValueError("Saving needs a path.")
        from pathlib import Path
        Path(path).write_text(text, encoding="utf-8")
        return f"Saved to {path}."
    if choice == "chrome":
        from app.external import apps
        apps.launch(apps.PROFILES["chrome"], [target_url or "https://chatgpt.com/"])
        return ("Opened Chrome. The prompt is not pasted yet: NOVA types it only "
                "if you approve, and it never presses send for you.")
    raise ValueError(f"{mode!r} is not a handoff. Known: " + ", ".join(handoff_options()))
