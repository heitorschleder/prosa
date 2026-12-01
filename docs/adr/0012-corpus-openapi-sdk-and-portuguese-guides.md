# 0012 - Corpus: the OpenAPI document, the SDK and the Portuguese guides

- Status: proposed
- Date: 2026-12-01

## Context and problem

The corpus had the READMEs and ADRs of Vintém and Balaio, all in English. Three kinds of documents that
an operator asks about were missing. Vintém's OpenAPI document (`docs/openapi/payments.json`, served by
payments and checked in CI, ADR 0016 there) lists every endpoint, header and status. The `vintem-sdk`
README covers webhook verification, retries and errors in the clients. Each repository's Portuguese study
guide (`docs/how-it-works.pt-BR.md`) explains the same designs in more depth. The full-text side of
search used the English configuration for everything, so a Portuguese passage was stemmed and
stop-listed as if it were English.

## Considered options

- OpenAPI: commit a hand-written markdown summary; render it to markdown in the sync script and commit
  the result; keep the JSON verbatim and render it when the corpus is loaded.
- Portuguese: one `simple` configuration for everything; detect the language of each chunk; take the
  language from the file name and give Portuguese chunks the `portuguese` configuration.
- The SDK: a third source `vintem-sdk`; the SDK under the `vintem` source.

## Decision

- **The OpenAPI JSON is kept verbatim and rendered on load** (`openapi.py`): a `##` section per tag, a
  `###` section per operation (summary, authentication, parameters, request body, responses and
  their headers) and one per schema (properties, types, enum values). The chunker then makes one
  passage per endpoint. A `$ref` is written as the schema's name and never expanded, so a cycle
  cannot recurse. The citation is the real file, `vintem/openapi/payments.json`. Any other JSON in a
  source directory fails the load, naming the file.
- **Language comes from the file name.** `*.pt-BR.md` is Portuguese, everything else English. Each chunk
  stores its `language`, and the generated `tsvector` uses `to_tsvector('portuguese', …)` or
  `to_tsvector('english', …)` (migration 0002). Search parses the question with both configurations and
  matches each chunk with the parse in its own language. A Portuguese question still reaches English
  chunks through the English parse (identifiers, shared words).
- **The SDK lives under `vintem/sdk/`**, so the agent's `product` filter (`vintem | balaio`) covers it.
  `corpus/manifest.json` records, per upstream repository, the commit, the target directory and the files.
- **Later level-1 headings start a part of the heading path.** Vintém's guide has one `#` per service.
  Before, every `#` reset the path to the title, and its four "Perguntas que costumam aparecer" sections
  shared one heading path. Migration 0002 clears the stored content hashes, so the next ingest re-chunks
  documents that did not change.
- The agent's citation filter and the eval's citation check accept `.json` paths as well as `.md`.

## Consequences

- Retrieval on 54 questions (16 new: 7 about the API, 5 about the SDK, 5 answered by the guides) gives
  hybrid MRR 0.92 and hit@4 100%. With every chunk forced to the English configuration, the 11
  Portuguese questions drop from MRR 1.00 to 0.89, and text-side recall from 52% to 33%.
- A bigger corpus has more passages competing for the top 4. On the original 38 questions, hybrid hit@1
  went from 89% to 84%, partly because of the refreshed READMEs and the 11 ADRs added upstream since the
  last sync.
- A long guide section can take all four passages for a Portuguese question, so recall@4 on those is
  40% while hit@1 is 100%. A per-document cap in the top k would trade some of that back. It is not done.
- The OpenAPI passages are short and structured, and Vintém's README walkthrough outranks them on
  paraphrased questions: the document is in the top 4 for 3 of the 7 API questions. Rendering
  endpoints as prose, or a per-document cap, are the next things to measure.
- No `unaccent`: "operacao" without accents does not match "operação". The vector side covers most of it.
