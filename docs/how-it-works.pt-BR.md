# Como funciona

Guia de estudo: o que cada parte faz, por que foi feita assim e o que perguntariam numa entrevista sobre ela.

## Visão geral

O Prosa é o assistente de atendimento do portfólio. Esta primeira etapa é o **serviço de conhecimento**,
a parte "R" de um RAG (retrieval-augmented generation). Ele lê a documentação do Vintém e do Balaio,
quebra os textos em trechos, transforma cada trecho em vetor e guarda tudo no Postgres. Quando chega uma
pergunta, devolve os trechos mais prováveis de conter a resposta, com a origem de cada um. Quem gera a
resposta em texto é o agente, numa etapa seguinte.

```
corpus/*.md → chunking → embeddings (Ollama) → Postgres (pgvector + tsvector) → busca híbrida → top k
```

Código em `services/knowledge/src/prosa_knowledge/`:

| Arquivo | Papel |
|---|---|
| `chunking.py` | Quebra o markdown em trechos por seção |
| `embeddings.py` | Chama o Ollama (`/api/embed`) e trata as falhas |
| `corpus.py` | Lê `corpus/<fonte>/**/*.md` |
| `ingest.py` | Indexação incremental |
| `search.py` | Busca híbrida com RRF |
| `api.py`, `cli.py` | HTTP (FastAPI) e linha de comando |
| `db.py` + `migrations/` | Conexão e migrações em SQL puro |

## 1. Chunking

