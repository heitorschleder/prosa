# Como funciona o Vintém (guia de estudo)

Este guia explica o Vintém para quem vai defender o projeto numa entrevista: o ledger, os
pagamentos, os webhooks, a observabilidade, o painel do lojista e a conta digital. A versão curta em
inglês, para recrutador, é o [case study](case-study.md).

## Mapa

| Parte | Pasta | Seção deste guia | ADRs |
|---|---|---|---|
| Ledger de partidas dobradas | `services/ledger` | Partidas dobradas, POST /journal-entries | 0002, 0003 |
| Pagamentos (cartão e Pix) | `services/payments` | Pagamentos | 0004, 0005 |
| Lojistas, webhooks, antifraude | `services/payments` | Lojistas, API keys, webhooks e antifraude | 0006, 0007, 0008 |
| Traces, métricas, teste de carga | `infra/`, `load/` | Observabilidade e teste de carga | 0009 |
| Painel do lojista | `apps/dashboard` | Painel do lojista | 0010 |
| Conta digital (backend e app) | `services/wallet`, `apps/mobile` | Conta digital | 0011 |
| BR Code (Pix copia e cola) | `libs/pix` | Pagamentos, Copia e cola | |

## Roteiro de 5 minutos

Para apresentar o projeto numa entrevista, nesta ordem:

1. **O problema (30 s).** Num sistema de pagamento, o dinheiro se move uma vez só, o saldo não fica
   negativo por condição de corrida, e nada se perde quando uma dependência cai.
2. **O ledger (1 min).** Partidas dobradas, saldo guardado na conta, contas travadas em ordem de id.
   Mostrar o `ConcurrencyTest.parallelDebitsNeverOverdraw` e dizer que ele quebra sem o `FOR UPDATE`.
3. **Um pagamento que atravessa dois bancos (1 min 30 s).** Operação `PENDING` antes, ledger com a
   chave `payments:<id da operação>`, resposta guardada. Ledger fora: 503, e o retry ou o resumer
   termina uma vez só. Depois o outbox, o Kafka e os webhooks com retry.
4. **O que o teste de carga mostrou (1 min).** O relay preso em ~200 eventos/s, o full scan sem
   índice, e a conta quente como limite que sobrou.
5. **O que a revisão pegou (1 min).** O `SELECT … FOR UPDATE` que não travava nada no login (seção
   Sessão). É a melhor história: o código parecia certo e só requisições em paralelo num CPF novo mostraram.

Se perguntarem do front: o painel é BFF e a API key nunca chega no navegador; o app guarda o token
só na memória.

## Partidas dobradas em uma página

Todo movimento de dinheiro é um **lançamento** (`journal_entry`) com duas ou mais **partidas**
(`posting`). Cada partida é um débito ou um crédito numa conta. Num lançamento válido, a soma dos
débitos é igual à soma dos créditos em cada moeda. Por isso o ledger inteiro sempre fecha em zero,
e o `LedgerInvariantTest` confere isso no fim da suíte.

Cada tipo de conta tem um lado natural, que é o lado que aumenta o saldo:

| Tipo | Lado natural | Exemplo no Vintém |
|---|---|---|
| ASSET (ativo) | débito | `sandbox:cash`, o dinheiro no banco liquidante |
| LIABILITY (passivo) | crédito | carteira do cliente: é dinheiro que devemos a ele |
| EQUITY | crédito | capital |
| REVENUE (receita) | crédito | tarifas cobradas |
| EXPENSE (despesa) | débito | custo de processamento |

Exemplo: um depósito de R$ 1.500,00 na carteira da Ana é débito de 150000 em `sandbox:cash` (o
ativo cresce) e crédito de 150000 na carteira (o passivo cresce). Uma transferência Ana para Bruno é
débito na carteira da Ana (o passivo diminui) e crédito na do Bruno.

Valores são sempre `long` em centavos mais o código ISO da moeda. Nada de `double`.

## O que acontece num POST /journal-entries

Tudo numa transação só (`PostingService.post`):

1. Valida o formato: pelo menos duas partidas, valores positivos, débito igual a crédito por moeda
   (`EntryValidator`).
2. Tenta gravar o lançamento com a `Idempotency-Key`. Se a chave já existe, devolve o lançamento
   original (mesmo corpo) ou 409 (corpo diferente). Detalhes na ADR 0003.
