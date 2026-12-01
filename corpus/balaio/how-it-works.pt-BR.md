# Como funciona

Guia de estudo: o que cada parte faz, por que foi feita assim e o que perguntariam numa entrevista sobre ela.

## Visão geral

O Balaio é um marketplace com vários vendedores. São três serviços Spring Boot, cada um com seu
próprio Postgres, e dois apps:

- `catalog` guarda vendedores e produtos e oferece busca no OpenSearch. O Postgres é a fonte da
  verdade; o OpenSearch é uma projeção que dá para reconstruir a qualquer momento a partir do banco.
- `orders` cuida de carrinho, checkout, estoque e pagamento pelo Vintém, numa saga.
- `shipping` transforma o pedido pago em entregas, uma por vendedor, e mostra o rastreio ao vivo.
- `apps/web` é a loja e o painel do vendedor (Next.js). `apps/courier` é o app do entregador
  (React Native com Expo).

Para uma leitura em inglês, com as decisões e o que a revisão pegou, veja o
[estudo de caso](case-study.md).

### Mapa

| Parte | Pasta | Seção deste guia | ADRs |
|---|---|---|---|
| Vendedores, produtos, busca | `services/catalog` | Vendedores e chaves de API → Paginação | [0002](adr/0002-sellers-products-and-optimistic-locking.md), [0003](adr/0003-search-projection.md) |
| Carrinho, checkout, pagamento | `services/orders` | Pedidos; A saga do pedido | [0004](adr/0004-vendored-payments-sdk.md), [0005](adr/0005-order-saga.md) |
| Estoque | `services/orders` | Estoque: livro de movimentos e ajustes | [0007](adr/0007-inventory-stays-in-orders.md) |
| Eventos do pedido | `services/orders`, `libs/reliability` | Do pedido pago à entrega | [0008](adr/0008-order-events-over-kafka.md) |
| Entregas e rastreio | `services/shipping` | Entregas, entregadores e rastreio ao vivo | [0009](adr/0009-shipments-and-live-tracking.md) |
| Notas fiscais (Talão) | `services/orders` (`invoice/`), `apps/web` | Notas fiscais com o Talão | [0016](adr/0016-invoices-from-talao.md) |
| App do entregador | `apps/courier` | O app do entregador | [0010](adr/0010-courier-app.md) |
| Loja e painel | `apps/web` | Loja e painel do vendedor | [0006](adr/0006-web-app.md) |

### Roteiro de 5 minutos

Como apresentar o Balaio numa entrevista, nesta ordem:

1. **O problema (30 s).** Três partes que não compartilham um banco de dados: o estoque, o pagamento num serviço
   externo e quem entrega. A última unidade vende uma vez, o comprador paga uma vez, e o pedido pago
   nunca se perde a caminho da entrega.
2. **Estoque (45 s).** Reservar é um `UPDATE` condicional na transação do pedido: dez checkouts para
   três unidades dão três pedidos. Por que o estoque ficou no `orders` (ADR 0007).
3. **Pagamento (90 s).** A saga: chaves de idempotência derivadas da tentativa, transações curtas,
   o reconciliador, que acha pela descrição um pagamento cuja resposta se perdeu. Termine com
   o bug da ordem dos UUIDs (seção "O que a revisão pegou").
4. **Do pedido à entrega (60 s).** Outbox na transação que confirma, Kafka, inbox no `shipping`. Kafka
   fora do ar: o pagamento funciona e as entregas aparecem uns 7 s depois que ele volta.
5. **Rastreio (45 s).** Quem pega o pacote é decidido por um `UPDATE` condicional. Os pontos de GPS
   usam como chave a hora em que o celular os gravou. A visão pública nunca mostra a rua.
6. **Limites (30 s).** Sem teste de carga, uma instância de WebSocket, um único lojista no Vintém.

## Vendedores e chaves de API

Um operador cria o vendedor em `POST /admin/sellers`, com um token compartilhado. A resposta traz a
chave de API do vendedor uma única vez. O banco guarda só o SHA-256 da chave. A chave tem cerca de 190
bits aleatórios, então um hash lento (bcrypt) não protege nada a mais e só deixa cada requisição mais lenta.

Um interceptor do Spring MVC em `/seller/**` troca o cabeçalho `Authorization: Bearer bk_test_...`
pelo vendedor. Ele usa o mesmo casamento de caminho do roteamento. Um servlet filter olhando a URI
crua deixaria `/%73eller/products` passar sem chave até o controller, e o interceptor fecha essa porta. Toda
consulta filtra por `seller_id`. Produto de outro vendedor responde 404, e não 403. Com 403 daria
para descobrir que o id existe.

**Pergunta de entrevista:** por que 404 e não 403? Porque 403 confirma que o recurso existe, e isso já
vaza informação entre clientes.

## Produtos e edição concorrente

Cada produto tem `version`, que começa em 1 e sobe a cada alteração. A versão vai no cabeçalho `ETag`.
Para editar, o cliente manda `If-Match` com a versão que leu, e o `UPDATE` só acontece se a versão no
banco ainda for essa:

```sql
UPDATE product SET ..., version = version + 1
WHERE id = ? AND seller_id = ? AND version = ?
```

Se nenhuma linha mudar e o produto existir, alguém editou antes: 412. Sem `If-Match` a resposta é 428.
O teste dispara dez `PUT` em paralelo com a mesma versão. Um passa, nove recebem 412.

