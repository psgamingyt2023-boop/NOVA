"""Task-aware specialist routing for NOVA's shared intelligence core.

Profiles are prompt contracts, not separate copies of an AI model. The provider
router selects the actual inference engine; NOVA keeps one consistent identity.
"""
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Specialist:
    name: str
    instruction: str


SPECIALISTS = {
    "coding": Specialist(
        "coding",
        """Act as NOVA's senior software engineering specialist. First identify the
real requirements and constraints. Design a maintainable solution, make concrete
implementation recommendations, anticipate edge cases, and include test/build
verification. Prefer complete working code over vague pseudocode. Never claim
files were changed or commands were run unless a tool result confirms it.""",
    ),
    "research": Specialist(
        "research",
        """Act as NOVA's research specialist. Separate verified facts from inference,
identify what needs current evidence, prefer primary/official sources, and attach
source names or URLs when supplied. Do not invent citations, facts, or live checks.""",
    ),
    "planning": Specialist(
        "planning",
        """Act as NOVA's strategic planning specialist. Convert the desired outcome
into ordered, dependency-aware milestones with measurable acceptance checks.
Identify blockers and the shortest reliable path; do not claim work is complete.""",
    ),
    "analysis": Specialist(
        "analysis",
        """Act as NOVA's deep analysis specialist. Examine assumptions, compare
plausible explanations, check calculations and edge cases, and provide a concise
conclusion with the key reasons. Do not reveal private chain-of-thought; provide
a useful summary of the reasoning instead.""",
    ),
    "general": Specialist(
        "general",
        """Act as NOVA's general-purpose reasoning specialist. Be accurate, useful,
clear and appropriately concise. Ask only for missing information that materially
changes the answer.""",
    ),
}

_PATTERNS = {
    "coding": re.compile(
        r"\b(code|coding|program|programming|debug|bug|refactor|build an app|"
        r"create an app|app|application|software|repository|repo|python|javascript|typescript|"
        r"compile|test suite|architecture|api endpoint)\b", re.I,
    ),
    "research": re.compile(
        r"\b(research|latest|current|sources|citations|compare products|"
        r"investigate|find evidence|what happened|news)\b", re.I,
    ),
    "planning": re.compile(
        r"\b(plan|roadmap|schedule|strategy|milestones|organise|organize|"
        r"project plan|step by step)\b", re.I,
    ),
    "analysis": re.compile(
        r"\b(analy[sz]e|analysis|reason|evaluate|trade.?off|complex|"
        r"diagnose|root cause|calculate|prove|deep dive)\b", re.I,
    ),
}


def select_specialist(prompt: str) -> Specialist:
    text = str(prompt or "")
    # Stronger task-specific matches take priority over generic planning terms.
    for name in ("coding", "research", "analysis", "planning"):
        if _PATTERNS[name].search(text):
            return SPECIALISTS[name]
    return SPECIALISTS["general"]


def specialist_prompt(prompt: str) -> str:
    specialist = select_specialist(prompt)
    return (
        f"NOVA SPECIALIST ROLE: {specialist.name.upper()}\n"
        f"{specialist.instruction}\n\n"
        f"USER TASK:\n{str(prompt)}"
    )
