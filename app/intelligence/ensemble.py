"""Ask more than one free model on the turns that deserve it, then pick, then verify.

Three things make this an ensemble rather than three calls stapled together:

  * a difficulty gate, so ordinary chat still costs one call. Fanning out on
    "what time is it" would burn a free tier's per-minute budget for nothing.
  * a reviewer pass with a job: compare the candidates against the requirement,
    pick one, and say why in one line that goes to the audit log.
  * the verifier still decides. This module can propose, and that is all it can
    do: `EnsembleResult.verified` is False and there is no field a model could
    fill in to claim the work is done. Tests, not votes, end a task.

Budgets are real, because free tiers are real: a hard turn costs at most
`max_calls` calls (default 4: three candidates plus the reviewer), a sliding
minute window caps bursts, and a provider that caps out is dropped with a note
instead of retried into the ground. With one key configured the whole thing
degrades to a single call.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from typing import Callable, Optional, Sequence

MODES = ("off", "hard", "always")
DEFAULT_MODE = "hard"
SETTING_KEY = "intelligence/ensemble"
ENV_KEY = "NOVA_ENSEMBLE_MODE"

# A hard turn is worth a fan-out at this score or above. One hard signal plus a
# concrete target ("refactor the module", "debug the failing test") clears it; a
# greeting scores zero, and small talk never reaches a second model.
DEFAULT_THRESHOLD = 0.38
MAX_CANDIDATES = 3

_HARD_SIGNALS = (
    (r"\b(refactor|architecture|design|redesign|migrat\w*|optimi[sz]\w*)\b", 0.18),
    (r"\b(debug|diagnose|why does|why is|root cause|trace)\b", 0.16),
    (r"\b(prove|derive|algorithm|complexity|trade-?off|compare)\b", 0.16),
    (r"\b(test|tests failing|failing test|regression|coverage)\b", 0.12),
    (r"\b(file|repo|repository|module|function|class|api|schema|database)\b", 0.10),
    (r"\b(multiple|several|both|across|entire|whole|every)\b", 0.08),
    (r"\b(step by step|careful|thorough|in depth|double-check)\b", 0.10),
    (r"```", 0.12),
)
_TRIVIAL_SIGNALS = (
    (r"^\s*(hi|hello|hey|thanks|thank you|ok|okay|yes|no|hmm)\b", 0.30),
    (r"\b(what time|what day|who are you|good morning|good night)\b", 0.25),
)


def difficulty(prompt: str) -> float:
    """A deterministic 0..1 read of how much thinking a request asks for."""
    text = " ".join(str(prompt or "").split())
    if not text:
        return 0.0
    low = text.casefold()
    score = 0.0
    for pattern, weight in _HARD_SIGNALS:
        if re.search(pattern, low):
            score += weight
    for pattern, weight in _TRIVIAL_SIGNALS:
        if re.search(pattern, low):
            score -= weight
    # Length is a weak signal: long requests usually carry more constraints.
    score += min(0.20, len(text) / 3000.0)
    if text.count("\n") > 6:
        score += 0.05
    return max(0.0, min(1.0, round(score, 3)))


def is_hard(prompt: str, threshold: float = DEFAULT_THRESHOLD) -> bool:
    return difficulty(prompt) >= threshold


def mode() -> str:
    """The setting, from the environment, defaulting to hard turns only."""
    value = str(os.getenv(ENV_KEY, DEFAULT_MODE) or DEFAULT_MODE).strip().casefold()
    return value if value in MODES else DEFAULT_MODE


@dataclass
class Candidate:
    provider: str
    model: str
    text: str = ""
    error: str = ""
    ok: bool = True
    calls: int = 1
    seconds: float = 0.0


@dataclass
class EnsembleResult:
    answer: str = ""
    provider: str = ""
    chosen: str = ""
    reason: str = ""
    candidates: list[Candidate] = field(default_factory=list)
    calls: int = 0
    note: str = ""
    degraded: str = ""
    # Not a knob: only a test run can verify work. Nothing here sets this True.
    verified: bool = False

    @property
    def status(self) -> str:
        return "proposed"


class CallBudget:
    """A per-turn ceiling plus a sliding minute window. Thread-safe."""

    def __init__(self, max_calls: int = 4, max_per_minute: int = 6,
                 window_seconds: float = 60.0, clock: Callable[[], float] = time.monotonic):
        self.max_calls = max(1, int(max_calls))
        self.max_per_minute = max(1, int(max_per_minute))
        self.window = float(window_seconds)
        self._clock = clock
        self._times: list[float] = []
        self._lock = threading.Lock()
        self.used = 0

    def _trim(self, now: float) -> None:
        self._times = [stamp for stamp in self._times if now - stamp < self.window]

    def take(self) -> bool:
        with self._lock:
            now = self._clock()
            self._trim(now)
            if self.used >= self.max_calls:
                return False
            if len(self._times) >= self.max_per_minute:
                return False
            self.used += 1
            self._times.append(now)
            return True

    def remaining(self) -> int:
        with self._lock:
            self._trim(self._clock())
            return max(0, min(self.max_calls - self.used,
                              self.max_per_minute - len(self._times)))


def available_candidates() -> list[tuple[str, str]]:
    """Different models, best first, from the role table.

    Not one model per provider: with a single Groq key this still gives two
    genuinely different models (gpt-oss-120b and qwen3.8-27b), and a second
    provider adds a third. Three copies of the same model would be a waste of a
    turn, so the role table never repeats a model id.
    """
    from app.intelligence import model_roles
    from app.intelligence import providers

    found = list(model_roles.ensemble_candidates(MAX_CANDIDATES))
    status = providers.provider_status()
    if status.get("openrouter_configured"):
        models = providers.openrouter_model_candidates()
        if models and all(models[0] != model for _, model in found):
            found = (found + [("openrouter", models[0])])[:MAX_CANDIDATES]
    return found[:MAX_CANDIDATES]


def _ask(provider: str, model: str, prompt: str, history) -> str:
    from app.intelligence import providers
    asker = {
        "groq": providers.ask_groq,
        "gemini": providers.ask_gemini,
        "openrouter": providers.ask_openrouter,
    }[provider]
    return str(asker(prompt, history=history, model=model) or "")


class Ensemble:
    """Fan out on hard turns, review, and hand back a proposal."""

    def __init__(self, ask: Optional[Callable] = None,
                 budget: Optional[CallBudget] = None,
                 candidates: Optional[Callable[[], list[tuple[str, str]]]] = None,
                 reviewer: Optional[Callable] = None,
                 threshold: float = DEFAULT_THRESHOLD,
                 max_workers: int = MAX_CANDIDATES) -> None:
        self._ask = ask or _ask
        self.budget = budget or CallBudget()
        self._candidates = candidates or available_candidates
        self._reviewer = reviewer
        self.threshold = threshold
        self.max_workers = max(1, int(max_workers))
        self.last: Optional[EnsembleResult] = None

    # -- the gate ----------------------------------------------------------
    def should_fan_out(self, prompt: str, configured: int) -> bool:
        choice = mode()
        if choice == "off" or configured < 2:
            return False
        if choice == "always":
            return True
        return is_hard(prompt, self.threshold)

    # -- the answer --------------------------------------------------------
    def answer(self, prompt: str, history=None) -> EnsembleResult:
        text = str(prompt or "").strip()
        candidates = list(self._candidates())
        if not text:
            return EnsembleResult(answer="", note="Nothing to ask.", degraded="empty prompt")

        if not self.should_fan_out(text, len(candidates)):
            return self._single(text, history, candidates)

        budget = self.budget
        asked = [item for item in candidates if budget.take()][:self.max_workers]
        skipped = [f"{name} (no budget)" for name, _ in candidates if item_not_in(asked, name)]
        results = self._fan_out(asked, text, history)

        usable = [item for item in results if item.ok and item.text.strip()]
        failed = [item for item in results if not item.ok]
        if not usable:
            return EnsembleResult(
                answer="", provider="", calls=sum(item.calls for item in results),
                candidates=results,
                note="Every model failed: " + "; ".join(
                    f"{item.provider}: {item.error[:60]}" for item in failed),
                degraded="all candidates failed",
            )
        if len(usable) == 1:
            only = usable[0]
            result = EnsembleResult(
                answer=only.text, provider=only.provider, chosen=only.provider,
                reason="the only model that answered", candidates=results,
                calls=sum(item.calls for item in results) + (1 if self._reviewer else 0),
            )
            result.note = self._note(result, skipped)
            self.last = result
            return _remember(result)

        chosen, reason, review_calls = self._review(usable, text, budget)
        result = EnsembleResult(
            answer=chosen.text, provider=chosen.provider, chosen=chosen.provider,
            reason=reason, candidates=results,
            calls=sum(item.calls for item in results) + review_calls,
        )
        result.note = self._note(result, skipped)
        self.last = result
        return _remember(result)

    # -- pieces ------------------------------------------------------------
    def _single(self, text: str, history, candidates) -> EnsembleResult:
        if not candidates:
            from app.intelligence import providers
            provider, answer = providers.ask_ai(text, history=history)
            result = EnsembleResult(answer=str(answer), provider=str(provider),
                                    chosen=str(provider), reason="single model",
                                    calls=1,
                                    note=f"One model: {provider}.")
            self.last = result
            return _remember(result)
        name, model = candidates[0]
        started = time.monotonic()
        try:
            answer = self._ask(name, model, text, history)
            candidate = Candidate(provider=name, model=model, text=answer,
                                  seconds=time.monotonic() - started)
        except Exception as error:                              # noqa: BLE001
            candidate = Candidate(provider=name, model=model, ok=False,
                                  error=str(error)[:200],
                                  seconds=time.monotonic() - started)
            result = EnsembleResult(answer="", provider=name, chosen=name,
                                    reason="single model failed", candidates=[candidate],
                                    calls=1, note=f"One model: {name} failed: {error}")
            result.degraded = "single model failed"
            self.last = result
            return _remember(result)
        result = EnsembleResult(answer=candidate.text, provider=name, chosen=name,
                                reason="not hard enough to fan out", candidates=[candidate],
                                calls=1, note=f"One model: {name}.")
        self.last = result
        return _remember(result)

    def _fan_out(self, asked, text, history) -> list[Candidate]:
        def run(item):
            name, model = item
            started = time.monotonic()
            try:
                answer = self._ask(name, model, text, history)
                return Candidate(provider=name, model=model, text=answer,
                                 seconds=time.monotonic() - started)
            except Exception as error:                          # noqa: BLE001
                return Candidate(provider=name, model=model, ok=False,
                                 error=str(error)[:200],
                                 seconds=time.monotonic() - started)

        if len(asked) == 1:
            return [run(asked[0])]
        with ThreadPoolExecutor(max_workers=min(self.max_workers, len(asked))) as pool:
            futures = [pool.submit(run, item) for item in asked]
            wait(futures)
            return [future.result() for future in futures]

    def _review(self, usable: Sequence[Candidate], text: str,
                budget: CallBudget) -> tuple[Candidate, str, int]:
        """One extra call that picks, and says why in a single line."""
        if not budget.take():
            best = max(usable, key=lambda item: len(item.text))
            return best, "no budget left for a review, so the fullest answer was kept", 0

        reviewer = self._reviewer
        if reviewer is None:
            name, model = usable[0].provider, usable[0].model
            reviewer = lambda prompt: self._ask(name, model, prompt, None)   # noqa: E731

        listing = "\n\n".join(
            f"--- CANDIDATE {index} ({item.provider}) ---\n{item.text[:6000]}"
            for index, item in enumerate(usable, start=1))
        instruction = (
            "You are choosing between candidate answers to one request.\n\n"
            f"REQUEST\n{text[:4000]}\n\n{listing}\n\n"
            "Pick the single candidate that best answers the request. Judge only "
            "against the request. Reply with JSON only, no prose: "
            '{"choice": <candidate number>, "reason": "<one short sentence>"}'
        )
        try:
            raw = str(reviewer(instruction) or "")
            data = json.loads(_first_json(raw))
            index = int(data.get("choice"))
            reason = " ".join(str(data.get("reason") or "").split())[:240]
            if not 1 <= index <= len(usable):
                raise ValueError("choice out of range")
            chosen = usable[index - 1]
            return chosen, reason or "the reviewer preferred it", 1
        except Exception as error:                              # noqa: BLE001
            best = max(usable, key=lambda item: len(item.text))
            return (best, f"the review could not be read ({str(error)[:60]}), "
                          f"so the fullest answer was kept", 1)

    @staticmethod
    def _note(result: EnsembleResult, skipped: Sequence[str]) -> str:
        answered = ", ".join(
            f"{item.provider}{'' if item.ok else ' (failed)'}" for item in result.candidates)
        parts = [f"Models asked: {answered}." if answered else "No model answered."]
        if skipped:
            parts.append("Skipped: " + ", ".join(skipped) + ".")
        if result.chosen:
            parts.append(f"Chosen {result.chosen}: {result.reason}.")
        parts.append(f"{result.calls} calls this turn. Not verified here: only the "
                     f"tests can say it works.")
        return " ".join(parts)


_LAST: dict = {}


def last_note() -> str:
    """The one-line note from the most recent turn, for the UI and the audit log."""
    return str(_LAST.get("note") or "")


def last_result() -> Optional[EnsembleResult]:
    return _LAST.get("result")


def _remember(result: EnsembleResult) -> EnsembleResult:
    _LAST["note"] = result.note
    _LAST["result"] = result
    return result


def item_not_in(asked: Sequence[tuple[str, str]], name: str) -> bool:
    return all(item[0] != name for item in asked)


def _first_json(text: str) -> str:
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not match:
        raise ValueError("no JSON object in the review")
    return match.group(0)


def answer_if_enabled(prompt: str, history=None) -> Optional[EnsembleResult]:
    """The hook the brain calls. None means: use the ordinary single-model path."""
    if mode() == "off":
        return None
    ensemble = Ensemble()
    candidates = list(ensemble._candidates())
    if not ensemble.should_fan_out(prompt, len(candidates)):
        return None
    return ensemble.answer(prompt, history=history)