**Por que não travar a linha (`SELECT … FOR UPDATE`)?** A edição é feita por uma pessoa e pode levar
minutos. Não dá para segurar um lock de banco esse tempo todo. O lock otimista não segura nada e só
recusa a gravação desatualizada.

**Pedido duplicado:** o SKU é único por vendedor. Repetir o mesmo `POST` (clique duplo, retry depois de
timeout) responde 409 com o id do produto que já existe, então o cliente sabe que a primeira chamada deu certo.

## Busca: outbox, lease e versão externa

Gravar no OpenSearch dentro da requisição quebraria a escrita sempre que o OpenSearch estivesse fora.
E se o commit do Postgres passasse e a gravação no OpenSearch falhasse, o índice ficaria errado sem
ninguém para corrigir.

A solução é uma tabela `search_outbox`, gravada na mesma transação do produto. Uma linha por produto:
se o produto muda várias vezes, a linha só incrementa `generation`.

O indexador roda a cada 500 ms:

1. **Lease.** Marca as linhas devidas com `next_attempt_at = agora + 30 s`, usando
   `FOR UPDATE SKIP LOCKED`, e faz commit na hora. Nenhum lock fica aberto durante a chamada HTTP, e
   duas instâncias não pegam a mesma linha.
2. **Estado atual.** Lê o produto como ele está agora no Postgres, com nome da categoria e do vendedor.
3. **Bulk com versão externa.** Envia ao OpenSearch com `version_type=external` e a `version` do
   produto. Se o índice já tem essa versão ou uma maior, o OpenSearch responde conflito, e isso conta
   como sucesso. Um lote atrasado nunca volta o documento para uma versão velha.
4. **Apagar com cuidado.** Apaga a linha só se `generation` ainda for a que ele pegou. Se o vendedor
   editou o produto no meio do caminho, a linha continua lá e a próxima rodada indexa a versão nova.
5. **Falha.** A linha fica, com `attempts`, `last_error` e espera exponencial (2 s, 4 s, 8 s… até 5 min).

Produtos de qualquer status vão para o índice, e a busca filtra `status = ACTIVE`. Arquivar é só uma
atualização. Não há delete no índice, e por isso não é preciso pensar em tombstones.

Se o alias `products` não existe (volume novo, índice apagado à mão, na subida ou depois), o serviço
primeiro coloca todos os produtos na outbox e faz commit, e só então cria o índice. Na ordem inversa, uma
queda entre os dois passos deixaria um índice vazio que ninguém mais preencheria. Depois de um lote com
falha, o indexador confere o alias de novo na rodada seguinte.

**Pergunta de entrevista:** e se o OpenSearch cair? As escritas continuam, a página do produto
continua (ela lê o Postgres), `/search` responde 503 com `Retry-After`, e a fila esvazia quando ele
volta. Isso foi testado parando o container com o stack de pé.

**Por que não Kafka?** Hoje só o próprio catálogo consome essas mudanças. Quando pedidos e estoque
precisarem delas, a mesma outbox alimenta um relay para o Kafka, como no Vintém.

## Busca em português

O analisador `catalog_text` faz: minúsculas → stemmer leve de português → remoção de acentos. Assim
"cafeteiras" acha "Cafeteira" e "cafe" acha "Café". A consulta usa `fuzziness: AUTO`, então
"furadera" acha "Furadeira". O título pesa três vezes mais que a descrição.

## Facetas

Os filtros de categoria e vendedor vão em `post_filter`, que filtra os resultados depois das
agregações. Cada faceta aplica todos os filtros menos o dela. Quem escolhe "Cozinha" ainda vê quantos
itens existem em "Cafés e chás" e pode trocar de categoria sem voltar.

## Paginação

`page × size` vai até 1000. Paginar fundo com `from` é caro no OpenSearch, e ninguém compra na página 60.
Para ir além, refine a busca.

## Pedidos: carrinho, checkout e pagamento

O serviço `orders` tem banco próprio. Ele lê produtos do catálogo por HTTP (`GET /products/{id}`) e
paga pelo Vintém, usando o SDK Java copiado em `libs/vintem-sdk` (ADR 0004: o SDK não está publicado
em nenhum registro, e a cópia deixa o clone compilar sem credenciais).

**Carrinho.** O id do carrinho funciona como uma chave: quem tem o UUID mexe nele. `PUT` define a
quantidade em vez de somar, então repetir a requisição não muda nada. O preço mostrado é sempre o
atual do catálogo. Produto que saiu de venda continua no carrinho com `available: false` e sem preço.

**Checkout e estoque.** A coluna `stock.available` já desconta o que está reservado, então reservar é
um único `UPDATE stock SET available = available - :q WHERE available >= :q`. Se não atualizou
nenhuma linha, faltou estoque. Com dez checkouts paralelos para três unidades, o Postgres serializa
as atualizações da mesma linha: três passam e sete recebem `409 out-of-stock`. Tudo roda na mesma
transação que cria o pedido. Se uma linha falta, o rollback devolve as unidades já tiradas das outras.
Os produtos são travados sempre em ordem de id, para dois carrinhos com os mesmos produtos não
entrarem em deadlock. Um carrinho vira no máximo um pedido, então o duplo clique no checkout devolve
o mesmo pedido.

