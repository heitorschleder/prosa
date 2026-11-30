"""Test doubles: a deterministic embedder (same as the knowledge service's tests) and a scripted model."""

from __future__ import annotations

import hashlib
import math
import re
import uuid
from collections.abc import Callable, Sequence
from typing import Any

from prosa_agent.llm import ChatMessage, ToolCall, ToolSpec
from prosa_knowledge.db import EMBEDDING_DIM


class HashingEmbedder:
    """Deterministic bag-of-words vectors: texts sharing words point the same way."""

    model = "hashing-test"

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [_vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return _vector(text)


def _vector(text: str) -> list[float]:
    vec = [0.0] * EMBEDDING_DIM
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        bucket = int.from_bytes(hashlib.blake2b(word.encode(), digest_size=4).digest(), "big")
        vec[bucket % EMBEDDING_DIM] += 1.0
    if not any(vec):
        vec[0] = 1.0
    norm = math.sqrt(sum(v * v for v in vec))
    return [v / norm for v in vec]


Step = ChatMessage | Callable[[list[ChatMessage]], ChatMessage] | Exception


class ScriptedModel:
    """Returns pre-written assistant turns in order (raising the ones that are exceptions)."""

    name = "scripted"

    def __init__(self, *steps: Step) -> None:
        self.steps = list(steps)
        self.seen: list[list[ChatMessage]] = []

    def complete(self, system: str, messages: list[ChatMessage], tools: list[ToolSpec]) -> ChatMessage:
        self.seen.append(list(messages))
        if not self.steps:
            raise AssertionError("the model was called more often than scripted")
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return step(messages) if callable(step) else step


def say(text: str) -> ChatMessage:
    return ChatMessage(role="assistant", content=text)


def call(name: str, **arguments: Any) -> ChatMessage:
    return ChatMessage(
        role="assistant",
        content="",
        tool_calls=[ToolCall(id=f"call_{uuid.uuid4().hex[:8]}", name=name, arguments=arguments)],
    )
