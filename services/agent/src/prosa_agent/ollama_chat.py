"""Chat with a local Ollama model through /api/chat with tools."""

from __future__ import annotations

import json
from typing import Any

import httpx

from prosa_agent.llm import ChatMessage, ModelUnavailable, ToolCall, ToolSpec


class OllamaChat:
    def __init__(
        self, base_url: str, model: str, timeout_s: float, client: httpx.Client | None = None
    ) -> None:
        self.name = f"ollama/{model}"
        self._model = model
        self._base_url = base_url.rstrip("/")
        self._client = client or httpx.Client(base_url=self._base_url, timeout=timeout_s)

    def complete(self, system: str, messages: list[ChatMessage], tools: list[ToolSpec]) -> ChatMessage:
        body = {
            "model": self._model,
            "messages": [{"role": "system", "content": system}, *(_to_ollama(m) for m in messages)],
            "tools": [
                {
                    "type": "function",
                    "function": {"name": t.name, "description": t.description, "parameters": t.parameters},
                }
                for t in tools
            ],
            "stream": False,
            # Tool choice and amounts should not vary between runs of the same conversation.
            "options": {"temperature": 0},
        }
        where = f"Ollama at {self._base_url} (model {self._model})"
        try:
            response = self._client.post("/api/chat", json=body)
        except httpx.TimeoutException as e:
            raise ModelUnavailable(f"{where} timed out: {e}") from e
        except httpx.HTTPError as e:
            raise ModelUnavailable(f"{where} is unreachable: {e}") from e
        if response.status_code == 404:
            raise ModelUnavailable(f"{where}: model not pulled, run `ollama pull {self._model}`")
        if response.is_error:
            raise ModelUnavailable(f"{where} answered {response.status_code}: {response.text[:200]}")
        message = response.json()["message"]
        calls = [
            ToolCall(
                id=str(call.get("id") or f"call_{index}_{len(messages)}"),
                name=call["function"]["name"],
                arguments=_arguments(call["function"].get("arguments")),
            )
            for index, call in enumerate(message.get("tool_calls") or [])
        ]
        return ChatMessage(role="assistant", content=message.get("content") or "", tool_calls=calls)


def _to_ollama(message: ChatMessage) -> dict[str, Any]:
    if message.role == "tool":
        return {"role": "tool", "content": message.content, "tool_name": message.tool_name}
    out: dict[str, Any] = {"role": message.role, "content": message.content}
    if message.tool_calls:
        out["tool_calls"] = [
            {"function": {"name": c.name, "arguments": c.arguments}} for c in message.tool_calls
        ]
    return out


def _arguments(raw: Any) -> dict[str, Any]:
    """Ollama usually sends an object; some models put a JSON string there. Anything else becomes {}
    and the tool reports the missing arguments back to the model."""
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}
