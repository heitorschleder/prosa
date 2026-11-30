# 0005 - Agent loop of our own, with Ollama or Claude behind one interface

- Status: proposed
- Date: 2026-11-30

## Context and problem

The agent has to run with nothing but a laptop (Ollama) and optionally with Claude
(`ASSIST_PROVIDER=claude`). The two speak different tool-calling formats: Ollama's `/api/chat`
takes OpenAI-style `function` tools and returns tool calls without ids; Claude's Messages API takes
`input_schema` tools, returns `tool_use` blocks with ids, and requires its own content blocks
(thinking included) to be sent back unchanged.

## Considered options

- An agent framework (LangChain, LlamaIndex).
- The Anthropic SDK's tool runner, with an Ollama shim.
- A small loop of our own over a `ChatModel` interface, with one adapter per provider.

## Decision

A loop of our own (`agent.py`, about 60 lines) over
`ChatModel.complete(system, messages, tools) -> ChatMessage`.

- Messages are provider-neutral (`user`, `assistant` with tool calls, `tool` with the call id and an
  error flag). Each assistant message also keeps the provider's own form (`native`): the Claude adapter
  stores the response's content blocks and replays them unchanged.
- `OllamaChat` posts to `/api/chat` with `temperature: 0` and generates call ids. Default model
  `qwen2.5:7b`: it calls tools reliably on CPU-sized hardware and is already a common local pull.
- `ClaudeChat` uses the official `anthropic` SDK: model `claude-opus-5-5`, effort `low` (support
  replies are routine), `strict` tool schemas, and the server-side refusal fallback beta.
- At most `MAX_TOOL_ROUNDS` (6) model calls per turn; past that the reply says so.
- A turn runs in memory and is written in one transaction at the end. No pool connection waits on
  the model, and a model failure stores nothing. If anything was written to the conversation while
  the turn ran (another turn, an operator's decision), the turn is dropped with `409` and the operator
  sends it again: storing it would record a reply to a history the model never saw, and Claude rejects
  replayed thinking whose earlier conversation changed.
- Claude refusing the request itself (`4xx`, e.g. a conversation too long) is `502`; Claude or
  Ollama being unreachable is `503`.

## Consequences

- The tool loop, guardrails and tests are the same for both providers; adapters are tested with fake
  transports, and one test runs against a real local `qwen2.5:7b` when it is available.
- No framework to learn or upgrade, but no framework features either (memory, tracing UIs).
- A 7B local model is noticeably weaker than Claude: it sometimes answers in Portuguese to an English
  question or skips citing a document. The eval suite (A4) will measure this per provider.
