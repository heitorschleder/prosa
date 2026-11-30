import json
import os
from typing import Any

import httpx
import pytest

from prosa_agent.llm import ChatMessage, ModelUnavailable, ToolCall, ToolSpec
from prosa_agent.ollama_chat import OllamaChat
from prosa_agent.tools import SPECS

TOOL = ToolSpec("get_payment", "Look up a payment", {"type": "object", "properties": {}, "required": []})


def chat_with(handler: Any) -> OllamaChat:
    client = httpx.Client(base_url="http://ollama", transport=httpx.MockTransport(handler))
    return OllamaChat("http://ollama", "qwen2.5:7b", 30, client=client)


def test_request_shape_and_tool_call_parsing() -> None:
    sent: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {"function": {"name": "get_payment", "arguments": {"payment_id": "p1"}}},
                        {"function": {"name": "track_order", "arguments": '{"order_id": "o1"}'}},
                    ],
                }
            },
        )

    history = [
        ChatMessage("user", "status of p0?"),
        ChatMessage("assistant", "", tool_calls=[ToolCall("call_a", "get_payment", {"payment_id": "p0"})]),
        ChatMessage("tool", '{"status": "PAID"}', tool_call_id="call_a", tool_name="get_payment"),
        ChatMessage("assistant", "It is paid."),
        ChatMessage("user", "and p1?"),
    ]
    reply = chat_with(handler).complete("be helpful", history, [TOOL])
    body = sent[0]
    assert body["model"] == "qwen2.5:7b"
    assert body["stream"] is False
    assert body["options"]["temperature"] == 0
    assert body["messages"][0] == {"role": "system", "content": "be helpful"}
    assert body["messages"][2]["tool_calls"] == [
        {"function": {"name": "get_payment", "arguments": {"payment_id": "p0"}}}
    ]
    assert body["messages"][3] == {
        "role": "tool",
        "content": '{"status": "PAID"}',
        "tool_name": "get_payment",
    }
    assert body["tools"] == [
        {
            "type": "function",
            "function": {
                "name": "get_payment",
                "description": "Look up a payment",
                "parameters": TOOL.parameters,
            },
        }
    ]
    assert [(c.name, c.arguments) for c in reply.tool_calls] == [
        ("get_payment", {"payment_id": "p1"}),
        ("track_order", {"order_id": "o1"}),
    ]
    assert len({c.id for c in reply.tool_calls}) == 2


def test_missing_model_and_unreachable() -> None:
    missing = chat_with(lambda r: httpx.Response(404, json={"error": "model 'qwen2.5:7b' not found"}))
    with pytest.raises(ModelUnavailable, match=r"ollama pull qwen2\.5:7b"):
        missing.complete("s", [ChatMessage("user", "hi")], [])

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(ModelUnavailable, match="unreachable"):
        chat_with(refuse).complete("s", [ChatMessage("user", "hi")], [])


def test_unparseable_arguments_become_an_empty_call() -> None:
    reply = chat_with(
        lambda r: httpx.Response(
            200,
            json={
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{"function": {"name": "get_payment", "arguments": "{oops"}}],
                }
            },
        )
    ).complete("s", [ChatMessage("user", "hi")], [TOOL])
    assert reply.tool_calls[0].arguments == {}


def _ollama_has(model: str) -> bool:
    try:
        tags = httpx.get(
            os.environ.get("OLLAMA_URL", "http://localhost:11434") + "/api/tags", timeout=2
        ).json()
    except httpx.HTTPError:
        return False
    return any(m["name"] == model for m in tags.get("models", []))


@pytest.mark.ollama
def test_real_ollama_calls_get_payment_for_a_status_question() -> None:
    model = os.environ.get("CHAT_MODEL", "qwen2.5:7b")
    if not _ollama_has(model):
        pytest.skip(f"Ollama with {model} is not available")
    chat = OllamaChat(os.environ.get("OLLAMA_URL", "http://localhost:11434"), model, 180)
    reply = chat.complete(
        "You help support operators. Use the tools to look things up.",
        [ChatMessage("user", "What is the status of payment 3f2b9c1e-8d4a-4f6b-9e2c-1a7d5b8c9e0f?")],
        SPECS,
    )
    assert [c.name for c in reply.tool_calls] == ["get_payment"]
    assert reply.tool_calls[0].arguments["payment_id"] == "3f2b9c1e-8d4a-4f6b-9e2c-1a7d5b8c9e0f"
