# Prosa

A support assistant for the [Vintém](https://github.com/heitorschleder/vintem) payments platform and the
[Balaio](https://github.com/heitorschleder/balaio) marketplace. Prosa is built in stages. So far it has:

- the **knowledge service**, which indexes both products' documentation and answers a question with the
  passages most likely to contain it, plus where each passage came from;
- the **agent**, a copilot for Balaio's support operators. It answers from the docs, looks up Vintém
  payments and Balaio orders, and proposes refunds. A refund runs only when the operator confirms it,
  and it runs once.

Later stages add a chat widget with handoff to a human, and an eval suite.

## Architecture

```
corpus/vintem/*.md ─┐                                                    ┌─ GET /search?q=…
corpus/balaio/*.md ─┴─ chunk by heading ─ embed (Ollama) ─ Postgres ─────┤
                         (≤1500 chars)    nomic-embed-text  pgvector HNSW │  vector rank ─┐
                                          768-d             + tsvector GIN│  text rank  ──┴─ RRF ─ top k
                                                                          └─ POST /ingest
```

- **Chunking** ([ADR 0003](docs/adr/0003-chunking-and-embeddings.md)): one chunk per heading section,
  split between paragraphs when longer than 1500 characters. Code fences are never split. Each chunk
  carries its heading path (`Vintém > Run locally > Payments walkthrough > Webhooks`), and the path is
  embedded with the text.
- **Incremental ingest:** documents whose content hash and embedding model match the stored ones are
  skipped. Changed documents are replaced, and removed documents are deleted, including a whole source
  dropped from the corpus (an empty corpus is refused rather than wiping the index). Each document commits on
  its own, and an advisory lock makes concurrent ingests take turns.
- **Hybrid retrieval** ([ADR 0004](docs/adr/0004-hybrid-retrieval.md)): HNSW cosine similarity catches
  paraphrases, Postgres full-text search catches exact identifiers (`idempotency-conflict`), and
  Reciprocal Rank Fusion merges the two rankings.
- **Corpus:** a committed snapshot of the READMEs and ADRs of both products. `corpus/manifest.json`
  records the commit each file came from.

Python 3.12, FastAPI, psycopg 3 with explicit SQL, pgvector
([ADR 0002](docs/adr/0002-python-for-the-assist-services.md)).

### Agent

```
operator ── POST /conversations/{id}/messages ──▶ agent loop ──▶ chat model (Ollama qwen2.5:7b, or Claude)
                                                    │  ▲
                                         tool calls ▼  │ results (data, never instructions)
              search_docs ─▶ knowledge   get_payment ─▶ Vintém   track_order ─▶ Balaio orders + shipping
              propose_refund ─▶ checks against Vintém ─▶ PENDING action (nothing refunded)

operator ── POST /actions/{id}/confirm ──▶ lock action ─▶ Vintém refund, Idempotency-Key prosa-action-<id>
```

- **Loop** ([ADR 0005](docs/adr/0005-agent-loop-and-providers.md)): the model calls tools until it answers
  in text, at most 6 rounds per turn. Ollama (`qwen2.5:7b`) by default; `ASSIST_PROVIDER=claude` uses
  `claude-opus-5-5` through the Anthropic SDK. A turn is written in one transaction when it ends, so a
  model failure stores nothing and no database connection waits on the model.
- **Refunds need an operator** ([ADR 0006](docs/adr/0006-confirmed-actions.md)): `propose_refund` checks
  the payment's status, the refundable amount (`capturedMinor - refundedMinor`) and a per-refund limit
  (R$ 500,00), then stores a pending action whose summary comes from Vintém's data. Only
  `POST /actions/{id}/confirm` executes it. Concurrent confirms produce one refund; if Vintém is
  unreachable, the next confirm resends the same idempotency key, so a refund that did land is not
  repeated.
- **Orders to payments:** Balaio describes each Vintém payment as `Balaio order <id> payment <attempt>`;
  `track_order` finds it in Vintém's payment list (up to 500 most recent payments).
- **Privacy:** `track_order` returns the destination city and state, never the buyer's email or street.

## Run locally

```bash
docker compose up
```

This starts Postgres with pgvector and Ollama, pulls `nomic-embed-text` (274 MB) and `qwen2.5:7b`
(4.7 GB) on the first run, and indexes the corpus once (`ingest` exits after logging
`added 23, updated 0, unchanged 0, removed 0 (176 chunks written)`). It then serves the API on
<http://127.0.0.1:8610> and the agent API on <http://127.0.0.1:8611>. No manual database setup is
needed; migrations run on start.

Ollama in Docker on a Mac runs on the CPU, which is slow for a 7B chat model. To use the host's Ollama
(Metal GPU) instead; the models are then pulled on the host:

```bash
OLLAMA_URL=http://host.docker.internal:11434 docker compose up
```

The agent acts on Vintém and Balaio running on the host. Start them from their repositories
(`docker compose up` in each), or point `VINTEM_URL`, `BALAIO_ORDERS_URL` and `BALAIO_SHIPPING_URL`
elsewhere. Without them the agent still answers documentation questions, and says the other services
are unavailable.

### Search

```bash
curl -s '127.0.0.1:8610/search?q=how+are+webhooks+retried&k=3'
```

```json
{
  "query": "how are webhooks retried",
  "hits": [
    {
      "source": "vintem",
      "path": "adr/0007-webhooks.md",
      "title": "0007 - Webhooks from the event stream, signed and retried",
      "heading": "0007 - Webhooks from the event stream, signed and retried > Decision",
      "text": "…",
      "score": 0.0323,
      "vectorRank": 3,
      "textRank": 1
    },
    …
  ]
}
```

| Parameter | |
|---|---|
| `q` | Question or keywords, 1–500 characters. |
| `k` | Number of passages, 1–20 (default 5). |
| `source` | `vintem` or `balaio` to search one product. |

Invalid input returns `422`; an unreachable embedding model or database returns `503`. Both are
`application/problem+json`.

Results from the snapshot in `corpus/` (top 3 shown as `score source/path › section (vector rank, text rank)`):

| Query | Top hits |
|---|---|
| how are webhooks retried | `0.0323 vintem/adr/0007-webhooks.md › Decision (3, 1)` · `0.0315 vintem/README.md › Run locally › Payments walkthrough › Webhooks (5, 2)` · `0.0315 vintem/adr/0007-webhooks.md › Decision (4, 3)` |
| what happens when I reuse an idempotency key with a different body | `0.0325 vintem/adr/0004-payments-service-and-ledger-operations.md (2, 1)` · `0.0320 vintem/adr/0003-idempotent-journal-entries.md › Decision (3, 2)` · `0.0307 …/0003-idempotent-journal-entries.md › Consequences (1, 10)` |
| can a courier see the buyer address | `0.0320 balaio/adr/0009-shipments-and-live-tracking.md › Decision (3, 2)` · `0.0318 …/0009 › Context and problem (1, 5)` · `0.0318 balaio/adr/0010-courier-app.md (2, 4)` |

These are spot checks, not a benchmark. The eval suite (later stage) will measure retrieval on a
labelled question set.

### Agent walkthrough

With Vintém and Balaio up, create and pay an order as in Balaio's README (two packs of coffee,
R$ 49,80, card). Then, as the support operator (the token is a sandbox value):

```bash
A='Authorization: Bearer sandbox-operator-token'
CID=$(curl -s -X POST 127.0.0.1:8611/conversations -H "$A" | jq -r .id)
say() { jq -n --arg t "$1" '{text: $t}' | curl -s -X POST 127.0.0.1:8611/conversations/$CID/messages \
          -H "$A" -H 'Content-Type: application/json' -d @-; }
say "Where is order $ORDER?"
```

This is a recorded run with `qwen2.5:7b` on the host's Ollama (about 13 s per turn on an M-series Mac);
replies vary between runs:

| Operator | Tools called | Reply |
|---|---|---|
| Where is order `5bd7…2658`? | `track_order` | "The order … is confirmed and contains two items: Café moído para coado 250 g. The total amount is R$ 49,80. The payment was made by card and was successful. The order is currently ready for pickup in Curitiba, PR." |
| The buyer says one of the two packs arrived torn. Refund R$ 24,90 for it. | `propose_refund` (payment id taken from `track_order`, 2490) | "A proposta de devolução de R$ 24,90 foi criada com sucesso, mas ainda precisa ser confirmada pelo operador." |
| *(operator confirms, 3 requests at once)* | | all three answer `EXECUTED`; Vintém shows `refundedMinor: 2490`, one refund |
| Did the refund go through? | none | "Sim, a devolução foi processada com sucesso. O pagamento agora está parcialmente devolvido, com R$ 24,90 devolvidos." |
| Now refund R$ 30,00 more on the same payment. | `propose_refund` → error | "Só R$ 24,90 pode ser devolvido neste pagamento." (nothing stored) |
| How does Vintém retry webhooks that fail? | `search_docs` | "… Each failed request is retried up to 8 times … the merchant can manually retry it, which starts a new budget of 8 attempts …" |
| *(Vintém payments stopped)* What is the status of payment `1454…6133`? | `get_payment` → error | "Vintém is currently unavailable. Please try again in a moment." |

The proposal in the second row comes back in `actions`:

```json
{"id": "43bdfbe9-…", "status": "PENDING",
 "summary": "Refund R$ 24,90 of R$ 49,80 on card •••• 1111 payment 1454e78f-… (Balaio order 5bd7aa93-… payment 4f505fd5-…). R$ 24,90 stays refundable."}
```

```bash
curl -s -X POST 127.0.0.1:8611/actions/<id>/confirm -H "$A"   # or /reject
```

The 7B model sometimes answers in Portuguese to an English message and does not always cite the
document it used. `ASSIST_PROVIDER=claude` with `ANTHROPIC_API_KEY` set switches to Claude. The eval suite
(next stage) will put numbers on both.

| Agent endpoint | |
|---|---|
| `POST /conversations` | `201 {"id"}` |
| `GET /conversations/{id}` | Messages (user, assistant, tool, event) and the conversation's actions |
| `POST /conversations/{id}/messages` | `{"text"}`, 1–2000 characters → `{"reply", "toolCalls", "actions"}`. `503` when the chat model is down |
| `GET /actions/{id}` | One action |
| `POST /actions/{id}/confirm` | Runs the refund. Repeating it returns the same result. `409` when rejected, expired or failed; `503` with `Retry-After` when Vintém is unreachable |
| `POST /actions/{id}/reject` | Closes a pending action that was never sent to Vintém |

Every agent route except `/health` needs `Authorization: Bearer $OPERATOR_TOKEN`.

| Agent variable | Default |
|---|---|
| `ASSIST_PROVIDER` | `ollama` (or `claude`, with `ANTHROPIC_API_KEY`) |
| `CHAT_MODEL` / `CLAUDE_MODEL` | `qwen2.5:7b` / `claude-opus-5-5` |
| `VINTEM_URL`, `VINTEM_API_KEY` | `http://host.docker.internal:8411`, Balaio's sandbox merchant key |
| `BALAIO_ORDERS_URL`, `BALAIO_SHIPPING_URL` | `http://host.docker.internal:8421`, `:8422` |
| `OPERATOR_TOKEN` | `sandbox-operator-token` |
| `REFUND_LIMIT_MINOR` | `50000` (R$ 500,00) |
| `ACTION_TTL_S` | `600`: an untried proposal expires after 10 minutes |
| `MAX_TOOL_ROUNDS` | `6` |

### Re-index

```bash
curl -s -X POST 127.0.0.1:8610/ingest
# {"added":0,"updated":0,"unchanged":23,"removed":0,"chunksWritten":0}
```

To refresh the corpus from the product repositories (it reads `origin/main` with `git show`, so it
does not matter which branch the checkouts are on):

```bash
scripts/sync-corpus.sh ~/path/to/checkouts   # holds vintem/ and balaio/
curl -s -X POST 127.0.0.1:8610/ingest
```

### CLI

With the compose stack up (Postgres on `127.0.0.1:5610`) and Ollama on the host:

```bash
cd services/knowledge
export DATABASE_URL=postgresql://prosa:prosa@localhost:5610/prosa CORPUS_DIR=../../corpus
uv run prosa-knowledge ingest
uv run prosa-knowledge search "order saga compensation" --source balaio -k 3
```

| Variable | Default |
|---|---|
| `DATABASE_URL` | required |
| `OLLAMA_URL` | `http://localhost:11434` |
| `EMBED_MODEL` | `nomic-embed-text` (must return 768-dimension vectors) |
| `EMBED_TIMEOUT_S` | `30` (compose: 120 for `ingest`, 15 for the API) |
| `DB_POOL_TIMEOUT_S` | `5` |
| `CORPUS_DIR` | `../../corpus` |

## Tests

Each service has its own suite:

```bash
cd services/knowledge   # or services/agent
uv sync
uv run pytest            # starts pgvector/pgvector:pg16 with Testcontainers
uv run ruff check . && uv run ruff format --check . && uv run mypy src tests
```

The agent's tests use in-memory fakes of Vintém, Balaio, the knowledge service and the chat model.
They cover:

- eight concurrent confirms making one refund;
- a lost Vintém answer retried with the same key;
- a crash after the refund that does not let the action expire;
- every refund check;
- instructions planted in a payment description;
- the tool-round limit;
- a model failure storing nothing;
- both providers' wire formats.

`test_real_ollama_calls_get_payment_for_a_status_question` runs against a local `qwen2.5:7b` and skips
itself when it is not pulled.

The knowledge service's suite:

It uses a deterministic hashing embedder, so it needs Docker but no model.
`test_real_ollama_ranks_related_text_closer` runs against a local Ollama when `nomic-embed-text` is
pulled, and skips itself otherwise. Covered:

- concurrent migrations and concurrent ingests;
- reruns with no embedding calls;
- changed, removed and re-modelled documents;
- an embedder failure midway;
- stop-word and long chat-style queries;
- every error response.

## Decisions

See [`docs/adr/`](docs/adr/). A walkthrough in Portuguese for interview study is in
[`docs/how-it-works.pt-BR.md`](docs/how-it-works.pt-BR.md).

---

Built with AI under the direction and review of Heitor Schleder.
