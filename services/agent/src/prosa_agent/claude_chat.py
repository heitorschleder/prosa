"""Chat with Claude through the Anthropic SDK (`ASSIST_PROVIDER=claude`).

Each assistant turn keeps Claude's own content blocks (`native`), thinking blocks included, and
sends them back unchanged on the next request, as the API requires.
"""

from __future__ import annotations

from typing import Any

import anthropic

from prosa_agent.llm import ChatMessage, ModelRejected, ModelUnavailable, ToolCall, ToolSpec

MAX_TOKENS = 16_000
# Support replies and tool choice are routine work; low effort keeps answers short and quick.
EFFORT = "low"


class ClaudeChat:
    def __init__(self, model: str, client: Any) -> None:
        """`client` is an `anthropic.Anthropic` (or anything exposing `.beta.messages.create`)."""
        self.name = f"claude/{model}"
        self._model = model
        self._client = client

    def complete(self, system: str, messages: list[ChatMessage], tools: list[ToolSpec]) -> ChatMessage:
        try:
            response = self._client.beta.messages.create(
                model=self._model,
                max_tokens=MAX_TOKENS,
                system=system,
                messages=_to_claude(messages),
                tools=[
                    {
                        "name": t.name,
                        "description": t.description,
                        "input_schema": t.parameters,
                        "strict": True,
                    }
                    for t in tools
                ],
                output_config={"effort": EFFORT},
                # On a policy decline, the API re-runs the request on a fallback model it picks.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except (anthropic.APIConnectionError, anthropic.RateLimitError, anthropic.InternalServerError) as e:
            raise ModelUnavailable(f"Claude is unavailable: {e}") from e
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as e:
            raise ModelUnavailable(f"Claude rejected the API key (ANTHROPIC_API_KEY): {e}") from e
        except anthropic.APIStatusError as e:
            if e.status_code >= 500:
                raise ModelUnavailable(f"Claude answered {e.status_code}: {e}") from e
            raise ModelRejected(f"Claude rejected the request ({e.status_code}): {e}") from e
        if response.stop_reason == "refusal":
            return ChatMessage(role="assistant", content="The model declined this request.")
        text = "".join(b.text for b in response.content if b.type == "text")
        calls = [ToolCall(b.id, b.name, dict(b.input)) for b in response.content if b.type == "tool_use"]
        native = [b.model_dump(mode="json", exclude_none=True) for b in response.content]
        return ChatMessage(role="assistant", content=text, tool_calls=calls, native=native)


def _to_claude(messages: list[ChatMessage]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in messages:
        if m.role == "tool":
            block = {
                "type": "tool_result",
                "tool_use_id": m.tool_call_id,
                "content": m.content,
                "is_error": m.is_error,
            }
            # All results for one assistant turn go back in a single user message.
            if out and out[-1]["role"] == "user" and isinstance(out[-1]["content"], list):
                out[-1]["content"].append(block)
            else:
                out.append({"role": "user", "content": [block]})
        elif m.role == "assistant":
            content: list[dict[str, Any]] = m.native or [
                *([{"type": "text", "text": m.content}] if m.content else []),
                *(
                    {"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments}
                    for c in m.tool_calls
                ),
            ]
            out.append({"role": "assistant", "content": content})
        else:
            out.append({"role": "user", "content": m.content})
    return out
