"""NVIDIA NIM inference engine — self-hosted inference microservices."""

from __future__ import annotations

import json
import logging
import os
from collections.abc import AsyncIterator, Sequence
from typing import Any, Dict, List

import httpx

from ultron.core._network import endpoint_is_local_network
from ultron.core.registry import EngineRegistry
from ultron.core.types import Message
from ultron.engine._base import (
    EngineConnectionError,
    InferenceEngine,
    estimate_prompt_tokens,
    messages_to_dicts,
)
from ultron.engine._stubs import StreamChunk

logger = logging.getLogger(__name__)


def _host_is_local(host: str) -> bool:
    """Return True when *host* points at this machine or the local network."""
    return endpoint_is_local_network(host)


# NOVA: models that answer on /models but not on /chat/completions. Measured against
# NVIDIA's gateway: bigcode/starcoder2-15b returns "404 page not found" there even with
# no key at all, while a chat model returns 401 without a key and 403 with a bad one.
_NOT_CHAT_WORDS = (
    "embed", "rerank", "clip", "detector", "guard", "translate", "tts", "asr",
    "whisper", "parse", "safety", "retriever", "moderation", "calibration", "pii",
    "starcoder", "codegemma",
)


def chat_capable(model_id: str) -> bool:
    leaf = model_id.rsplit("/", 1)[-1].lower().split(":")[0]
    return bool(leaf) and not any(word in leaf for word in _NOT_CHAT_WORDS)


#: Tried before anything else when a model 404s, because these are the ones NOVA
#: offers in Settings. The provider's own list order is not a ranking: gemma-3-12b-it
#: comes before the Nemotrons there and answers 404 "Not found for account" on a key
#: that answers fine on Nemotron, which is how "the first chat model" can be wrong.
_PREFERRED = (
    "nvidia/nemotron-3.5-lightning-30b-a3b",
    "nvidia/nemotron-3.5-bolt-e4b",
    "nvidia/nemotron-3.5-decision-8b",
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
)