3. Trava as contas envolvidas com `SELECT ... FOR UPDATE`, sempre em ordem de id.
4. Confere a moeda de cada partida contra a moeda da conta.
5. Calcula o saldo de cada partida e grava `balance_after_minor` (vira o extrato).
6. Confere o saldo final de cada conta que não pode ficar negativa.
7. Atualiza o saldo nas contas. Se qualquer passo falhar, tudo volta atrás, inclusive a chave.

## Perguntas que costumam aparecer

**Por que guardar o saldo na conta em vez de somar as partidas?** Leitura de saldo vira uma busca
por chave primária. O custo é serializar escritas na mesma conta (ADR 0002).

**Por que travar em ordem de id?** Se A para B trava A e depois B, e B para A trava B e depois A,
as duas transações podem esperar uma pela outra para sempre (deadlock). Com ordem fixa, as duas
tentam travar A primeiro, e uma espera a outra terminar.

**Por que não lock otimista?** Funciona, mas numa conta muito disputada a maioria das tentativas
falha e precisa repetir. Com `FOR UPDATE` as requisições fazem fila no banco.

**E se duas requisições com a mesma chave chegarem juntas?** O índice único faz a segunda esperar a
primeira terminar. Se a primeira gravou, a segunda devolve o mesmo lançamento. O
`ConcurrencyTest.sameKeyInParallelPostsOnce` dispara 10 threads com a mesma chave.

**Como provar que o saldo nunca fica negativo?** `ConcurrencyTest.parallelDebitsNeverOverdraw`:
saldo de 100, 20 débitos de 10 em paralelo, exatamente 10 passam. Se tirar o `FOR UPDATE` do
`AccountRepository.lockAll`, o teste quebra.

**Como corrigir um lançamento errado?** Lançamentos são imutáveis. A correção é um novo lançamento
no sentido contrário (estorno), e o histórico mostra as duas coisas.

# Pagamentos (`services/payments`)

O serviço de pagamentos cuida de Pix e cartão no sandbox. Ele tem banco próprio e nunca mexe em
saldo: quem guarda dinheiro é o ledger. Pagamentos só pede lançamentos ao ledger por HTTP.

## Estados

- Cartão: `AUTHORIZED` (autorizado, nada de dinheiro mexeu ainda) → `CAPTURED` (capturado, o lojista
  recebe) → `PARTIALLY_REFUNDED` / `REFUNDED`. Uma autorização também pode ser cancelada (`VOIDED`).
  Cartão recusado fica `DECLINED`.
- Pix: `PENDING` (cobrança criada, com o "copia e cola") → `PAID` → estornos. Passou da validade sem
  pagamento, aparece como `EXPIRED` (calculado na leitura, nada é gravado).

## Por que existe a tabela `payment_operation`

Capturar um cartão precisa mudar o pagamento (banco de pagamentos) e lançar no ledger (outro banco).
Não dá para ter uma transação só nos dois. A solução é gravar a intenção antes:

1. Transação 1: trava o pagamento, confere estado e valor, grava a operação como `PENDING`.
2. Chama o ledger com a chave `payments:<id da operação>`.
3. Transação 2: marca a operação `SUCCEEDED`, atualiza o pagamento, grava o evento no outbox e a
   resposta da `Idempotency-Key`.

Se o ledger cair no passo 2, a operação fica `PENDING` e o cliente recebe 503. Quando o cliente
repete com a mesma `Idempotency-Key`, o serviço retoma a mesma operação. Se ninguém repetir, o
`PendingOperationResumer` retoma sozinho depois de 10 segundos. Como a chave no ledger é o id da
operação, mesmo que a primeira chamada tenha chegado lá, o dinheiro mexe uma vez só.

## Duas camadas de idempotência

- Na borda (`idempotency_record`): guarda a resposta de cada `Idempotency-Key`. Repetição devolve a
  mesma resposta com `Idempotent-Replayed: true`. Mesma chave com outro corpo dá 409.
- No ledger (`journal_entry.idempotency_key`): a última barreira. Mesmo que pagamentos chame duas
  vezes, o lançamento é um só.

## Estornos em paralelo

Dez estornos de 30 chegando juntos num pagamento capturado de 100: cada um trava a linha do
pagamento, então eles entram em fila. O valor disponível desconta os estornos ainda `PENDING`, e é
isso que impede passar de 100 mesmo com o ledger lento. `LedgerOutageTest.pendingRefundsReserveTheirAmount`
prova: com o ledger fora, três estornos de 30 ficam pendentes e o quarto já é recusado.

## Outbox

