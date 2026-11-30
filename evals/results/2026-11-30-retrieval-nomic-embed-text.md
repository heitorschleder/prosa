# Retrieval: 38 questions, embeddings `nomic-embed-text`, top 4 passages

| Mode | hit@1 | hit@4 | recall@4 | MRR |
|---|---|---|---|---|
| vector | 84% | 100% | 76% | 0.92 |
| text | 71% | 97% | 84% | 0.83 |
| hybrid | 89% | 100% | 86% | 0.94 |

MRR by question type:

| Type | vector | text | hybrid |
|---|---|---|---|
| howto (7) | 1.00 | 0.86 | 1.00 |
| identifier (9) | 0.93 | 0.94 | 0.94 |
| paraphrase (16) | 0.94 | 0.80 | 0.94 |
| portuguese (6) | 0.75 | 0.71 | 0.88 |

No relevant passage in the top 4:

- vector: none
- text: r38
- hybrid: none