**O que faz.** Cada seção do markdown (`##` a `####`) vira um trecho. A seção carrega o caminho de
títulos, como `Vintém > Run locally > Payments walkthrough > Webhooks`. Uma seção com mais de 1500
caracteres é quebrada entre parágrafos. Um bloco de código (```` ``` ````) nunca é cortado, mesmo que
sozinho passe do limite. Um `#` dentro de um bloco de código é comentário de shell, não título, então o
parser acompanha se está dentro ou fora de um bloco.

**Por quê.** As respostas moram em seções ("Decision", "Consequences"). Se a janela tiver tamanho fixo,
o corte cai no meio de um comando ou de um JSON e perde a informação de qual seção o trecho veio. O
caminho de títulos entra no texto que vira vetor. Assim, uma seção curta como "Consequences" ainda "sabe"
de que ADR ela é.

**Pergunta de entrevista:** *"Como você escolheu o tamanho do chunk?"* Trechos pequenos dão precisão,
mas perdem contexto; trechos grandes fazem o contrário e diluem o vetor. 1500 caracteres (umas 350
palavras) cabem numa seção típica de ADR. A escolha certa se mede com evals: é a etapa A4.

## 2. Embeddings

**O que faz.** Chama o Ollama local com o `nomic-embed-text` (vetores de 768 dimensões) em lotes de 32
textos. O modelo foi treinado com prefixos de tarefa: documentos vão com `search_document: ` e perguntas
com `search_query: `. Sem os prefixos, a qualidade cai.

**Falhas.** Ollama fora do ar, timeout, modelo não baixado (404) ou um vetor com tamanho diferente de 768
viram `EmbeddingUnavailable`, com uma mensagem que diz o que fazer (por exemplo, "run
`ollama pull nomic-embed-text`"). A API responde com 503 em `application/problem+json`, nunca 500.

**Por que sempre Ollama.** O Claude não tem endpoint de embeddings. Mesmo quando a geração usar o Claude
(`ASSIST_PROVIDER=claude`), os vetores continuam locais e de graça.

## 3. Indexação incremental

**O que faz.** Cada documento guarda o hash SHA-256 do conteúdo e o nome do modelo que gerou os vetores.
Na reindexação:

- hash e modelo iguais → pula, sem chamar o modelo;
- hash diferente, ou outro modelo → refaz os trechos daquele documento;
- documento que saiu do corpus → apaga, inclusive uma fonte inteira que foi removida;
- corpus vazio (diretório errado, volume não montado) → recusa, para não apagar o índice inteiro.

**Concorrência.** No compose, o container `ingest` e um `POST /ingest` podem rodar ao mesmo tempo. Um
`pg_advisory_lock` de sessão faz um esperar o outro. O segundo lê o estado só depois de pegar o lock,
então encontra tudo "unchanged". Há um teste com duas threads e outro que confirma que o lock fica preso
enquanto a primeira execução está no meio.

**Atomicidade.** O vetor é gerado **antes** de abrir a transação, para que uma chamada lenta ao modelo
não segure locks no banco. Cada documento é gravado na sua própria transação (upsert do documento, apaga
os trechos antigos, insere os novos). Se o Ollama cair no meio, os documentos já gravados ficam, e a
próxima execução continua de onde parou.

**Pergunta de entrevista:** *"E se dois deploys rodarem a ingestão juntos?"* O advisory lock serializa as
execuções. Mesmo sem ele, o `UNIQUE (source, path)` com `ON CONFLICT` evitaria duplicatas, mas as duas
execuções gastariam chamadas de embedding à toa.

## 4. Busca híbrida

**Dois lados, uma query SQL:**

- **Vetorial:** distância de cosseno com índice HNSW. Acha paráfrases: "devolver o dinheiro" encontra
  "refund".
- **Texto:** `tsvector` em inglês com índice GIN, ranqueado por `ts_rank_cd`. Acha identificadores exatos
  como `idempotency-conflict` e `PARTIALLY_REFUNDED`, que o vetor "borra".

A query de texto é o **OU** das palavras. Começamos com `websearch_to_tsquery`, que exige todas as
palavras (E). No teste com o stack real, uma pergunta como "what happens when I reuse an idempotency key
with a different body" não casava com nenhum trecho, e o lado de texto ficava vazio. Com OU, o
`ts_rank_cd` continua pondo na frente quem casa mais termos e mais próximos.

**Fusão (RRF).** Cada lado devolve até `max(4k, 20)` candidatos. A nota de um trecho é a soma de
`1 / (60 + posição)` nos lados em que ele aparece. O RRF usa só a posição, então não é preciso
normalizar notas de escalas diferentes (distância de cosseno vs. `ts_rank_cd`). Um trecho que aparece em
1º nos dois lados tem nota `2/61 ≈ 0,0328`. Cada resultado mostra `vectorRank` e `textRank`, para você
ver por que ele ficou naquela posição.

**Casos de borda.** Uma pergunta só com stopwords ("the") ou só com pontuação gera um `tsquery` vazio. O
lado de texto não devolve nada, e o lado vetorial responde sozinho. Com filtro por `source`, o
`hnsw.iterative_scan = relaxed_order` (pgvector 0.8) continua varrendo o grafo para o filtro não deixar o
resultado com menos de `k` itens.

**Pergunta de entrevista:** *"Por que não só vetor?"* Embeddings são ruins com códigos e nomes exatos,
e suporte técnico é cheio deles. *"Por que não um reranker?"* Ele aumenta a latência e ainda não
sabemos se vale a pena; a suíte de evals (A4) vai dizer.

## 5. API e operação

- `GET /search?q=&k=&source=`: `q` de 1 a 500 caracteres, `k` de 1 a 20, `source` precisa existir.
  Qualquer erro de validação volta como 422 em problem+json.
- `POST /ingest`: reindexa e devolve as contagens.
- `GET /health`: testa o banco.
- A busca gera o vetor da pergunta **antes** de pegar uma conexão do pool. Se o Ollama ficar lento, as
  conexões não ficam presas esperando por ele. Pool esgotado ou banco fora do ar viram 503 em
  problem+json, e o pool testa a conexão antes de entregá-la, então um restart do Postgres não gera 500.
- As migrações rodam no start da API e da CLI, sob um advisory lock de transação. É um runner de umas
  40 linhas no lugar do Alembic, porque não há ORM (ADR 0002).
- Portas publicadas só em `127.0.0.1`.

## 6. Testes

- Postgres real (`pgvector/pgvector:pg16`) via Testcontainers.
- Um embedder falso e determinístico (`tests/fakes.py`): saco de palavras com hash em 768 dimensões.
  Textos com palavras em comum apontam na mesma direção. Ele também simula falhas a partir da N-ésima
  chamada.
- Um teste com o Ollama de verdade roda localmente se o modelo estiver baixado, e se pula no CI.
