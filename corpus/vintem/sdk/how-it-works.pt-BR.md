# Como funciona

Guia de estudo: o que cada parte faz, por que foi feita assim e o que perguntariam numa entrevista sobre ela.

## O que é este repositório

Dois clientes da API de pagamentos do vintem: um em TypeScript (`typescript/`) e um em Java
(`java/`). Os dois seguem o mesmo contrato, `openapi/vintem-payments.yaml`, escrito à mão a partir
dos controllers do serviço `payments`.

## O contrato (OpenAPI)

O arquivo foi escrito à mão lendo o código (controllers, records de request/response,
`PaymentException`). Ele descreve 21 operações, os schemas e, na seção `webhooks`, o evento que o
comerciante recebe.

Como os clientes ficam presos ao contrato:

- **TypeScript:** `openapi-typescript` gera `src/generated/schema.ts` só com tipos. Os tipos
  públicos (`Payment`, `CreateCardPayment`...) são apelidos desses tipos gerados. Se o contrato
  muda, o código que usa um campo removido deixa de compilar. O CI gera de novo e falha se o
  arquivo commitado estiver diferente.
- **Java:** os records são escritos à mão (ficam mais legíveis que código gerado). O
  `SpecConformanceTest` lê o YAML e compara, schema por schema, os nomes das propriedades com os
  componentes do record, e os valores dos enums com as constantes.

### Conferido contra o documento que o servidor publica

Hoje o payments publica `/v3/api-docs` (springdoc), e o vintem commita uma cópia em
`docs/openapi/payments.json`. O build do vintem falha se a cópia e o servidor divergem. Este
repositório guarda uma cópia dessa cópia em `openapi/upstream/`. O `npm run check:upstream`
compara o contrato escrito à mão com ela, e o CI falha em qualquer diferença.

A comparação é por estrutura, não por nome. `POST /payments/card` dos dois lados precisa ter:

- os mesmos parâmetros (lugar, nome, obrigatório e o schema de cada um);
- os mesmos códigos 2xx;
- no corpo, as mesmas propriedades, tipos e valores de enum.

Algumas regras e exceções:

- Um `int64` de dinheiro tem que continuar `int64`.
- No request, o contrato pode exigir mais campos que o servidor, nunca menos.
- O que fica de fora de propósito tem motivo escrito em `scripts/check-upstream.mjs`: a API do
  operador, três leituras que só o dashboard usa (`/merchant`, `/payments/summary`,
  `/payments/{id}/operations`) e o `payload` da entrega, que o springdoc documenta como string e o
  servidor manda como objeto.
- Uma exceção que não acontece mais faz o check falhar.

Por que não gerar os tipos direto do documento do servidor? Porque ele não marca campos
obrigatórios nas respostas: todo campo viraria opcional no TypeScript. Também não traz o evento de
webhook, os schemas têm o nome das classes do servidor (`PaymentResponse`) e os `operationId` são
numerados pelo springdoc (`list_4`). A ADR 0004
registra essa escolha.

Pergunta de entrevista: *por que não gerar tudo com openapi-generator?* Porque o código gerado
traz runtime próprio, estilo do gerador e não resolve o que importa aqui (chave de idempotência,
regra de retry). A ADR 0001 registra a troca.

## Uma chamada, do começo ao fim

`payments.createCard(...)` em qualquer um dos dois SDKs:

1. Se o chamador não passou `idempotencyKey`, o SDK gera um UUID v4. **Uma vez por chamada**, não
   por tentativa.
2. Monta a requisição: `Authorization: Bearer vk_test_...`, `Idempotency-Key`, corpo JSON.
3. Envia com timeout por tentativa (30 s por padrão).
4. Se a resposta é 2xx: devolve `{ data, replayed, idempotencyKey }`. `replayed` vem do header
   `Idempotent-Replayed: true`, que o servidor manda quando a mesma chave já tinha sido usada.
5. Se falhou, decide se pode tentar de novo (próxima seção). Se pode, espera e volta ao passo 3
   **com a mesma chave**.
6. Se não pode, lança `VintemApiError` (resposta HTTP com problem+json: `status`, `code`,
   `detail`) ou `VintemConnectionError` (rede, timeout).

## Por que a chave é gerada uma vez

Cenário: o SDK envia a autorização, o servidor grava o pagamento, a conexão cai antes da resposta.
O cliente não sabe se o pagamento existe.

- Com chave nova a cada tentativa, o retry cria **outro** pagamento. Cliente cobrado duas vezes.
- Com a mesma chave, o servidor reconhece o pedido e devolve a primeira resposta. Um pagamento só.

