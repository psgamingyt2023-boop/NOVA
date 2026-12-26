"""Which model does which job, from the list his key actually has.

Everything here comes from a live query of `GET https://api.groq.com/openai/v1/models`
on his key on 12 December 2026, plus one real call per model. The table is a
config table, not a hard-coded opinion: override any role with JSON in
`NOVA_MODEL_ROLES`, e.g.

    NOVA_MODEL_ROLES='{"coding": [["groq", "qwen/qwen3.8-27b"]]}'

and the rest keep their defaults. A role is an ordered list of (provider, model),
so when the first is unavailable or capped the next suitable one is used.

What the live list showed (11 models, all active on his key):

  openai/gpt-oss-120b          131k ctx  reasoning, tools, ~500 tok/s   the strongest here
  openai/gpt-oss-20b           131k ctx  reasoning, tools, ~1000 tok/s  fastest, good enough for small work
  openai/gpt-oss-safeguard-20b 131k ctx  a safety classifier, 2k TPM     not a general assistant
  qwen/qwen3.8-27b             131k ctx  tools, preview, ~450 tok/s     a genuine second opinion
  allam-2-7b                   4k ctx    Arabic-focused small model      too small for real work
  canopylabs/orpheus-*         4k ctx    text to speech                  not a chat model
  meta-llama/llama-prompt-guard-2-*  512 ctx  classifiers                not chat models
  whisper-large-v3[-turbo]     448 ctx   speech to text                  not a chat model

There is **no vision model on Groq's list for his key**, so the vision role points
at Google's Gemini, which takes images. If only a Groq key exists, the vision role
is honestly unavailable rather than quietly served by a text model.
"""
from __future__ import annotations

import json
import os
from typing import Optional

ENV_KEY = "NOVA_MODEL_ROLES"

ROLES = ("trivial", "fast", "reasoning", "coding", "vision", "general")

# Role -> ordered (provider, model) candidates. First available wins.
# NVIDIA is the brain he chose, so it answers first wherever it is the right tool.
# It is not the fastest thing on this key - a measured 1.2 to 1.6 s against Groq's
# 0.54 s - so a one-word turn and a quick command still go to Groq, and a provider
# that is not configured is skipped rather than attempted.
DEFAULT_ROLES: dict[str, list[tuple[str, str]]] = {
    # One word, a greeting, a yes/no: the fastest thing that can answer.
    "trivial": [("groq", "openai/gpt-oss-20b"),
                ("nvidia", "qwen/qwen4-35b-a3b"),
                ("gemini", "gemini-3.8-flash")],
    # First token / low-latency work where quality matters less than speed.
    "fast": [("groq", "openai/gpt-oss-20b"),
             ("nvidia", "qwen/qwen4-35b-a3b"),
             ("groq", "qwen/qwen3.8-27b")],
    # Hard planning and reasoning: the brain he chose answers this.
    "reasoning": [("nvidia", "nvidia/nemotron-3.5-super-vl-120b-a12b"),
                  ("nvidia", "qwen/qwen4-35b-a3b"),
                  ("groq", "openai/gpt-oss-120b"),
                  ("gemini", "gemini-3.8-flash")],
    # Code edits and review. The harness defaults to the same model.
    "coding": [("nvidia", "nvidia/nemotron-3.5-super-vl-120b-a12b"),
               ("nvidia", "qwen/qwen4-35b-a3b"),
               ("groq", "openai/gpt-oss-120b"),
               ("gemini", "gemini-3.8-flash")],
    # Looking at the screen or a screenshot. Groq has no vision model on his key.
    "vision": [("gemini", "gemini-3.8-flash")],
    # Hard general answers.
    "general": [("nvidia", "nvidia/nemotron-3.5-super-vl-120b-a12b"),
                ("nvidia", "qwen/qwen4-35b-a3b"),
                ("groq", "openai/gpt-oss-120b"),
                ("gemini", "gemini-3.8-flash")],
}