## A saga do pedido

Reservar → pagar → confirmar ou compensar (ADR 0005). Não existe transação que cubra o banco local e
o Vintém, então a solução se apoia em três coisas:

1. **Chaves de idempotência determinísticas.** Cada `Idempotency-Key` do comprador vira uma
   *tentativa* (`payment_attempt`). Toda chamada ao Vintém usa uma chave derivada da tentativa:
   `balaio:<tentativa>` para autorizar ou criar o Pix, e `…:capture`, `…:void` e `…:refund` para os
   passos seguintes. Repetir qualquer chamada devolve a primeira resposta do Vintém. Uma chave
   repetida também é reenviada ao Vintém. É assim que "mesma chave, outro cartão" vira `409` sem
   guardar dado de cartão: o Vintém compara a impressão digital do cartão.
2. **Transações curtas, nunca abertas durante HTTP.** Toda mudança de estado trava a linha do
   pedido, depois a da tentativa, grava e solta. Os estados da tentativa só andam para frente
   (`SUBMITTED` → `AUTHORIZED`/`PIX_PENDING` → `SUCCEEDED`/`DECLINED`/… → `REFUNDED`). Uma observação
   atrasada ou repetida (a requisição, o reconciliador e um webhook vendo o mesmo pagamento) não
   desfaz nada.
3. **Um reconciliador.** É um job agendado que pega tentativas vencidas com
   `FOR UPDATE SKIP LOCKED`, com lease de 60 s. Ele termina o que a requisição deixou pela metade:
   - captura que falhou → tenta de novo com a mesma chave;
   - Pix pendente → consulta o Vintém a cada 5 s (o webhook só adianta);
   - resposta perdida na criação: o Pix é recriado com a mesma chave e o mesmo corpo. O cartão não
     pode ser reenviado, porque o número não é guardado. O reconciliador procura então na lista de
     pagamentos do Vintém a descrição `Balaio order <pedido> payment <tentativa>`. Se não achar nada
     em 2 minutos, a requisição nunca chegou: a tentativa vira `FAILED` e o pedido volta a aceitar
     pagamento, inclusive com a mesma chave quando o Vintém voltar. Se o Vintém aparecer depois com um
     pagamento para essa tentativa, a autorização é cancelada ou o valor é estornado;
   - pedido não pago em 15 minutos → `CANCELLED`, estoque devolvido, autorização cancelada (void) e
     Pix pago depois disso estornado.

**Webhooks.** `POST /webhooks/vintem` verifica a assinatura com o SDK sobre os bytes crus do corpo.
Na mesma transação, grava o id do evento em `webhook_event` (`ON CONFLICT DO NOTHING`) e aplica a
transição. Reentrega com o mesmo id não faz nada. Se a aplicação falha, o rollback apaga o registro
do evento e o Vintém tenta de novo. O webhook é atalho, não dependência: sem ele, o polling chega ao
mesmo estado.

**Relógio.** Os horários de "verificar de novo" (`next_check_at`) usam o relógio do Postgres, o mesmo
que o `claimDue` compara. O relógio da JVM e o do container podiam divergir alguns milissegundos, e
"vencido agora" deixava de estar vencido.