O teste `generates one idempotency key and reuses it on retry after a dropped connection` simula
exatamente isso: o servidor de teste derruba a primeira conexão depois de ler o corpo.

Limite: a chave só vive dentro de uma chamada. Se o processo morrer, o chamador precisa ter salvo a
chave (por exemplo, `order-1001-pay`) para usar de novo. Por isso o SDK devolve a chave.

## Quando o SDK tenta de novo

Só quando é seguro:

| Requisição | Tenta de novo? | Por quê |
|---|---|---|
| GET | sim | não muda nada |
| POST em `/payments...` (sempre tem chave) | sim | o servidor deduplica pela chave |
| outros POST (endpoint de webhook, API key, bloqueio de cartão) | não | o servidor não deduplica; criaria dois |
| DELETE | não | apagar um endpoint duas vezes dá 404 na segunda |

Condições de retry: erro de conexão/timeout, `503` (o ledger caiu; o servidor gravou a operação
como pendente e termina quando a mesma chave chega de novo) e `409 idempotency-in-progress`
(outra requisição com a mesma chave ainda está rodando).

Espera: o `Retry-After` do servidor se existir (máximo 10 s); senão 0,5 s, 1 s, 2 s... até 5 s,
com ±20 % de jitter para clientes diferentes não baterem juntos. Padrão de 2 retries (3 tentativas).

## Erros

O servidor responde erros em RFC 7807 (`application/problem+json`). O `type` termina num código
estável: `https://vintem.dev/problems/invalid-state` vira `code: "invalid-state"`. O chamador faz
`switch` no `code`, nunca no texto do `detail`.

Se um proxy devolver HTML (um 502, por exemplo), o SDK não quebra tentando ler JSON: o erro sai com
`code: "unknown"` e o começo do corpo no `detail`.

## Verificação de webhook

O vintem assina cada entrega no padrão Standard Webhooks:

```
assinatura = base64( HMAC-SHA256( chave, "<webhook-id>.<webhook-timestamp>.<corpo cru>" ) )
header: webhook-signature: v1,<assinatura>
chave = base64-decode da parte depois de "whsec_"
```

O verificador:

1. Lê os três headers (sem diferenciar maiúsculas). Falta algum → `missing-header`.
2. Confere o timestamp: no máximo 300 s de diferença para mais ou para menos. Isso limita replay de
   uma requisição capturada.
3. Calcula a assinatura esperada e compara com cada `v1,...` do header em **tempo constante**
   (`MessageDigest.isEqual` / comparação byte a byte sem sair cedo), para não vazar por tempo de
   resposta quantos bytes acertou.
4. Só depois faz o parse do JSON e devolve o evento.

Armadilha clássica: o framework faz parse do JSON antes. Se o código re-serializar
(`JSON.stringify(req.body)`), a ordem ou os espaços mudam e a assinatura não bate. Por isso a API
só aceita o corpo cru (string ou bytes). Express: `express.raw({ type: 'application/json' })`.
Spring: `@RequestBody String body`.

Os dois SDKs rodam os mesmos vetores de teste (`fixtures/webhook-vectors.json`), calculados com
Python e conferidos com `openssl` e com o próprio `WebhookSignature.verify` do vintem.

## Compatibilidade para frente

- Campo novo na resposta: ignorado (Java: `FAIL_ON_UNKNOWN_PROPERTIES = false`; TS: o objeto
  passa como veio).
- Status novo (ex.: `CHARGEBACK`): em Java vira `PaymentStatus.UNKNOWN` em vez de exceção; em TS
  chega como string.
- Tipo de evento novo: o `type` do evento é string nos dois SDKs, com constantes para os seis
  conhecidos.

## Perguntas que podem aparecer

- *Por que dinheiro é `long`/`number` em centavos?* Ponto flutuante não representa 0,10 exatamente.
  Em TS, `number` é seguro até 2^53; o maior valor aceito pela API (R$ 999.999.999,99 =
  99.999.999.999 centavos) cabe com folga.
- *E se o servidor e o contrato divergirem?* Os testes end-to-end (`scripts/e2e.sh`) sobem o vintem
  real e rodam o fluxo completo nos dois SDKs. O próximo passo é o serviço publicar o OpenAPI e o CI
  comparar com este arquivo (ADR 0001).
- *Por que o SDK Java não usa Spring?* Para servir a qualquer aplicação Java 21. Só depende do
  `HttpClient` do JDK e do Jackson.
