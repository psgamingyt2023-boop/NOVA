"""Typed contracts shared by NOVA's reasoning, tools and user interface."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Mapping


class ModelRole(str, Enum):
    FAST = "fast"
    PRIMARY = "primary"
    PLANNER = "planner"
    CODER = "coder"
    REVIEWER = "reviewer"
    VISION = "vision"
    VOICE = "voice"


class Risk(str, Enum):
    READ_ONLY = "read_only"
    REVERSIBLE = "reversible"
    SENSITIVE = "sensitive"
    DESTRUCTIVE = "destructive"


@dataclass(frozen=True)
class BrainRequest:
    text: str
    conversation_id: str = "default"
    channel: str = "desktop"
    context: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if not isinstance(self.text, str) or not self.text.strip():
            raise ValueError("A NOVA request needs non-empty text.")
        if len(self.text) > 20_000:
            raise ValueError("The request is too long.")
        if not self.conversation_id or len(self.conversation_id) > 160:
            raise ValueError("Invalid conversation identifier.")


@dataclass(frozen=True)
class ToolCall:
    call_id: str
    name: str
    arguments: Mapping[str, Any]


@dataclass(frozen=True)
class ModelResponse:
    text: str = ""
    tool_calls: tuple[ToolCall, ...] = ()


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    risk: Risk
    validate: Callable[[Mapping[str, Any]], Mapping[str, Any]]
    handler: Callable[..., Any]
    # Optional JSON schema for the tool's arguments. A provider that supports
    # native tool calling needs it; the orchestrator itself never reads it.
    parameters: Mapping[str, Any] | None = None


@dataclass(frozen=True)
class BrainResult:
    status: str
    text: str
    conversation_id: str
    pending_approvals: tuple[ToolCall, ...] = ()
    events: tuple[Mapping[str, Any], ...] = ()
    error: str = ""
