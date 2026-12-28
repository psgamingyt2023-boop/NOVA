# NOVA: written for this fork by Poorav Solanki, 28 December 2026.
"""The welcome back: what NOVA actually did while he was gone, in two sentences.

He comes back from school and the first thing NOVA says should sound like someone who
was paying attention, not a status list. So this reads only what really happened -
jobs it ran and how they ended, jobs still half done, actions it took, reminders it
fired - and says nothing at all when there is nothing to say. A greeting that invents
activity is worse than silence: it teaches him not to believe the next one.
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any

logger = logging.getLogger(__name__)

AWAY_SECONDS = 2 * 3600  # two hours: a break, not a glance away
_GREETING_SYSTEM = (
    "You are NOVA, his own assistant, greeting him after time away. Write two short "
    "sentences, first person, warm but not gushing, spoken aloud. Say only what the "
    "facts below say happened: what you did, what is still half finished, and the one "
    "thing worth his attention. Never invent work, never list every item, no bullet "
    "points, no headings, no emoji. If the facts are thin, say less, not more."
)


def _facts_since(when: float) -> dict[str, Any]:
    """What really happened while he was away, from the records that exist."""
    from ultron.server import jobs
    from ultron.server.ultron_safety import recent_actions

    finished = [j for j in jobs.finished_since(when)]
    unfinished = jobs.unfinished()
    actions: list[dict[str, Any]] = []
    try:
        actions = [a for a in recent_actions(60) if float(a.get("ts") or 0) >= when]
    except Exception:  # noqa: BLE001 - no action log is not a crash
        logger.debug("No action log to read", exc_info=True)
    interesting = [
        a
        for a in actions
        if a.get("tool")
        not in (
            "read_screen",
            "get_weather",
            "web_search",
            "desktop_keys",
            "ask_model",
        )
    ]
    reminders: list[str] = []
    try:
        from ultron.server.assistant_tools import db

        with db() as con:
            # A reminder that came due while he was out is something it handled for
            # him, and the fact he is most likely to want named out loud.
            rows = con.execute(
                "SELECT text FROM reminders WHERE done=1 AND due>=? ORDER BY due LIMIT 3",
                (int(when),),
            ).fetchall()
            reminders = [str(r[0]) for r in rows]
            # Things he told it to remember while away are worth one mention back.
            notes = [
                str(r[0])
                for r in con.execute(
                    "SELECT fact FROM memory WHERE ts>=? ORDER BY ts LIMIT 3",
                    (int(when),),
                ).fetchall()
            ]
    except Exception:  # noqa: BLE001 - no reminder store is not a crash
        logger.debug("No reminders to read", exc_info=True)
    return {
        "jobs_finished": [j.title for j in finished][:5],
        "reminders": reminders,
        "notes": notes,
        "jobs_unfinished": [j.line() for j in unfinished][:3],
        "actions": [f"{a['tool']}: {str(a.get('result') or '')[:80]}" for a in interesting][:6],
        "count": len(finished) + len(interesting) + len(reminders) + len(notes),
    }


def _template(facts: dict[str, Any]) -> str:
    """A plain fallback that is still true, when the brain cannot write the words."""
    parts: list[str] = []
    if facts["jobs_finished"]:
        parts.append(
            "While you were out I finished "
            + ", ".join(facts["jobs_finished"][:2])
            + "."
        )
    if facts.get("reminders"):
        parts.append("I reminded you: " + facts["reminders"][0] + ".")
    if facts.get("notes") and not facts.get("reminders"):
        parts.append("I kept this for you: " + facts["notes"][0] + ".")
    if facts["jobs_unfinished"]:
        parts.append("Still open: " + facts["jobs_unfinished"][0] + ".")
    elif facts["actions"]:
        parts.append(f"I also handled {len(facts['actions'])} thing(s) on this PC.")
    return " ".join(parts[:2])


def compose(since: float) -> str:
    """The greeting, or "" when nothing happened worth saying."""
    facts = _facts_since(since)
    if not facts["count"] and not facts["jobs_unfinished"] and not facts.get("reminders"):
        return ""  # silence beats filler
    try:
        from ultron.server import ultron_brain

        reply = ultron_brain._chat(  # noqa: SLF001 - the same brain the chat uses
            [
                {"role": "system", "content": _GREETING_SYSTEM},
                {
                    "role": "user",
                    "content": (
                        "Facts from my records while he was away "
                        f"(he was gone {round((time.time() - since) / 60)} minutes):\n"
                        f"- jobs finished: {facts['jobs_finished']}\n"
                        f"- jobs unfinished: {facts['jobs_unfinished']}\n"
                        f"- actions taken: {facts['actions']}\n"
                f"- reminders I fired for him: {facts.get('reminders', [])}\n"
                f"- things he told me to remember: {facts.get('notes', [])}\n"
                        "Write the two sentences."
                    ),
                },
            ],
            tools=False,
        )
        text = (reply.get("content") or "").strip()
    except Exception:  # noqa: BLE001 - no brain, no poetry: the plain version is fine
        logger.debug("Greeting fell back to the template", exc_info=True)
        text = ""
    text = re.sub(r"[\r\n]+", " ", text).strip()
    if not text or len(text) > 400:
        return _template(facts)
    return text