Toda mudança de estado grava uma linha em `outbox_message` na mesma transação (`PaymentEvents.append`).
O relay lê as
linhas não publicadas em ordem, manda para o Kafka (chave = id do pagamento, para manter a ordem por
pagamento) e marca como publicadas. Kafka fora do ar: as linhas ficam esperando, com `attempts` e
`last_error`, e saem na ordem quando ele volta. A entrega é "pelo menos uma vez", então quem consome
deduplica pelo header `event-id` (ADR 0005).

Desde o S1c, o relay, a tabela e as métricas vêm do `spring-outbox-idempotency-starter`, copiado em
`libs/reliability` (ADR 0015). O payments só monta o evento. Por que copiar o código e não usar como
dependência: o starter não é publicado e o repositório dele é privado, então o CI não conseguiria
baixá-lo sem um segredo. A migração `V9` renomeia a tabela antiga em vez de criar outra, para os eventos
que ainda não saíram continuarem na fila com o mesmo `event-id`. A idempotência continua sendo a do
payments: uma operação pode terminar minutos depois, num job, e o starter não cobre esse caso.

## Perguntas que costumam aparecer

**Por que não guardar o número do cartão?** Não precisa, e guardar exigiria PCI DSS. O pagamento
guarda só os quatro últimos dígitos. Nem a impressão digital da `Idempotency-Key` usa o número
inteiro: SHA-256 de um número de cartão dá para quebrar por força bruta.

**O que é o "copia e cola" do Pix?** Um BR Code: campos no formato EMV (id, tamanho, valor), com a
chave do recebedor, o valor, o nome, a cidade e o txid, terminando com um CRC16. `BrCode.payload`
monta e o `BrCodeTest` confere o CRC com o valor de referência do algoritmo.

**Por que o teste sobe o ledger de verdade?** Com um mock, um erro de contrato (campo com outro nome,
status diferente) passaria. O `PaymentsTestBase` sobe o `LedgerApplication` na mesma JVM, com
Postgres e Kafka em containers.

## Documento OpenAPI

O payments gera a descrição da própria API a partir dos controllers (springdoc) e a serve em
`GET /v3/api-docs`, sem API key. Uma cópia fica versionada em `docs/openapi/payments.json`; é ela que
o SDK e o Prosa leem.

- **Por que gerar e não escrever à mão?** Um arquivo escrito à mão fica velho sem ninguém notar. Aqui
  o `OpenApiDriftTest` roda no `./gradlew build`: se o código mudou e a cópia não, o build quebra e
  diz quais caminhos (JSON Pointer) diferem e qual comando rodar (`./gradlew
  :services:payments:updateOpenApi`).
- **Onde precisou de anotação:** os POSTs que movem dinheiro devolvem o JSON guardado como `String`
  (para o replay da chave de idempotência ser idêntico à primeira resposta). O springdoc veria só
  "string"; o `@ApiResponse` diz que o corpo é um `PaymentResponse`.
- **Por que o documento é estável:** a URL do servidor é fixa (`http://localhost:8411`), não a porta
  aleatória do teste, e as chaves e tags saem ordenadas. Detalhes na ADR 0016.

# Lojistas, API keys, webhooks e antifraude (P3)

## Lojista e API key

Cada lojista (`merchant`) tem uma conta no ledger (passivo em BRL) e uma ou mais API keys. A chave
tem o formato `vk_test_` + 32 caracteres aleatórios. O banco guarda só o SHA-256 da chave e os quatro
últimos caracteres (para o lojista reconhecer qual é qual). A chave aparece uma vez, na criação.

O `ApiKeyAuthFilter` lê `Authorization: Bearer ...`, calcula o hash e procura o lojista. Sem chave
válida a resposta é 401. Com chave válida, o lojista vai para um atributo da requisição e os
controllers recebem ele como parâmetro. Daí em diante tudo filtra por `merchant_id`.

**Por que SHA-256 e não bcrypt?** bcrypt é lento de propósito para proteger senha fraca escolhida por
gente. A chave tem uns 190 bits aleatórios: ninguém quebra isso por força bruta, e um hash lento só
deixaria toda requisição mais lenta (ADR 0006).

**Por que 404 e não 403 no pagamento de outro lojista?** Com 403 o atacante descobre que o id existe.
Com 404 ele não aprende nada.

