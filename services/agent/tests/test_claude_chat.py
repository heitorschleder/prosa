from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest

from prosa_agent.claude_chat import ClaudeChat
from prosa_agent.llm import ChatMessage, ModelRejected, ModelUnavailable, ToolCall, ToolSpec

TOOL = ToolSpec(
    "get_payment",
    "Look up a payment",
    {
        "type": "object",
        "properties": {"payment_id": {"type": "string"}},
        "required": ["payment_id"],
        "additionalProperties": False,
    },
)


class Block(SimpleNamespace):
    def model_dump(self, **_: Any) -> dict[str, Any]:
        return dict(vars(self))


class FakeMessages:
    def __init__(self, *responses: Any) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        reply = self.responses.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def client(messages: FakeMessages) -> Any:
    return SimpleNamespace(beta=SimpleNamespace(messages=messages))


def response(*blocks: Block, stop_reason: str = "end_turn") -> SimpleNamespace:
    return SimpleNamespace(content=list(blocks), stop_reason=stop_reason)


def test_request_shape_and_native_replay() -> None:
    thinking = Block(type="thinking", thinking="", signature="sig")
    use = Block(type="tool_use", id="toolu_1", name="get_payment", input={"payment_id": "p1"})
    fake = FakeMessages(
        response(thinking, use, stop_reason="tool_use"), response(Block(type="text", text="Paid."))
    )
    chat = ClaudeChat("claude-opus-5-5", client(fake))

    first = chat.complete("sys", [ChatMessage("user", "status of p1?")], [TOOL])
    assert first.tool_calls == [ToolCall("toolu_1", "get_payment", {"payment_id": "p1"})]
    request = fake.calls[0]
    assert request["model"] == "claude-opus-5-5"
    assert request["system"] == "sys"
    assert request["betas"] == ["server-side-fallback-2026-07-01"]
    assert request["fallbacks"] == "default"
    assert request["output_config"] == {"effort": "low"}
    assert request["tools"] == [
        {
            "name": "get_payment",
            "description": "Look up a payment",
            "input_schema": TOOL.parameters,
            "strict": True,
        }
    ]

    history = [
        ChatMessage("user", "status of p1?"),
        first,
        ChatMessage("tool", '{"status": "PAID"}', tool_call_id="toolu_1", tool_name="get_payment"),
        ChatMessage("tool", '{"error": "x"}', tool_call_id="toolu_2", tool_name="get_payment", is_error=True),
    ]
    second = chat.complete("sys", history, [TOOL])
    assert second.content == "Paid."
    sent = fake.calls[1]["messages"]
    assert sent[1] == {"role": "assistant", "content": [vars(thinking), vars(use)]}
    assert sent[2] == {
        "role": "user",
        "content": [
            {
                "type": "tool_result",
                "tool_use_id": "toolu_1",
                "content": '{"status": "PAID"}',
                "is_error": False,
            },
            {"type": "tool_result", "tool_use_id": "toolu_2", "content": '{"error": "x"}', "is_error": True},
        ],
    }


def test_assistant_turn_without_native_is_rebuilt() -> None:
    fake = FakeMessages(response(Block(type="text", text="ok")))
    history = [
        ChatMessage("user", "hi"),
        ChatMessage(
            "assistant", "Looking", tool_calls=[ToolCall("call_1", "get_payment", {"payment_id": "p"})]
        ),
        ChatMessage("tool", "{}", tool_call_id="call_1", tool_name="get_payment"),
    ]
    ClaudeChat("claude-opus-5-5", client(fake)).complete("s", history, [TOOL])
    assert fake.calls[0]["messages"][1] == {
        "role": "assistant",
        "content": [
            {"type": "text", "text": "Looking"},
            {"type": "tool_use", "id": "call_1", "name": "get_payment", "input": {"payment_id": "p"}},
        ],
    }


def test_refusal_is_a_plain_reply() -> None:
    fake = FakeMessages(response(stop_reason="refusal"))
    reply = ClaudeChat("claude-opus-5-5", client(fake)).complete("s", [ChatMessage("user", "x")], [])
    assert reply.content == "The model declined this request."
    assert reply.tool_calls == []
    assert reply.native is None


def test_connection_and_overload_are_unavailable() -> None:
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    fake = FakeMessages(
        anthropic.APIConnectionError(request=request),
        anthropic.RateLimitError("slow down", response=httpx2.Response(429, request=request), body=None),
    )
    chat = ClaudeChat("claude-opus-5-5", client(fake))
    for _ in range(2):
        with pytest.raises(ModelUnavailable, match="Claude"):
            chat.complete("s", [ChatMessage("user", "x")], [])


def test_rejected_request_is_a_model_rejection_not_a_crash() -> None:
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    fake = FakeMessages(
        anthropic.BadRequestError(
            "prompt is too long", response=httpx2.Response(400, request=request), body=None
        )
    )
    with pytest.raises(ModelRejected, match="prompt is too long"):
        ClaudeChat("claude-opus-5-5", client(fake)).complete("s", [ChatMessage("user", "x")], [])