# What each model on the live list actually is, so a user reading the table knows.
MODEL_NOTES: dict[str, str] = {
    "openai/gpt-oss-120b": "131k context, reasoning, tool calling, ~500 tok/s",
    "openai/gpt-oss-20b": "131k context, reasoning, tool calling, ~1000 tok/s",
    "qwen/qwen3.8-27b": "131k context, tool calling, preview status, ~450 tok/s",
    "openai/gpt-oss-safeguard-20b": "safety classifier, 2k TPM, not a general assistant",
    "allam-2-7b": "4k context, Arabic-focused small model",
    "canopylabs/orpheus-v1-english": "text to speech, not a chat model",
    "canopylabs/orpheus-arabic-saudi": "text to speech, not a chat model",
    "meta-llama/llama-prompt-guard-2-22m": "prompt classifier, not a chat model",
    "meta-llama/llama-prompt-guard-2-86m": "prompt classifier, not a chat model",
    "whisper-large-v3": "speech to text, not a chat model",
    "whisper-large-v3-turbo": "speech to text, not a chat model",
}

# Models on the list that cannot serve a chat role, with the reason.
NOT_USABLE_FOR_CHAT: dict[str, str] = {
    "canopylabs/orpheus-v1-english": "audio output, not text",
    "canopylabs/orpheus-arabic-saudi": "audio output, not text",
    "meta-llama/llama-prompt-guard-2-22m": "classifier, 512 tokens",
    "meta-llama/llama-prompt-guard-2-86m": "classifier, 512 tokens",
    "whisper-large-v3": "audio input, not text",
    "whisper-large-v3-turbo": "audio input, not text",
    "openai/gpt-oss-safeguard-20b": "safety classifier with a 2k TPM cap",
    "allam-2-7b": "4k context and Arabic-focused, too small for project work",
}


class UnknownRole(KeyError):
    pass


def _overrides() -> dict:
    raw = str(os.getenv(ENV_KEY, "") or "").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    clean: dict[str, list[tuple[str, str]]] = {}
    for role, value in data.items():
        if role not in ROLES or not isinstance(value, list):
            continue
        pairs: list[tuple[str, str]] = []
        for item in value:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                pairs.append((str(item[0]), str(item[1])))
        if pairs:
            clean[str(role)] = pairs
    return clean


def table() -> dict[str, list[tuple[str, str]]]:
    """The effective role table: defaults with any environment overrides applied."""
    effective = {role: list(pairs) for role, pairs in DEFAULT_ROLES.items()}
    effective.update(_overrides())
    return effective


def _provider_ready(provider: str) -> bool:
    from app.intelligence import providers
    status = providers.provider_status()
    return bool(status.get(f"{provider}_configured"))


def candidates_for(role: str) -> list[tuple[str, str]]:
    """Every (provider, model) for this role whose provider has a key."""
    if role not in ROLES:
        raise UnknownRole(f"{role!r} is not a role. Known: " + ", ".join(ROLES))
    return [pair for pair in table()[role] if _provider_ready(pair[0])]


def model_for(role: str) -> tuple[str, str]:
    """The first available model for this role, or a clear error."""
    ready = candidates_for(role)
    if ready:
        return ready[0]
    raise LookupError(
        f"No model is available for the {role!r} role. That role needs "
        + " or ".join(f"a {provider} key" for provider, _ in table()[role]) + ".")


def ensemble_candidates(limit: int = 3) -> list[tuple[str, str]]:
    """Different models, not the same one three times.

    The reasoning role leads, then the coding alternate, then a model from another
    provider. Two models on the same provider are allowed, because they are
    different models: qwen answering next to gpt-oss is a real second opinion,
    where gpt-oss answering next to itself is not.
    """
    seen: set[str] = set()
    chosen: list[tuple[str, str]] = []
    for role in ("reasoning", "coding", "general", "fast", "trivial"):
        for provider, model in candidates_for(role):
            if model in seen:
                continue
            seen.add(model)
            chosen.append((provider, model))
            if len(chosen) >= limit:
                return chosen
    return chosen


def describe() -> str:
    """A readable table of the roles in force, for the docs and the UI."""
    lines = ["role        provider  model                        notes"]
    for role in ROLES:
        ready = candidates_for(role)
        if not ready:
            lines.append(f"{role:<11} (unavailable) needs "
                         + " or ".join(provider for provider, _ in table()[role]))
            continue
        for index, (provider, model) in enumerate(ready):
            label = role if index == 0 else ""
            note = MODEL_NOTES.get(model, "")
            lines.append(f"{label:<11} {provider:<9} {model:<28} {note}")
    return "\n".join(lines)