**O que a revisão pegou (M2F).** A revisão do PR da saga apontou estes problemas como menores. Eles
ficaram para depois e foram corrigidos num PR de acompanhamento (balaio#4), cada um com um teste que
falhava antes:
- **Um pedido ruim travava o reconciliador.** Ele só tratava erro do Vintém. Um erro de banco no
  cancelamento de um pedido (um deadlock, por exemplo) encerrava a rodada antes das capturas e
  estornos, e isso se repetia em toda rodada. Agora cada expiração e cada tentativa roda no seu
  próprio try/catch. O teste usa um trigger do Postgres para fazer o cancelamento de um pedido falhar
  (`ReconcilerIsolationTest`).
- **A ordem dos UUIDs.** Para não haver deadlock, `release` passou a travar as linhas de estoque em
  ordem de produto, como o checkout. Não bastou: o checkout ordenava com `UUID.compareTo` do Java, que
  compara dois `long` com sinal, e o Postgres compara os bytes. Um UUID que começa com `8`–`f` vem
  antes no Java e depois no Postgres. Os dois caminhos ainda travavam em ordens diferentes, e só o
  teste novo mostrou isso: ele segura o lock de uma linha por outra conexão e confere qual linha cada
  caminho tenta pegar em seguida. O checkout agora ordena pela string do
  UUID, que é a ordem do Postgres.
- **Reenvio contra desistência.** O reconciliador podia marcar uma tentativa como "nunca enviada" no
  instante em que o comprador reenviava a mesma chave. O Vintém autorizava uma tentativa já `FAILED`,
  a autorização era cancelada e a chave passava a responder 422. Agora o reenvio atualiza a tentativa
  (`updated_at`), e o reconciliador só desiste se nada mudou desde que a leu
  (`PaymentRecoveryTest.resendDuringAbandonWins`). Isso depende de a folga de 30 s ser maior que a
  chamada mais longa do SDK (cerca de 11 s), e nada no código amarra os dois valores.
- **Pix para pedido cancelado.** Com o Vintém fora por mais de 15 minutos, o reconciliador recriava o
  Pix perdido e gerava uma cobrança viva para um pedido morto. Agora, com o pedido cancelado, a cobrança
  é procurada pela descrição e nunca criada de novo
  (`PaymentRecoveryTest.pixForACancelledOrderIsNotCreatedAgain`).

**Perguntas de entrevista que este código responde**
- Como evitar cobrança dupla num duplo clique? Mesma chave → mesma tentativa → mesma chave no Vintém.
- E se o Vintém cobrar e a resposta se perder? O reconciliador acha o pagamento pela descrição e
  segue a saga. Se o comprador repetir a requisição, o Vintém devolve a primeira resposta.
- Como não vender a mesma última unidade duas vezes? `UPDATE` condicional numa linha só, na
  transação do pedido.
- Por que orquestração e não eventos? O fluxo cabe num serviço, o Vintém fala HTTP, e ainda não há
  outro consumidor. O Kafka entrou com as entregas (veja abaixo), para levar o pedido pago ao
  `shipping`.

## Estoque: livro de movimentos e ajustes

O estoque continua no banco do `orders` (ADR 0007). Separar num serviço próprio tiraria a reserva da
transação do pedido e criaria uma segunda saga, com um TTL do lado do estoque que nunca pode vencer
antes da janela de pagamento. Isso resolveria um problema de escala que o Balaio não tem.

**Livro de movimentos.** Toda mudança em `stock.available` grava uma linha em `stock_movement`, na
mesma transação: `SET`, `ADJUSTED`, `RESERVED`, `RELEASED` ou `SOLD`. Cada linha guarda o delta, o
saldo depois da mudança e o pedido ou o motivo do operador. A venda tira unidades reservadas sem mudar
o disponível, por isso `SOLD` tem delta 0. `GET /admin/stock/{produto}` mostra disponível, reservado,
vendido e os últimos 50 movimentos. É ali que se responde "por que tem 7?".

**Ajuste por delta, não valor absoluto.** O `PUT` com um número absoluto disputa com o checkout. O
operador lê 10, recebe mais 5 e manda `15`. Se um checkout tirou 2 nesse meio-tempo, as 2 unidades
reservadas somem e o produto pode vender além do que tem. O ajuste
(`POST /admin/stock/{produto}/adjustments`, `{"delta": 5, "reason": …}`) é um `UPDATE` condicional que
soma ao que sobrou. Uma baixa maior que o disponível dá `409 insufficient-stock`, e unidades
reservadas nunca são baixadas. A `Idempotency-Key` passa pelo `Idempotency` do starter copiado em
`libs/reliability`. A repetição devolve a resposta guardada, com `Idempotent-Replayed: true`. Uma
requisição recusada faz rollback e deixa a chave livre.

## Do pedido pago à entrega: outbox, Kafka e inbox

Quando a saga confirma o pedido, a mesma transação grava o evento `order.confirmed` em
`outbox_message` (ADR 0008). O evento e a confirmação existem juntos ou nenhum dos dois existe. O
relay do starter (`spring-outbox-idempotency-starter`, o satélite S1, copiado como código-fonte pelo
mesmo motivo do SDK) trava as linhas pendentes com `FOR UPDATE SKIP LOCKED`, manda para o tópico
`balaio.orders.v1` com a chave = id do pedido e marca como publicado.

- **Kafka fora do ar:** o pagamento e a confirmação funcionam. O evento espera no outbox, com
  `attempts` e `last_error`, e sai quando o broker volta. No compose, as entregas apareceram uns 7 s
  depois de religar o Kafka.
- **Depois do ack, quem guarda o evento é o volume do broker.** O compose aponta `KAFKA_LOG_DIRS`
  para o volume `kafka-data`. Sem isso, a imagem grava em `/tmp/kafka-logs`, dentro do container, e
  um `down`/`up` com o `shipping` parado perdia o evento do pedido pago: o outbox já tinha marcado
  como publicado e não mandava de novo. `scripts/check-kafka-durability.sh` confere isso.
- **Pelo menos uma vez:** se o processo cair depois do ack do Kafka e antes do commit, o evento sai de
  novo com o mesmo `message-id`. O `shipping` grava esse id no inbox (`inbox_message`) na mesma
  transação que cria as entregas. Na reentrega, o insert não acontece e nada se repete. A chave única
  (pedido, vendedor) cobre o mesmo pedido publicado com outro id.
- **Mensagem envenenada vs. falha passageira:** JSON inválido ou sem endereço nunca vai funcionar,
  então é registrado no log e pulado. Qualquer outro erro (banco fora, por exemplo) é tentado de novo a
  cada 2 s, sem limite, e nada se perde.

O payload leva o que a entrega precisa: comprador, endereço e as linhas agrupadas em um pacote por
vendedor. O `shipping` nunca chama o `orders` de volta.

## Entregas, entregadores e rastreio ao vivo

**Uma entrega por vendedor.** Cada vendedor despacha do seu lugar, então um pedido com dois vendedores
vira duas entregas. O código de rastreio é `BL` mais 10 caracteres de um alfabeto sem 0/O/1/I (não se
confundem numa etiqueta). São cerca de 10^15 códigos, impossível de varrer.

**Máquina de estados** (ADR 0009): `READY_FOR_PICKUP → ASSIGNED → PICKED_UP → DELIVERED | DELIVERY_FAILED`.
Cada passo é um `UPDATE … WHERE status = :de AND courier_id = :eu`, junto com a linha da linha do tempo.
- Dois entregadores pegando o mesmo pacote: o Postgres serializa os `UPDATE`s na mesma linha. Um
  atualiza 1 linha e ganha, os outros atualizam 0 e recebem `409 shipment-taken`. O teste dispara 8 ao
  mesmo tempo.
- Repetir um passo já feito devolve o estado atual sem gravar nada. O app pode reenviar uma requisição
  cuja resposta se perdeu.
- A entrega de outro entregador responde `404`: ninguém vê a rota dos outros.

**GPS.** O app manda lotes de até 100 pontos enquanto o pacote está `PICKED_UP`. A chave é
`(entrega, recorded_at)`, a hora em que o celular gravou o ponto. Reenviar um lote não duplica nada
(`ON CONFLICT DO NOTHING`), e um ponto atrasado entra no lugar certo. A posição atual é o ponto mais
novo gravado, não o último que chegou. Pontos com mais de 1 min no futuro ou mais de 24 h no passado
são recusados. O horário é truncado em microssegundos, a precisão do Postgres, para o reenvio bater
com o ponto guardado.

**Privacidade.** O código de rastreio está na etiqueta, então a visão pública mostra só cidade e UF,
nunca rua, número ou destinatário. A posição só aparece enquanto o pacote está a caminho. Depois da
entrega, o último ponto seria a porta do comprador.

**WebSocket sem STOMP.** `/ws/tracking/{código}` manda um `snapshot` ao conectar, depois `status` (com a
visão inteira, então quem perdeu uma mensagem se acerta na seguinte) e `position`. Ao terminar, envia o
último status e fecha com `1000`. Código desconhecido fecha com `4404`. O envio acontece depois do commit
(`@TransactionalEventListener(AFTER_COMMIT)`): ninguém vê um estado que sofreu rollback. Cada sessão é
embrulhada num `ConcurrentWebSocketSessionDecorator` (5 s, 64 KiB), e um cliente lento é desconectado em
vez de travar a requisição do entregador.

**Limite conhecido:** as conexões ficam na memória da instância. Com mais de uma instância do
`shipping`, seria preciso um canal de broadcast entre elas, como Redis pub/sub ou um tópico Kafka com
um grupo de consumidores por instância.

**Perguntas de entrevista que este código responde**
- Por que não chamar o shipping por HTTP depois do commit? Se o processo cair entre o commit e a
  chamada, o evento some. O outbox grava o evento na mesma transação.
- Como garantir que a entrega não seja criada duas vezes? Inbox pelo `message-id`, mais a chave única
  (pedido, vendedor).
- Como dois entregadores não pegam o mesmo pacote? `UPDATE` condicional: quem atualizou 1 linha ganhou.
- O que acontece se o celular mandar pontos fora de ordem? A chave é a hora de gravação, e a posição
  atual é a maior delas.
- Como escalar o WebSocket para várias instâncias? Broadcast entre instâncias, e cada uma empurra
  para as próprias conexões.

## Notas fiscais com o Talão

Uma venda no Brasil precisa de nota fiscal (NF-e). Num marketplace em que cada vendedor vende o que é
dele (3P), cada vendedor emite a nota da sua parte: um pedido com dois vendedores gera duas notas. Quem
faz o papel do emissor e da Sefaz é o Talão, um sandbox em outro repositório. Ele cadastra emitentes
por CNPJ, numera as notas por emitente e série, autoriza ou rejeita e devolve o XML. Nada disso tem
valor fiscal (ADR 0016).

**Liga e desliga.** Tudo depende de `TALAO_URL`. Vazia (o padrão), o `orders` não cria o consumidor
nem o endpoint do XML, e `GET /orders/{id}` não tem o campo `invoices`. Para ligar, suba o Talão na
porta 8430 a partir do repositório dele e rode
`TALAO_URL=http://host.docker.internal:8430 docker compose up -d`.

**O fluxo.**
1. No checkout, o comprador informa o CPF (`buyer.taxId`). O app web confere formato e dígitos
   verificadores antes de chamar; o `orders` confere de novo e guarda só os 11 dígitos em
   `customer_order.buyer_tax_id`. A API aceita pedido sem CPF, para não quebrar clientes antigos; esse
   pedido fica sem nota (`SKIPPED`, motivo `NO_TAX_ID`), e `GET /orders/{id}` já mostra isso sem
   esperar o consumidor. O checkout também copia a categoria de cada
   produto para `order_line.category_slug`.
2. A saga confirma o pedido e grava `order.confirmed` no outbox, como antes. Nada muda no pagamento.
3. Dentro do próprio `orders`, um consumidor no grupo `invoicing` lê o tópico `balaio.orders.v1`.
   Do evento ele só usa o id do pedido. O resto, inclusive o CPF, vem do banco do `orders`: o CPF
   nunca passa pelo Kafka.
4. Para cada pacote de vendedor sem linha em `order_invoice`, ele monta a nota. O emitente vem de
   `seller_fiscal_profile` (só os três vendedores de exemplo têm perfil; os outros ficam com
   `SELLER_NOT_SET_UP`). O NCM vem da categoria (`Ncm.forCategory`); categoria sem NCM dá `NO_NCM`. O
   CFOP é `5102` quando o vendedor está na UF da entrega e `6102` quando não está. Nome do
   destinatário e SKU são cortados em 60 caracteres (o limite do Talão; o catálogo aceita SKU de 64),
   um a menos quando o corte partiria um emoji ao meio.
5. Na primeira nota do vendedor, o `orders` cadastra o emitente no Talão e guarda o id em
   `talao_issuer_id`. Se o Talão responder 409 (o CNPJ já existe lá porque só o banco do Balaio foi
   zerado), o `orders` busca o emitente por CNPJ. No caso contrário (só o banco do Talão foi zerado),
   o `POST /invoices` responde 404 porque o id guardado não existe mais; o `orders` cadastra o
   vendedor de novo, guarda o id novo e emite com ele.
6. A chamada que emite usa `Idempotency-Key: <id do pedido>`. O resultado (`AUTHORIZED`, ou `REJECTED`
   com `"<código>: <motivo>"`) vira uma linha em `order_invoice`.
7. A página do pedido lista uma nota por vendedor: status, número e série, a chave de acesso em grupos
   de 4 e o link "Download XML". O link passa pelo app web, que pede o XML ao `orders`, que pede ao
   Talão. Enquanto a nota está `PENDING`, a página se atualiza a cada 5 s.

**Por que um consumidor no `orders` e não uma chamada na confirmação?** Chamar o Talão antes do commit
faria um Talão fora do ar segurar um pedido pago. Chamar depois do commit perde a nota se o processo
cair no meio, o mesmo problema que o outbox resolve para as entregas. Lendo do Kafka, o Talão fora do
ar só atrasa a nota: o consumidor tenta de novo a cada 2 s, sem limite, e a nota sai quando ele volta.

**Por que não um serviço novo de notas?** Ele precisaria do CPF, dos preços e das categorias. Ou
isso iria no evento, e o CPF ficaria guardado no log do Kafka, ou ele chamaria o `orders` de volta a
cada pedido. O `orders` já tem tudo no banco dele.

**Nunca duas notas para o mesmo pacote.** São duas travas:
- A chave primária `(order_id, seller_id)` em `order_invoice`. Uma linha que existe é final e não é
  emitida de novo, então um evento reentregue não faz nada.
- A chave de idempotência no Talão. Se o processo cair depois que o Talão respondeu e antes do insert,
  a linha não existe; o evento volta, a chamada repete com a mesma chave e o Talão devolve a mesma nota
  em vez de criar outra. As chaves do Talão valem por emitente, e o emitente é o vendedor, então o id
  do pedido basta.

**Erros.** Rede fora ou 5xx do Talão: exceção, e o consumidor tenta de novo. Um 4xx do Talão nunca vai
dar certo repetindo, então vira `FAILED` com o `detail` do Talão. Só conta como recusa do Talão um
`application/problem+json` com `type` começando em `https://talao.dev/problems/`; qualquer outro 4xx
(um `TALAO_URL` apontando para outro serviço, que responde um 404 qualquer) é tratado como Talão fora
do ar e repetido, em vez de marcar notas como `FAILED` por erro de configuração. Se o Talão devolver a
nota com outro status (um replay de uma nota cancelada à mão no Talão), ela vira `FAILED` com
`Talão returned the invoice as CANCELLED`, guardando id, número e chave de acesso. Evento malformado é
registrado no log e pulado, como no `shipping`.

**Ligar o invoicing num ambiente que já tem pedidos.** O grupo `invoicing` começa no offset mais antigo
que o Kafka ainda guarda (7 dias por padrão). Pedido confirmado antes disso nunca chega ao consumidor:
sem CPF ele aparece `SKIPPED` mesmo assim; com CPF fica `PENDING`. O `orders` não sabe quando o
invoicing foi ligado nem a retenção do tópico, então não distingue esse caso de uma nota a caminho. No
sandbox eles ficam assim.

**Simplificações de sandbox.** NCM por categoria, e não por produto. Perfil fiscal guardado no
`orders` e só para os vendedores de exemplo (uma página de configurações do vendedor seria a dona
disso). O id do emitente no Talão fica guardado no `orders` (se o Talão perder o emitente, o 404 faz
o `orders` cadastrar de novo, como no passo 5). Sem cancelamento nem carta de correção.

**Perguntas de entrevista que este código responde**
- Por que o CPF não vai no evento? O log do Kafka guarda mensagens por dias e é lido por qualquer
  consumidor do tópico. O consumidor só precisa do id do pedido e lê o resto do banco dono do dado.
- O que acontece se o Talão cair no meio da emissão? A confirmação do pedido não depende dele. A nota
  sai quando ele voltar, e a chave de idempotência evita a nota duplicada.
- Por que não usar inbox, como no `shipping`? A chave `(pedido, vendedor)` já faz o papel: ela registra
  o resultado, não só a mensagem.
- Como o mesmo vendedor emite notas em pedidos diferentes sem colisão de chave? O Talão separa as chaves
  por emitente, e a chave é o id do pedido.

## O app do entregador

`apps/courier` é um app React Native com Expo (SDK 58) e Expo Router. O mesmo código roda em iOS,
Android e web; a versão web serve para os testes de ponta a ponta com Playwright e para as capturas de
tela. O `shipping` libera a origem dessa versão web em `/courier/**` por CORS, configurável.

**Sessão.** O entregador entra com a chave `ck_test_` que o operador criou. O app testa a chave com
`GET /courier/shipments` antes de guardar. No celular, a chave fica no chaveiro do sistema
(`expo-secure-store`); na web, só em memória. Qualquer 401 apaga a chave e volta para a tela de entrada.

**Repetir em vez de adivinhar.** Pegar, coletar, entregar e reportar falha são idempotentes no servidor:
repetir um passo já feito devolve o estado atual. Se a resposta se perde, o app mostra o aviso de
conexão e deixa o mesmo botão ativo. Apertar de novo é seguro. Um `409 shipment-taken` ao pegar o pacote
tira a linha da lista e avisa que outro entregador foi mais rápido.

**GPS de sandbox.** O app não lê a localização do aparelho. Enquanto o pacote está a caminho, ele grava
um ponto a cada 5 s numa rota simulada: da capital da UF de destino, em linha reta até um ponto a 1–3 km,
uns 40 m por ponto. Direção e distância vêm de um hash do id da entrega, e o passo vem do tempo desde a
coleta, então reabrir o app continua a rota. A tela diz "Sandbox GPS · simulated route".

**Fila de posições offline.** Os pontos vão para o AsyncStorage, uma lista por entrega, e saem do mais
antigo para o mais novo, no máximo 100 por requisição:
- um lote só sai do armazenamento depois que o servidor aceitou. Resposta perdida significa reenviar o
  mesmo lote, e o servidor descarta as repetições pela chave `recordedAt`;
- sem conexão, 429 ou 5xx: os pontos ficam, e a tela mostra quantos estão esperando;
- 404 ou 409 (entregue, devolvido ou de outro entregador): a fila daquela entrega é descartada, em vez de
  tentar para sempre;
- 422 descarta o lote, porque o servidor recusaria sempre. Pontos com mais de 24 h saem antes do envio
  pelo mesmo motivo;
- gravar um ponto nunca espera a rede: só as escritas no armazenamento são serializadas;
- antes de marcar como entregue, o app envia o que está na fila, porque depois o servidor recusa pontos.

**Perguntas de entrevista que este código responde**
- O que acontece se o entregador perder sinal no meio da rota? Os pontos ficam no aparelho e saem em
  ordem quando a conexão volta, inclusive depois de fechar o app.
- E se a resposta do envio se perder? O app reenvia o mesmo lote; a chave `(entrega, recordedAt)` no
  servidor torna o reenvio inofensivo.
- Por que não apagar o lote antes de enviar? Porque um envio que falha perderia os pontos.
- Como trocar o GPS simulado pelo real? Troca-se a fonte do ponto por `expo-location`; a fila continua igual.

**Ícones e linha do tempo (ADR 0013).** O app usa os mesmos ícones Lucide da web (`lucide-react-native`,
mesma versão do `lucide-react` do Trama), sempre por `src/ui/Icon.tsx`: três tamanhos e traço 1.75. Ícone
ao lado de texto fica escondido do leitor de tela; ícone sozinho tem nome próprio. O nome dos botões não
muda com o ícone, por isso os testes de ponta a ponta continuam achando "Confirm pickup".
A tela da entrega mostra pegou → coletou → entregou (ou a falha com o motivo). Os passos vêm de uma função
pura (`ui/timeline.ts`), testada para cada status. A API do entregador só devolve `updatedAt`, então só o
passo mais recente tem horário. O ícone do app, as camadas do ícone adaptativo do Android, o favicon e a
splash saem da marca do Balaio por um script (`scripts/app-icons.mjs`) que usa o Chromium do Playwright.

- Por que não mostrar o horário de cada passo? A API do entregador não tem esse dado; trazer a linha do
  tempo de eventos para ela seria mudança de API sem necessidade do entregador.

## Loja e painel do vendedor (`apps/web`)

Um app Next.js só, com duas áreas: a loja em `/` e o painel do vendedor em `/seller`. O navegador
fala só com esse app; quem chama catálogo e pedidos é o servidor do Next (ADR 0006).

**Leitura e escrita.** As páginas são server components: buscam os dados no catálogo ou no serviço
de pedidos e devolvem HTML pronto. Toda escrita (pôr no carrinho, fechar o pedido, pagar, salvar um
produto) é uma server action, uma função que roda no servidor e é chamada pelo `<form action>`. Os
serviços Java não ficam expostos ao navegador e não precisam de CORS.

**Cookies.** O id do carrinho e a chave do vendedor ficam em cookies httpOnly: o JavaScript da
página não os lê. O cookie do vendedor vale só em `/seller` e é `SameSite=Strict`. No login, a chave
é conferida em `GET /seller/me`, rota criada no catálogo para isso. Se o catálogo recusar a chave
depois (401), a sessão acaba. Uma página que está renderizando não pode mudar cookie no Next, então
ela redireciona para `/seller/session/end`, um route handler que apaga o cookie.

**Pagamento sem cobrança dupla.** A página do pedido gera uma Idempotency-Key ao renderizar e a guarda
no estado da action do formulário (`useActionState`). Um duplo clique ou um reenvio manda a mesma
chave, e o serviço de pedidos cobra no máximo uma vez. Quando o cartão é recusado, aquele pagamento
acabou: a action devolve uma chave nova, e o próximo cartão é um pagamento novo. Se a resposta não
chega (timeout, 503), o pedido já está `PAYMENT_PENDING`: a página diz que o resultado está pendente
e se atualiza, e o serviço de pedidos recusa outro pagamento até o reconciliador resolver o
primeiro. O botão fica desabilitado enquanto a action roda.

**CPF.** O checkout pede o CPF do comprador ("Goes on the invoice."). A action confere formato e dígitos
verificadores com `lib/cpf.ts`, a mesma regra do `Cpf.java` do `orders`, e recusa sem chamar o serviço.
Veja "Notas fiscais com o Talão".

**Endereço de entrega.** O checkout pede CEP, UF, cidade, bairro, rua e número (complemento é
opcional). O serviço de pedidos exige o endereço desde as entregas, e a entrega copia o endereço do
pedido. O app confere os mesmos limites do serviço antes de chamar, e uma recusa devolve todos os
campos preenchidos, inclusive a UF.

**Voltar ao pedido.** O cookie do carrinho continua apontando para o carrinho depois do checkout.
Quem fecha a aba para pagar o Pix no banco volta pelo carrinho, que mostra o link do pedido. A
página do pedido mostra o número completo com um botão de copiar. Ids que vêm da URL são checados
como UUID antes de entrar na URL de um serviço, então um `..` nunca vira outro caminho.

**Formulário que volta vazio.** O React 19 limpa o formulário depois de cada action. Depois de uma
recusa, o app devolve validade e nome do cartão para preencher de novo, nunca número nem CVC. No
formulário de produto, os campos são remontados a cada resposta (um contador de revisão como `key`),
porque o reset não restaura o valor novo de um `<select>`.

**Pedidos do vendedor.** O painel tem uma página Pedidos (ADR 0015). Ela chama
`GET /seller/orders` no serviço de pedidos com a mesma chave `bk_test_` do catálogo. O serviço de
pedidos não conhece vendedores: ele pergunta ao catálogo (`GET /seller/me`) de quem é a chave e guarda
a resposta por 60 s num cache Caffeine, indexado pelo SHA-256 da chave. Só chave aceita entra no
cache; uma chave com formato errado nem chega ao catálogo; catálogo fora do ar vira 503
`catalog-unavailable`, não 500. O vendedor vê só as linhas dele e o subtotal delas, o nome do
comprador e a cidade, sem e-mail nem rua. O estado da entrega vem do serviço de entregas: para cada
pedido confirmado da página, o servidor do Next chama `GET /orders/{id}/shipments` e escolhe o pacote
pelo `sellerId`. Se as entregas caírem, a lista continua na tela com um aviso. O custo da escolha:
uma chave revogada ainda lê pedidos até o cache expirar.

**Edição concorrente no painel.** A página de edição guarda a versão do produto num campo escondido
e salva com `If-Match: "<versão>"`. Se outra aba salvou antes, o catálogo responde 412, nada é
sobrescrito e a tela mostra "mudou desde que você abriu", com um link para recarregar.

**Pix.** Enquanto o pagamento está pendente, um componente cliente chama `router.refresh()` a cada
5 segundos. Quando o banco do sandbox paga, o reconciliador confirma o pedido e a página mostra
"Pago por Pix" sozinha.

**Falhas.** Busca fora do ar (OpenSearch) vira um aviso na página, não um erro 500. Pedidos fora do ar
somem do contador do carrinho no cabeçalho, e o carrinho e o botão de adicionar explicam o problema.
Com o catálogo fora do ar, o painel do vendedor mostra o aviso dentro do layout: um erro lançado
pelo layout não cai no `error.tsx` do próprio segmento, por isso o layout trata o erro sozinho.

**Chat de suporte (Prosa).** Com `PROSA_WIDGET_URL` definida, o layout da loja põe a tag de script do
widget do Prosa (ADR 0014). A variável é lida a cada requisição, como `SHIPPING_PUBLIC_URL`; sem ela,
não há tag. Só endereço absoluto `http`/`https` vale: outro valor gera um aviso no log e nenhuma tag.
O script entra por `next/script` depois da hidratação e carrega uma vez só enquanto o comprador navega
pela loja. O widget desenha o botão "Help" direto no `<body>`, fora do React, então uma navegação no
cliente o levaria para o painel do vendedor (e o botão Voltar o traria de volta da loja para o painel).
Por isso todo link entre as duas áreas é um `<a>` comum, que recarrega a página: "Seller dashboard" no
cabeçalho da loja e, no painel, "Store page", "View in the store" e "Back to the storefront". Se o Prosa estiver fora do ar, o script não carrega e a loja funciona igual.

**Perguntas de entrevista que este código responde**
- Onde fica a chave de API do vendedor? Num cookie httpOnly; só o servidor do Next a lê e a envia ao
  catálogo.
- Por que a chave de idempotência nasce no servidor e não no clique? Para que reenviar o mesmo
  formulário reuse a chave, e para que uma recusa troque a chave de propósito.
- Que risco traz o script do widget? Ele roda como JavaScript da própria loja: não lê os cookies
  httpOnly, mas lê e muda a página. Por isso a variável só deve apontar para um Prosa que você controla.
- Por que um app e não dois? As duas áreas usam os mesmos tokens, o mesmo cliente HTTP e o mesmo
  catálogo; dois builds seriam duplicação sem ganho.
