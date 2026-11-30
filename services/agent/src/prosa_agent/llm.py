"""Provider-neutral chat types and the interface every chat model adapter implements."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol


class ModelUnavailable(Exception):
    """The chat model could not answer (down, slow, not pulled, rate limited)."""


class ModelRejected(Exception):
    """The chat model refused the request itself (too long, bad configuration). Retrying will not help."""


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema with additionalProperties: false


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ChatMessage:
    role: Literal["user", "assistant", "tool"]
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str | None = None  # for role "tool": the call this answers
    tool_name: str | None = None  # for role "tool"
    is_error: bool = False  # for role "tool"
    native: Any = None  # provider-specific form of an assistant turn, replayed unchanged


class ChatModel(Protocol):
    name: str

    def complete(self, system: str, messages: list[ChatMessage], tools: list[ToolSpec]) -> ChatMessage: ...
