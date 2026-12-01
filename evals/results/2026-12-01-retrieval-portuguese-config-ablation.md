# Retrieval: what the Portuguese text-search config buys (2026-12-01)

Same corpus, same 54 questions, same query vectors, `nomic-embed-text`, top 4. "English only" sets
every chunk's `language` to `english` (so the tsvector is built with the English config), runs the
suite, and sets it back. Original 38 = r01–r38, with r33–r38 also labelled with the guide that answers them.

| Run | Mode | hit@1 | hit@4 | recall@4 | MRR |
|---|---|---|---|---|---|
| 54 questions, per-language config | hybrid | 85% | 100% | 72% | 0.92 |
| 54 questions, English only | hybrid | 81% | 100% | 72% | 0.90 |
| 11 Portuguese, per-language config | text | 55% | 100% | 52% | 0.75 |
| 11 Portuguese, English only | text | 55% | 91% | 33% | 0.67 |
| 11 Portuguese, per-language config | hybrid | 100% | 100% | 40% | 1.00 |
| 11 Portuguese, English only | hybrid | 82% | 100% | 37% | 0.89 |
| original 38, new corpus | vector | 84% | 100% | 68% | 0.90 |
| original 38, new corpus | text | 68% | 100% | 82% | 0.82 |
| original 38, new corpus | hybrid | 84% | 100% | 80% | 0.92 |

## Also tried: `ts_rank_cd` length normalisation (not adopted)

Hybrid over the 54 questions, by `ts_rank_cd` normalisation flag: 0 (current) MRR 0.923, hit@1 85%;
1 (÷ 1 + log length) 0.941, 89%; 2 0.897; 4 0.838; 8 0.889; 16 0.932. Flag 1 is about two questions
better, within the noise of a 54-question set, and the API questions' MRR (0.93) did not move.
