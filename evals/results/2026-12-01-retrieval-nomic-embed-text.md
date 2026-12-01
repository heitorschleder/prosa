# Retrieval: 54 questions, embeddings `nomic-embed-text`, top 4 passages

| Mode | hit@1 | hit@4 | recall@4 | MRR |
|---|---|---|---|---|
| vector | 80% | 96% | 65% | 0.87 |
| text | 65% | 98% | 72% | 0.79 |
| hybrid | 85% | 100% | 72% | 0.92 |

MRR by question type:

| Type | vector | text | hybrid |
|---|---|---|---|
| api (7) | 0.93 | 0.90 | 0.93 |
| guide (5) | 0.80 | 0.70 | 1.00 |
| howto (12) | 0.96 | 0.72 | 0.94 |
| identifier (12) | 0.82 | 0.85 | 0.92 |
| paraphrase (19) | 0.86 | 0.82 | 0.87 |
| portuguese (11) | 0.82 | 0.75 | 1.00 |
| sdk (5) | 0.60 | 0.40 | 0.87 |

No relevant passage in the top 4:

- vector: r49, r52
- text: r48
- hybrid: none
