"""Bridge NOVA's provider-neutral brain to the existing authorised model router.

The adapter deliberately exposes no tools yet: the desktop's established,
reviewed task planner remains the only path for PC actions until native
provider tool-call parsing and approval UI are fully integrated.
"""
import json

from app.brain.contracts import ModelResponse, ModelRole


class NOVAEngineRouter:
    """Use the existing NOVAEngine as the inference backend for NOVABrain."""

    def __init__(self, history=None, engine_factory=None):
        if engine_factory is None:
            from app.intelligence.core import NOVAEngine
            engine_factory = NOVAEngine
        self.engine = engine_factory()
        self.history = list(history or [])
        self.last_provider = "nova"

    def complete(self, role: ModelRole, messages, tools) -> ModelResponse:
        # NOVABrain owns the request lifecycle. The established engine owns
        # specialist selection, provider fallback, local replies and language.
        prompt = next(
            (str(item.get("content", "")) for item in reversed(messages)
             if item.get("role") == "user"),
            "",
        )
        if not prompt.strip():
            return ModelResponse(text="I couldn't find the latest user request.")
        provider, answer = self.engine.respond(prompt, history=self.history)
        self.last_provider = str(provider or "nova")
        return ModelResponse(text=str(answer or ""))



class StructuredCodingRouter:
    """Route a bounded Code Studio generation request through NOVABrain."""

    def __init__(self, generator=None):
        self._generator = generator
        self.last_provider = "coding"

    def complete(self, role: ModelRole, messages, tools) -> ModelResponse:
        prompt = next(
            (str(item.get("content", "")) for item in reversed(messages)
             if item.get("role") == "user"),
            "",
        )
        if not prompt.strip():
            return ModelResponse(text="The coding request was empty.")
        generator = self._generator
        if generator is None:
            from app.intelligence.providers import ask_structured_code_ensemble
            generator = ask_structured_code_ensemble
        provider, answer = generator(prompt)
        self.last_provider = str(provider or "coding")
        return ModelResponse(text=str(answer or ""))



class TaskPlanningRouter:
    """Expose NOVA's validated desktop planner through the unified brain."""

    def __init__(self, engine_factory=None):
        if engine_factory is None:
            from app.intelligence.core import NOVAEngine
            engine_factory = NOVAEngine
        self.engine = engine_factory()
        self.last_provider = "planner"

    def complete(self, role: ModelRole, messages, tools) -> ModelResponse:
        task = next(
            (str(item.get("content", "")) for item in reversed(messages)
             if item.get("role") == "user"),
            "",
        )
        if not task.strip():
            return ModelResponse(text="The desktop task description was empty.")
        provider, plan = self.engine.plan_task(task)
        self.last_provider = str(provider or "planner")
        payload = {
            "summary": plan.summary,
            "steps": [
                {
                    "action": step.action,
                    "arguments": dict(step.arguments),
                    "description": step.description,
                }
                for step in plan.steps
            ],
        }
        return ModelResponse(text=json.dumps(payload, ensure_ascii=False))