@EngineRegistry.register("nim")
class NIMEngine(InferenceEngine):
    """NVIDIA NIM inference engine.

    Supports local and remote NIM deployments with OpenAI-compatible API.
    Requires NIM_API_KEY or NVIDIA_API_KEY for NVIDIA-hosted NIM endpoints;
    optional for self-hosted.
    """

    engine_id = "nim"
    _default_host = "https://integrate.api.nvidia.com"
    _api_prefix = "/v1"
    # Conservative class-level default: an unconfigured NIM talks to NVIDIA's
    # hosted endpoint. Engine fallback uses this flag to prefer the same
    # boundary, and without it a healthy local Ollama lost
    # to a remote API whenever the preferred engine was unavailable. The
    # instance value below reflects the host actually in use, so a self-hosted
    # NIM is still recognised as local.
    is_cloud = True

    def __init__(self, host: str | None = None, *, timeout: float = 600.0) -> None:
        env_host = os.environ.get("NIM_HOST")
        self._host = (host or env_host or self._default_host).rstrip("/")
        self.is_cloud = not _host_is_local(self._host)

        api_key = os.environ.get("NIM_API_KEY") or os.environ.get("NVIDIA_API_KEY", "")
        self._api_key = api_key if api_key else None
        # NVIDIA's hosted API needs a key, so without one there is nothing to
        # probe: engine discovery must not contact it on a local-only setup.
        self._configured = bool(self._api_key) or self._host != self._default_host

        headers = {}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        self._timeout = timeout
        self._client = httpx.Client(
            base_url=self._host,
            timeout=timeout,
            headers=headers,
        )

    def _switch_model(self, failed: str) -> str | None:
        """The one model to try after a 403 or a 404. Never a loop, never a second guess."""
        candidates: list[str] = []
        try:
            listing = self._client.get(f"{self._api_prefix}/models", headers=self._get_headers())
            if listing.status_code == 200:
                for row in listing.json().get("data") or []:
                    mid = str((row or {}).get("id") or "")
                    if mid and chat_capable(mid):
                        candidates.append(mid)
        except Exception:  # noqa: BLE001 - a missing list is not a reason to give up
            logger.info("could not read the NIM model list", exc_info=True)
        ordered = [m for m in _PREFERRED if m in candidates] + [m for m in candidates if m not in _PREFERRED]
        for candidate in ordered:
            if candidate != failed:
                logger.warning("NIM model %s was not available; retrying once on %s", failed, candidate)
                return candidate
        return None

    @staticmethod
    def _with_text(data: Dict[str, Any]) -> Dict[str, Any]:
        """Two things he should never have to discover for himself.

        A reasoning model can answer with content null and its words in
        reasoning_content, which reads as an empty reply. And when the engine
        switched models, he is told in one line at the top of the answer, rather
        than silently getting a different model than the one Settings names.
        """
        switched_from = data.get("_nova_switched_from")
        switched_to = data.get("_nova_switched_to")
        for choice in data.get("choices") or []:
            message = (choice or {}).get("message") or {}
            if not (message.get("content") or "").strip():
                reasoning = (message.get("reasoning_content") or "").strip()
                if reasoning:
                    message["content"] = reasoning
            if switched_from and switched_to:
                text = (message.get("content") or "").strip()
                notice = (
                    f"Switched to {switched_to}: {switched_from} isn't available on this key. "
                    "Settings > AI provider will keep the new one."
                )
                message["content"] = f"{notice}\n\n{text}".strip()
        return data

    def _get_headers(self) -> Dict[str, str]:
        """Get headers for requests, including auth if configured."""
        headers = {}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    def generate(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 1024,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        # NOVA: NVIDIA's own API wants the id without its vendor prefix, and the
        # brain has always stripped it - but this engine sent it verbatim, so any
        # caller that did not go through the brain (automatic memory extraction) got
        # a 404 on every model call. Same rule as the brain, in one place.
        if model.startswith("nvidia/") and model.count("/") >= 2:
            model = model.removeprefix("nvidia/")
        payload: Dict[str, Any] = {
            "model": model,
            "messages": messages_to_dicts(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
            **kwargs,
        }
        if "tools" in payload and "tool_choice" not in payload:
            payload["tool_choice"] = "auto"
        try:
            url = f"{self._api_prefix}/chat/completions"
            resp = self._client.post(url, json=payload, headers=self._get_headers())
            resp.raise_for_status()
        except (httpx.ConnectError, httpx.TimeoutException) as exc:
            raise EngineConnectionError(
                f"NIM engine not reachable at {self._host}"
            ) from exc
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (502, 503, 504):
                raise EngineConnectionError(
                    f"NIM engine at {self._host} returned {exc.response.status_code}"
                ) from exc
            if exc.response.status_code in (403, 404):
                # NOVA: never stop and print. One switch, one retry, and say so.
                swapped = self._switch_model(model)
                if swapped:
                    payload["model"] = swapped
                    resp = self._client.post(url, json=payload, headers=self._get_headers())
                    resp.raise_for_status()
                    data = resp.json()
                    data["_nova_switched_from"] = model
                    data["_nova_switched_to"] = swapped
                    return self._with_text(data)
            raise
        data = resp.json()
        choices = data.get("choices", [])
        if not choices:
            return {
                "content": "",
                "usage": data.get("usage", {}),
                "model": data.get("model", model),
                "finish_reason": "error",
            }
        choice = choices[0]
        usage = data.get("usage", {})
        reported_prompt = usage.get("prompt_tokens", 0)
        estimated_prompt = estimate_prompt_tokens(messages)
        prompt_tokens = max(reported_prompt, estimated_prompt)
        completion_tokens = usage.get("completion_tokens", 0)
        result: Dict[str, Any] = {
            "content": choice["message"].get("content") or "",
            "usage": {
                "prompt_tokens": prompt_tokens,
                "prompt_tokens_evaluated": reported_prompt or prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
            "model": data.get("model", model),
            "finish_reason": choice.get("finish_reason", "stop"),
        }
        raw_tool_calls = choice["message"].get("tool_calls", [])
        if raw_tool_calls:
            result["tool_calls"] = [
                {
                    "id": tc.get("id", ""),
                    "name": tc.get("function", {}).get("name", ""),
                    "arguments": tc.get("function", {}).get("arguments", "{}"),
                }
                for tc in raw_tool_calls
            ]
        return result

    async def stream(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 1024,
        **kwargs: Any,
    ) -> AsyncIterator[str]:
        payload: Dict[str, Any] = {
            "model": model,
            "messages": messages_to_dicts(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
            **kwargs,
        }
        if "tools" in payload and "tool_choice" not in payload:
            payload["tool_choice"] = "auto"
        try:
            url = f"{self._api_prefix}/chat/completions"
            async with httpx.AsyncClient(
                base_url=self._host,
                timeout=self._timeout,
                headers=self._get_headers(),
            ) as client:
                async with client.stream("POST", url, json=payload) as resp:
                    resp.raise_for_status()
                    async for line in resp.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data_str = line[len("data:") :].strip()
                        if data_str == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data_str)
                        except json.JSONDecodeError:
                            continue
                        choices = chunk.get("choices", [])
                        if not choices:
                            continue
                        delta = choices[0].get("delta", {})
                        content = delta.get("content")
                        if content:
                            yield content
        except (httpx.ConnectError, httpx.TimeoutException) as exc:
            raise EngineConnectionError(
                f"NIM engine not reachable at {self._host}"
            ) from exc
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (502, 503, 504):
                raise EngineConnectionError(
                    f"NIM engine at {self._host} returned {exc.response.status_code}"
                ) from exc
            raise

    async def stream_full(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 1024,
        **kwargs: Any,
    ) -> AsyncIterator["StreamChunk"]:
        """Yield StreamChunks with content, tool_calls, and finish_reason."""
        msg_dicts = messages_to_dicts(messages)
        payload: Dict[str, Any] = {
            "model": model,
            "messages": msg_dicts,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
            **kwargs,
        }
        if "tools" in payload and "tool_choice" not in payload:
            payload["tool_choice"] = "auto"
        try:
            url = f"{self._api_prefix}/chat/completions"
            async with httpx.AsyncClient(
                base_url=self._host,
                timeout=self._timeout,
                headers=self._get_headers(),
            ) as client:
                async with client.stream("POST", url, json=payload) as resp:
                    resp.raise_for_status()
                    async for line in resp.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data_str = line[len("data:") :].strip()
                        if data_str == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data_str)
                        except json.JSONDecodeError:
                            continue
                        choices = chunk.get("choices", [])
                        if not choices:
                            continue
                        choice = choices[0]
                        delta = choice.get("delta", {})
                        finish = choice.get("finish_reason")
                        content = delta.get("content")
                        tool_calls = delta.get("tool_calls")
                        usage = chunk.get("usage")

                        if content or tool_calls or finish or usage:
                            yield StreamChunk(
                                content=content,
                                tool_calls=tool_calls,
                                finish_reason=finish,
                                usage=usage,
                            )
        except (httpx.ConnectError, httpx.TimeoutException) as exc:
            raise EngineConnectionError(
                f"NIM engine not reachable at {self._host}"
            ) from exc
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (502, 503, 504):
                raise EngineConnectionError(
                    f"NIM engine at {self._host} returned {exc.response.status_code}"
                ) from exc
            raise

    def list_models(self) -> List[str]:
        if not self._configured:
            return []
        try:
            resp = self._client.get(
                f"{self._api_prefix}/models",
                headers=self._get_headers(),
            )
            resp.raise_for_status()
        except (
            httpx.ConnectError,
            httpx.TimeoutException,
            httpx.HTTPStatusError,
        ) as exc:
            logger.warning("Failed to list models from NIM at %s: %s", self._host, exc)
            return []
        data = resp.json()
        return [m["id"] for m in data.get("data", [])]

    def health(self) -> bool:
        if not self._configured:
            logger.debug("NIM skipped: no NIM_API_KEY, NVIDIA_API_KEY or NIM_HOST set")
            return False
        try:
            resp = self._client.get(
                f"{self._api_prefix}/health/ready",
                timeout=2.0,
                headers=self._get_headers(),
            )
            if resp.status_code == 200:
                return True
        except Exception:
            pass
        try:
            resp = self._client.get(
                f"{self._api_prefix}/models",
                timeout=2.0,
                headers=self._get_headers(),
            )
            return resp.status_code == 200
        except Exception as exc:
            logger.debug("NIM health check failed at %s: %s", self._host, exc)
            return False

    def close(self) -> None:
        self._client.close()

    def __repr__(self) -> str:
        return f"NIMEngine(host={self._host})"