**Por que a `Idempotency-Key` passou a ser por lojista?** Antes ela era global. Se dois lojistas
usassem a mesma chave (`pedido-1`, por exemplo), o segundo recebia a resposta guardada do primeiro,
com os dados do pagamento de outra loja. Agora a chave primária é `(merchant_id, key)`. O
`TenantIsolationTest` prova.

## Webhooks

O caminho de um evento até a loja:

1. A mudança de estado grava o evento no outbox (igual ao P2).
2. O relay publica no Kafka.
3. O `WebhookEventListener` consome o tópico, como qualquer outro consumidor, e o `WebhookFanout`
   grava uma linha em `webhook_delivery` para cada endpoint ativo do lojista. A restrição
   `UNIQUE (endpoint_id, event_id)` faz o mesmo evento entregue duas vezes pelo Kafka virar uma
   entrega só.
4. O `WebhookDispatcher` roda a cada segundo, pega as entregas vencidas e faz o POST assinado.

**Por que não chamar o endpoint da loja dentro da requisição de pagamento?** Porque aí o pagamento
fica tão lento e instável quanto o pior servidor de lojista. Separando, a loja pode ficar fora do ar
por horas e nenhum pagamento sente.

**Como dois dispatchers não mandam a mesma entrega?** Ao pegar as entregas, um único `UPDATE` com
`FOR UPDATE SKIP LOCKED` soma a tentativa e empurra `next_attempt_at` 30 segundos para frente (um
"lease"). O outro dispatcher pula essas linhas. A chamada HTTP acontece fora da transação, então
nenhuma trava fica presa esperando a loja responder. Se o processo morrer no meio, o lease vence e a
entrega sai de novo: é "pelo menos uma vez", e a loja deduplica pelo `webhook-id`.

**Ordem de entrega:** o dispatcher pega as entregas vencidas da mais antiga para a mais nova
(`next_attempt_at`, depois `created_at`). Num lote, a loja recebe `payment.authorized` antes de
`payment.captured` (`WebhookDispatchTest.aBatchIsSentOldestFirst`). Entre lotes não há garantia:
um retry ou dois dispatchers podem inverter a ordem. Por isso a loja deve olhar `payment.status` e
`payment.updatedAt`, não a ordem de chegada (ADR 0007).

**Backoff:** a espera dobra a cada falha, começando em 15 s, com teto de 1 h, e varia ±20% (jitter)
para mil entregas que falharam juntas não voltarem todas no mesmo segundo. Depois de 8 tentativas
(uns 32 minutos) a entrega vira `FAILED`, e o lojista pode mandar de novo pelo
`POST /webhook-deliveries/{id}/retry`.

**Assinatura:** segue o padrão aberto Standard Webhooks. HMAC-SHA256 de `id.timestamp.corpo` com o
segredo `whsec_...` do endpoint. A loja recalcula e compara. O timestamp entra na assinatura para
ninguém reaproveitar uma requisição antiga capturada (replay): a loja recusa timestamps com mais de
5 minutos. O `WebhookSignatureTest` usa o vetor de referência da especificação.

**SSRF:** se o lojista cadastra `http://169.254.169.254/...` ou `http://localhost:5432`, o servidor
faria requisições para dentro da própria rede. O sandbox aceita endereços privados de propósito (a
demo usa um receptor na máquina do desenvolvedor). Em produção seria preciso resolver o DNS e
recusar faixas privadas na hora do envio (ADR 0007).

## Antifraude

Antes de chamar o processador sandbox, o `RiskEngine` roda quatro regras e soma os pontos:

| Regra | Dispara quando | Pontos |
|---|---|---|
| `high_amount` | valor ≥ R$ 5.000,00 | 40 |
| `card_velocity` | 5 ou mais pagamentos com o cartão nos últimos 10 minutos, em qualquer loja | 60 |
| `repeated_declines` | 3 ou mais recusas do processador para o cartão na última hora | 100 |
| `blocked_card` | o lojista bloqueou o cartão | 100 |

Com 100 pontos ou mais o pagamento fica `DECLINED` com `risk_declined` e o processador nem é chamado.
A resposta mostra a pontuação e as regras que dispararam.

**Como saber que é o mesmo cartão sem guardar o número?** `card_fingerprint` = HMAC-SHA256 do número
com uma chave do servidor. Um SHA-256 puro não serve: só existem uns bilhões de números de cartão
com um prefixo conhecido, dá para testar todos. Com a chave secreta, não dá.

