# 0011 - Grounded operator answers: forced search, the documents searched, no invented sources

- Status: proposed
- Date: 2026-12-01

(0010 is the widget and console redesign, in review at the same time.)

## Context and problem

The eval suite (ADR 0009) showed that `qwen2.5:7b`, the default local model, never cited a document
(0% citation) and answered 4 of the 8 documentation questions without calling `search_docs` ("the
documentation does not specify…"). None of the 8 documentation cases passed. The operator could not
tell an answer from the documentation from one the model made up.

## Considered options

1. **Prompt only:** ask for a search before any how-to answer and for the path at the end.
2. **Force the search in code** when the model answers a documentation question without it.
3. **Add the sources in code** when the reply names none.
4. **Retrieve before every message** (classic RAG: passages always in the prompt).

## Decision

Options 1, 2 and 3 together, for the operator channel. The widget is unchanged: buyers never see
document paths (ADR 0007).

- **Prompt.** `search_docs` is to be called before answering any question about how Vintém or Balaio
  work, even when the model thinks it knows, and the answer ends with the path of each document used.
- **Forced search** (`Agent(force_search=True)`). When the operator's message names no id (no UUID)
  and has at least four words, the conversation has not used a tool yet, and the model answers in
  its first round without calling any tool, that answer is dropped, never
  stored, and the agent calls `search_docs` itself with the message as query. The model then answers
  with the passages. This happens at most once per turn. A message with an id is a lookup, so it is
  left alone. Option 4 would put passages in front of every refund and order lookup as well, and it
  would also skip the model's own query, which is better than the raw message when it does search.
- **"Documents searched:" line** (`cite_sources=True`). When the turn searched and the reply names
  none of the returned documents, the agent appends `Documents searched: [a], [b]` (at most three,
  best-ranked first). It says *searched*, not *sources*: the agent knows what the search returned,
  not which passage the model used.
- **No invented sources.** With the prompt asking for paths, the 7B model also cited documents that
  do not exist after a payment or order lookup (`[vintem/api/refund.md]`). Its prompt-only run scored
  38% on the new `sources` check, which requires every cited path to exist in `corpus/`. A prompt
  line telling it to cite only searched paths made this worse, so the agent now drops any bracketed
  `.md` citation that no `search_docs` call in the conversation returned.

**Forced search runs on Ollama only.** Claude Opus 5.5 always thinks, and an assistant turn the agent
made up (a `tool_use` without Claude's own thinking blocks) is not something to replay to it in later
requests without testing it against the API. There is no key on the build machine. Claude gets the
prompt, the "Documents searched:" line and the citation filter. The two edits change only the stored
text the operator reads; Claude replays its own blocks (`native`), unchanged.

## Results (`qwen2.5:7b`, 24 cases, temperature 0)

| | before | prompt only | prompt + grounding |
|---|---|---|---|
| cases passing every check | 46% | 42% | **79%** |
| documentation cases | 0/8 | 5/8 | 7/8 |
| citation | 0% | 75% | 100% |
| cited by the model itself | 0% | 75% | 75% |
| sources (no invented path) | n/a | 38% | 100% |

The prompt alone fixes most of the documentation cases, but it also makes the model add made-up paths
to lookups, so fewer cases pass overall. The code layers keep the gain and remove the made-up paths.

## Consequences

- Forced search skips messages shorter than four words ("hi", "thanks!") and conversations that already
  used a tool, where an answer without tools usually comes from the conversation itself ("what was the
  amount again?"). The review found that without these limits a greeting got a search and an
  unrelated "Documents searched:" line, and a correct follow-up answer was thrown away. A longer
  message without an id that is not a documentation question still costs one search and one more
  model call (about 2 s on the 7B).
- An answer from memory is never shown to the operator when the forced search runs; the conversation
  stores the search as a tool call, so the console shows it like any other.
- The "Documents searched:" line can list a document that the model did not use. That is the
  trade-off for having a line at all when the model cites nothing.
- The citation filter removes only bracketed `.md` paths. An invented path written without brackets
  would stay; the `sources` check would catch it in the suite.
- Forced search keys off "no UUID in the message". A documentation question that quotes a payment id
  is not forced; the prompt still asks for a search.