**Por que a recusa por risco não conta como recusa?** Senão o bloqueio de `repeated_declines` se
renovaria sozinho a cada tentativa e nunca acabaria. Assim ele vence uma hora depois da última
recusa do processador. O `CardRiskApiTest` avança o relógio 61 minutos e confere.

**Por que só cartão?** A cobrança Pix é criada pelo próprio lojista e paga pelo banco do pagador,
que faz as verificações dele. No momento da cobrança não existe dado do pagador para avaliar
(ADR 0008).

**Limitação conhecida:** duas tentativas no mesmo instante podem as duas ver a contagem um abaixo do
limite de velocidade. Para uma pontuação isso é aceitável; um limite rígido precisaria de trava.

# Observabilidade e teste de carga (P4)

## Três perguntas, três ferramentas

- **Está lento ou falhando?** Métricas no Prometheus, vistas no painel *Vintém payments* do Grafana
  (<http://localhost:3410>). Latência p95/p99 por rota, erros, pagamentos por status, fila do outbox.
  A latência do ledger aparece duas vezes: *Ledger calls from payments* é a medição do cliente HTTP
  do payments (a ida e volta inteira) e *Ledger server time* é a medição do próprio ledger, que começa
  quando uma thread do ledger pega a requisição. A diferença entre os dois é tempo gasto fora do
  tratamento da requisição: rede, abertura de conexão ou fila esperando uma thread livre no ledger.
- **Onde foi o tempo desta requisição?** Trace no Tempo. Cada etapa vira um *span* com início e fim;
  os spans de uma requisição formam um trace com o mesmo `traceId`.
- **O que aconteceu exatamente?** Logs (`docker compose logs payments`). Cada linha traz o `traceId`,
  então dá para ir do log para o trace.

## Como o trace atravessa serviços

O Spring (Micrometer Observation + ponte OpenTelemetry) cria um span para cada requisição HTTP
recebida e para cada chamada HTTP feita. Na chamada ao ledger ele manda o cabeçalho W3C
`traceparent` (`00-<traceId>-<spanId>-01`); o ledger lê o cabeçalho e continua o mesmo trace. No
Kafka é igual: o produtor grava `traceparent` no cabeçalho da mensagem e o consumidor continua.

## O salto do outbox

O problema: o evento é gravado na tabela `outbox_message` dentro da transação do pagamento e só é
publicado depois, por outra thread (o relay). Nada liga as duas pontas, porque o contexto de trace
vive na thread da requisição.

A solução: o `Outbox.append` do starter grava o `traceparent` atual na coluna `trace_parent`. O relay
abre um span `outbox.publish` com esse pai e publica dentro dele. O span do produtor Kafka e o
cabeçalho da mensagem vêm dele, e o consumidor de webhooks continua o trace. Resultado: um trace
com requisição → ledger → outbox → Kafka → consumidor. O `OutboxTracingTest` confere isso com um
exportador de spans em memória.

O envio do webhook fica num trace próprio (`webhook.send`): pode acontecer horas depois, em várias
tentativas. O span leva o id do evento para cruzar os dois. A URL não vai no span porque o lojista
pode pôr um token nela.

## Métricas que valem a pena olhar

- `vintem_payments_total{method,status,reason}`: contado no `afterCommit`. Se a transação faz
  rollback, não conta; um replay de idempotency key nem chega ali. O `PaymentMetricsTest` cobre os
  dois casos.
- `reliability_outbox_pending` e `reliability_outbox_oldest_age_seconds`: se sobem e não descem, o Kafka está
  fora ou o relay não dá conta. A API continua rápida nesse caso, por isso precisa de métrica própria.
- Histogramas de latência com *exemplars*: cada bucket guarda o `trace_id` de uma requisição de
  exemplo. No Grafana, clicar no ponto abre o trace.

Labels são conjuntos pequenos e fixos (método, status, motivo, regra). Nunca id de pagamento ou URL:
cada valor diferente vira uma série nova no Prometheus.

## O que o teste de carga encontrou

Detalhes em `docs/load-test.md`. Resumo para explicar numa entrevista:

1. **O relay do outbox tinha teto de ~200 eventos/s** (um lote de 100 a cada 500 ms). Com 300
   iterações/s a API seguia rápida, mas a fila chegou a 84 mil eventos e os webhooks atrasaram quase
   4 minutos. Só a métrica do outbox mostrava. Correção: continuar publicando enquanto o lote vem cheio.
2. **Cada captura fazia full scan na tabela de idempotência.** `completeOperation` busca por
   `operation_id`, que não tinha índice. O Postgres foi a 700 % de CPU e o throughput caía a cada
   rodada, porque a tabela crescia. Aumentar o pool de conexões piorou (mais scans ao mesmo tempo).
   Diagnóstico com `pg_stat_user_tables` (`seq_scan`, `seq_tup_read`); correção com um índice
   parcial e um teste que roda `EXPLAIN` com `enable_seqscan = off`.
3. **O limite atual é a trava de linha no ledger.** Perto de 600 iterações/s, toda captura credita a
   mesma carteira e debita a mesma conta de compensação; o ledger trava essas linhas (ADR 0002), então
   as transações fazem fila. CPU sobrando, conexões esperando em `Lock: tuple`. É o problema de
   "conta quente". Saídas conhecidas: dividir a conta de compensação em várias, ou lançar em lote.

# Painel do lojista (`apps/dashboard`, P5)

O painel é um app Next.js (App Router) em TypeScript. Ele tem quatro telas: pagamentos (lista e
detalhe, com captura, cancelamento e estorno), API keys, webhooks (endpoints e log de entregas) e
login.

## Onde a API key fica

O lojista entra colando uma API key. O servidor do painel confere a chave com `GET /merchant` e
guarda ela num cookie `httpOnly` e `SameSite=Strict` (`vintem_session`). Toda chamada ao serviço de
pagamentos sai do servidor do painel: as páginas são server components e cada botão é uma server
action. O navegador recebe HTML e o resultado das ações. A chave nunca chega no JavaScript da
página (ADR 0010).

**Por que não um SPA chamando a API direto?** A chave move dinheiro. No navegador, qualquer script
injetado na página consegue ler ela. Ainda precisaria de CORS no serviço de pagamentos.

**Por que login com API key e não usuário e senha?** É um atalho de sandbox. Em produção o painel
teria usuários com papéis, e ele chamaria a API com uma credencial limitada a esse usuário. O ADR
registra isso como consequência.

**O que acontece quando a chave é revogada?** A próxima chamada volta 401. Uma página não pode apagar
cookie enquanto renderiza, então ela redireciona para `/session/end`, um route handler que apaga o
cookie e abre o login com o motivo. Se o lojista revoga a própria chave da sessão pela tela de API
keys, a ação já encerra a sessão. Para saber qual chave é a da sessão, o `GET /merchant` devolve o
`apiKeyId` da chave usada na requisição.

## Clique duplo no estorno

Cada formulário de pagamento (capturar, cancelar, estornar) leva uma `Idempotency-Key` gerada quando
a página é renderizada, num campo escondido. Dois cliques, ou o mesmo POST reenviado, mandam a mesma
chave, e a API de pagamentos aplica a operação uma vez. Recarregar a página gera chaves novas, e é
isso mesmo que se quer: página nova, pedido novo. O botão também fica desabilitado enquanto a ação
roda, mas é a chave que garante, não o botão. O teste e2e `refund submitted twice moves money once`
envia o mesmo formulário duas vezes e confere que o estorno saiu uma vez.

**Por que o painel não confere o valor do estorno antes de chamar a API?** Porque erraria num caso.
Se o primeiro envio já estornou tudo, o segundo (mesma chave) acharia que não sobra nada e mostraria
erro, embora a API fosse só repetir a resposta de sucesso. Quem confere o valor é a API
(`amount-exceeds-available`), e o painel traduz o erro para uma frase.

## Valores em centavos

O painel nunca converte dinheiro para número com casas decimais. `formatMinor` monta `R$ 1.234,56`
a partir dos dígitos do inteiro. `parseAmount` lê o que a pessoa digitou (`20`, `20,50`, `20.50`,
`1.234,56`) direto para centavos. O último `,` ou `.` seguido de um ou dois dígitos é o separador
decimal. Os outros separadores têm que ser `.` entre grupos de três dígitos. `12,345` é recusado em
vez de adivinhado: pode ser doze reais ou doze mil.

## Chave nova e segredo de webhook

A API devolve a chave nova (e o segredo `whsec_` do endpoint) uma vez só. O painel mostra o valor no
resultado da ação que criou, com botão de copiar, e em nenhum outro lugar: nem URL, nem redirect,
nem log. Recarregou a página, sumiu. O teste e2e `new API key is shown once` confere isso.

## Perguntas que costumam aparecer

**Como o painel mostra erro quando o serviço de pagamentos cai?** O login mostra "The payments
service cannot be reached". As páginas caem num error boundary com "Try again". Existem dois: um
dentro do layout logado, que mantém a navegação, e um na raiz, para quando o próprio layout falha
(ele busca o nome do lojista).

**Por que CSS Modules e não uma biblioteca de componentes?** O painel tem poucas peças (tabela,
botão, campo, aviso, selo de status). Os tokens em `app/tokens.css` (cores, tipografia, espaçamento)
são o começo do design system que o item S3 vai extrair. Uma biblioteca traria a cara dela.

**Como o status aparece sem depender só de cor?** Todo selo tem o texto ("Captured", "Retrying"). A
cor repete o que o texto diz.

# Conta digital (`services/wallet`, P6)

O `wallet` é o backend do app de conta digital. Ele guarda os correntistas (nome, CPF, conta no
ledger, hash BCrypt da senha), as sessões, as chaves Pix e as transferências. Saldo ele não guarda:
`/me` e o extrato leem o ledger a cada chamada, e toda transferência vira um lançamento no ledger.
Decisões no ADR 0011.

Correntistas de exemplo (seed): Ana Lima (CPF `529.982.247-25`, conta `…0003`, R$ 1.500,00) e Bruno
Souza (`111.444.777-35`, conta `…0004`), senha `vintem-sandbox`. Os CPFs são inventados, só passam no
dígito verificador.

## Sessão

- `POST /sessions` com CPF e senha devolve um token opaco: `vw_` + 32 bytes aleatórios em base64url.
  O banco guarda só o SHA-256 do token. Quem copiar a tabela não consegue se passar por ninguém.
- O token vale 12 horas; `DELETE /sessions/current` apaga a sessão na hora. Com JWT isso exigiria
  uma lista de tokens revogados, então para um serviço só o token opaco é mais simples.
- CPF desconhecido e senha errada dão a mesma resposta (`401 invalid-credentials`) e custam o mesmo
  BCrypt, para a API não dizer quem tem conta.
- Cinco senhas erradas seguidas travam o correntista por 15 minutos (`429` com `Retry-After`). O
  contador é gravado numa transação que termina antes de a resposta de erro sair; senão o rollback
  apagaria a tentativa.
- O app guarda o token só na memória: fechou o app, entra de novo. Num app de produção haveria um
  refresh token no armazenamento seguro de cada plataforma.

**O bug do bloqueio (achado na revisão, corrigido no P6F).** A primeira versão travava a linha do CPF
em `sign_in_throttle` com `SELECT … FOR UPDATE`. Só que um CPF sem falhas recentes não tem linha, e
um `FOR UPDATE` que não encontra linha não trava nada. Com uma rajada de senhas erradas em paralelo num
CPF novo, 25 chegaram ao BCrypt e voltaram 401, quando o limite era 5. E o login com sucesso apagava
a linha, então a brecha voltava depois de cada acesso. A correção:

1. `INSERT … ON CONFLICT DO NOTHING` cria a linha vazia antes do `SELECT … FOR UPDATE`. Agora sempre
   existe o que travar, e as tentativas do mesmo CPF fazem fila.
2. `reset` zera o contador em vez de apagar a linha.
3. Uma tentativa bloqueada (`429`) ainda roda um BCrypt falso, para responder no mesmo tempo
   que as outras. Esse BCrypt saiu de dentro da transação: antes ele segurava a trava da linha e uma
   conexão do pool, e uma rajada num CPF bloqueado podia esgotar o pool para todo mundo.

Testes: `SignInThrottleConcurrencyTest` (CPF novo e depois de um login com sucesso: no máximo 5 ×
401, o resto 429) e `LockedSignInTest`.

**Por que isso é bom para entrevista?** Porque a lição vale para qualquer banco: lock pessimista
protege linhas que existem. Para serializar a "primeira vez", é preciso criar a linha antes (upsert)
ou usar um lock que não depende de linha, como `pg_advisory_xact_lock`.

## Transferência Pix

É o mesmo desenho dos pagamentos (ADR 0004), com a própria linha de `pix_transfer` fazendo o papel
da operação:

1. Grava a transferência como `PENDING` com a `Idempotency-Key` do app. Um índice único em
   `(holder_id, idempotency_key)`, só para quem não falhou, impede duas transferências com a mesma
   chave. Mesma chave e mesmo pedido devolvem a transferência que já existe; mesma chave com outro
   valor dá `409`.
2. Lança no ledger com a chave `wallet:transfer:<id>`: débito na carteira de quem envia, crédito na
   de quem recebe.
3. Marca `COMPLETED` com o id do lançamento.

Ledger fora do ar no passo 2: o app recebe `503` com `Retry-After: 2` e a transferência fica
`PENDING`. O app repete com a mesma chave e termina a mesma transferência; se ninguém repetir, o
`PendingTransferResumer` termina sozinho depois de 10 segundos. Como a chave no ledger é o id da
transferência, o dinheiro mexe uma vez só, mesmo que a primeira chamada tenha chegado ao ledger.

Saldo insuficiente marca `FAILED` e libera a chave: depois de um depósito, a mesma chave é avaliada
de novo.

**Por que existe um "lease".** Só quem pega o lease (30 segundos, coluna `lease_until`) chama o
ledger. Sem isso, dois toques no "Enviar" com a mesma chave poderiam chamar o ledger juntos: um
recebe "saldo insuficiente", o outro passa porque chegou dinheiro no meio. A transferência ficaria
`FAILED` aqui com o dinheiro movido lá. Quem não pega o lease espera até 10 segundos pelo resultado
de quem pegou e devolve a mesma transferência.

**Transferências em paralelo.** Dez Pix de R$ 200 saindo ao mesmo tempo de uma carteira com R$ 1.000:
o ledger trava a linha da conta de quem envia (ADR 0002), então exatamente cinco passam e o saldo
termina em zero. O wallet não confere saldo; quem decide é o ledger.

## Extrato

A carteira é uma conta de passivo (`LIABILITY`) no ledger: o banco deve aquele dinheiro ao cliente.
Por isso `CREDIT` é dinheiro entrando e `DEBIT` é dinheiro saindo. O extrato pega a página de
lançamentos do ledger e procura transferências concluídas com aquele `entryId`: se achar, a linha
vira `Pix sent` ou `Pix received` com o nome da outra pessoa; se não, mostra a descrição do ledger
(por exemplo, "Sample opening deposit"). A paginação usa o cursor do próprio ledger (`nextBefore`,
o número de sequência do último lançamento da página).

## Copia e cola

- `POST /pix/codes` gera um BR Code estático para uma chave do próprio correntista (por padrão a
  chave aleatória), com valor ou sem (quem paga escolhe).
- `POST /pix/codes/read` lê um código colado: confere a estrutura e o CRC (`libs/pix`, compartilhada
  com pagamentos) e procura o dono da chave. Código quebrado ou com CRC errado dá
  `422 invalid-pix-code`; chave que nenhum correntista tem (por exemplo, uma cobrança de lojista do
  serviço de pagamentos) dá `404 pix-key-not-found`. Nunca vira transferência.

## O app (`apps/mobile`, U5)

O app usa o Urdume, o kit Flutter do portfólio, e não tem mais tema nem widgets próprios. O
Urdume fica copiado em `apps/mobile/packages/urdume`, preso a um commit. O repositório dele é
privado, e o CI do Vintém não consegue baixar uma dependência git privada sem um segredo (ADR
0014).

Depois do login, uma "casca" (`AccountShell`) tem três abas: Início, Extrato e Chaves. Um só
`AccountModel` carrega saldo, extrato e Pix pendentes para todas elas. As abas ficam num
`IndexedStack`, então trocar de aba não recarrega nada e não perde as páginas do extrato. No
celular a navegação fica embaixo; a partir de 840 px ela vira um trilho lateral com a marca.

O envio de Pix mostra em que passo a pessoa está (destinatário → valor → comprovante). O leitor
de tela ouve uma frase só: "Step 2 of 3: Amount". O comprovante mostra um ícone e um selo de
status ("Completed" ou "Processing"), e o texto continua dizendo o que aconteceu.

## Perguntas que costumam aparecer

**Por que não deixar o app falar direto com o ledger?** O ledger não sabe quem pode mexer em qual
conta. Qualquer cliente poderia debitar qualquer carteira. O wallet é quem liga a sessão ao
correntista e o correntista à conta.

**Por que mostrar o CPF mascarado na busca da chave?** Para quem envia conferir que é a pessoa
certa sem expor o documento inteiro, como os bancos fazem: `***.444.777-**`.

**O app no navegador consegue ler um 401?** Consegue porque o CORS é um filtro de servlet que roda
antes do filtro de sessão. Se o CORS ficasse só no Spring MVC, a resposta 401 sairia sem os headers
de CORS e o navegador esconderia o erro do app, que não saberia que a sessão acabou.
