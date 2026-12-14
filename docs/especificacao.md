# MATCHBOOK - Motor de Matching de Ordens (Order Matching Engine)

Especificação Técnica v1.0

> Convertido de `matchbook-especificacao-final.pdf`. O conteúdo é o do documento original; só a formatação foi adaptada para Markdown.

## 1. Visão geral do produto

O Matchbook é um motor de casamento de ordens de compra e venda, inspirado no núcleo de uma bolsa de valores ou exchange de cripto. O sistema recebe ordens (compra/venda de um instrumento financeiro), mantém um livro de ofertas (order book) por instrumento, e casa ordens compatíveis seguindo a regra de price-time priority (melhor preço primeiro; entre ordens de mesmo preço, a mais antiga primeiro).

Objetivo do case: aprofundar conceitos que não aparecem no dia a dia comum de backend (estruturas de dados sob restrição de latência, determinismo em sistemas concorrentes, event sourcing e replay), partindo de uma base de experiência real em mensageria assíncrona e sistemas financeiros.

Fora de escopo da v1 (definido deliberadamente):

- Custódia ou movimentação real de dinheiro
- Múltiplos ativos com sharding automático entre múltiplas instâncias do Matching Engine
- Matching cross-exchange
- Margem, alavancagem, produtos derivativos

## 2. Arquitetura (componentes)

Decisão de repositório: os 4 serviços abaixo vivem em repositórios GitHub separados (multi-repo), não em monorepo e não em monolito. Cada um tem ciclo de vida, deploy e escala independentes -- por exemplo, o Matching Engine não pode sofrer lentidão por causa de um deploy do Market Data Service. Isso também significa que cada serviço tem seu próprio versionamento, seu próprio CI/CD e seu próprio plano de sprints internamente (ver seção 13).

```
Cliente (Trader)
      | REST (envia ordem)
      v
Order Gateway API  -- valida, autentica, aplica idempotência
      | publica evento no Kafka
      v
Kafka: topico "orders" (particionado por instrumento)
      | consumido em ordem estrita, 1 partição = 1 fluxo
      v
Matching Engine  -- mantém o order book em memória, casa ordens
      | publica eventos de resultado
      v
Kafka: topico "trades" (eventos: OrderAccepted, OrderRejected,
       OrderCancelled, OrderPartiallyFilled, TradeExecuted)
      |
      +--> Persistence Service --> PostgreSQL (auditoria, replay)
      |
      +--> Market Data Service --> WebSocket --> Cliente (book
           e trades em tempo real)
```

Responsabilidade de cada serviço:

- **Order Gateway API:** única porta de entrada HTTP. Não conhece regras de matching. Cuida de autenticação, validação de payload, idempotência e publicação no Kafka.
- **Matching Engine:** o núcleo do sistema. Single-threaded por partição/instrumento (determinismo é requisito, não opcional). Não sabe nada de HTTP, autenticação ou banco de dados.
- **Persistence Service:** consumidor dedicado, grava histórico completo de eventos no Postgres para auditoria e permite reconstrução do book via replay.
- **Market Data Service:** consumidor dedicado, mantém sua própria cópia do book reconstruída a partir dos eventos, e distribui via WebSocket para clientes conectados.

## 3. Estrutura de dados do order book (em memória)

Nota de nomenclatura, importante pra não confundir nas sprints:

- **"Order Book"** = a estrutura de dados e o algoritmo de casamento descritos nesta seção. É uma lib pura: sem rede, sem Kafka, sem Postgres, sem nada externo.
- **"Matching Engine"** = o serviço/processo (repositório próprio) que empacota essa lib, consome ordens do Kafka e publica os eventos de resultado. O Order Book vive DENTRO do repositório do Matching Engine, mas é construído e testado antes e separadamente da parte de infraestrutura do serviço.

Requisito: encontrar o melhor preço em O(log n) (ou melhor) e cancelar uma ordem específica em O(1).

```
OrderBook (uma instância por instrumento)
 |-- bids: dict[price -> PriceLevel]        # lado de compra
 |-- asks: dict[price -> PriceLevel]        # lado de venda
 |-- bid_prices: heap (max-heap via negação de valor)
 |-- ask_prices: heap (min-heap nativo, ex: heapq do Python)
 \-- order_index: dict[order_id -> (side, price, PriceLevel, node)]

PriceLevel (agrupa todas as ordens em um preço específico)
 |-- price
 |-- total_quantity
 \-- orders: deque[Order]   # FIFO = time priority no mesmo preço

Order
 |-- order_id, client_order_id
 |-- side (buy | sell)
 |-- price, quantity, remaining_quantity   # representados como
 |                                         # inteiros (ver seção 6)
 \-- timestamp  (define posição na fila do PriceLevel)
```

Por que essa combinação de estruturas:

- **dict de preço -> nível:** acesso O(1) a um preço específico (necessário toda vez que uma ordem tenta casar contra um nível)
- **heap de preços:** acesso ao melhor preço (topo do book) em O(log n) sem precisar reordenar toda vez que uma ordem entra ou sai
- **order_index:** resolve cancelamento em O(1) -- sem esse índice, cancelar uma ordem exigiria varrer o book inteiro

Algoritmo de matching (price-time priority):

1. Ordem de compra chega -> compara com o melhor preço de venda (topo do heap de asks)
2. Enquanto price_compra >= price_venda (preços cruzam):
   - consome a ordem mais antiga daquele nível de preço (FIFO)
   - gera um TradeExecuted com a quantidade casada
   - se a ordem do nível esgotar, remove do PriceLevel
   - se o PriceLevel esvaziar, remove do dict e do heap
3. Se sobrar quantidade na ordem recebida:
   - se for LIMIT -> entra no book do lado correspondente
   - se for MARKET, IOC ou FOK -> o restante é cancelado (regras detalhadas na seção 5)
4. Repete até não haver mais cruzamento de preço ou a ordem recebida ser totalmente consumida

## 4. Contrato da API - Order Gateway

`POST /v1/orders`

Body:

```
{
  "client_order_id": "uuid-v4",     # gerado pelo cliente, chave
                                    # de idempotência
  "instrument": "PETR4",
  "side": "buy" | "sell",
  "type": "limit" | "market" | "ioc" | "fok",
  "price": "32.50",                 # obrigatório para limit/ioc/fok
                                    # null para market
  "quantity": "100"
}
```

Resposta 202 Accepted:

```
{ "order_id": "gerado-pelo-servidor", "status": "received" }
```

Outros endpoints:

| Método | Rota | Descrição |
|---|---|---|
| `DELETE` | `/v1/orders/{order_id}` | cancela uma ordem |
| `GET` | `/v1/orders/{order_id}` | status/histórico |
| `GET` | `/v1/orderbook/{instrument}` | snapshot REST (estado inicial antes de assinar o WebSocket) |
| `WS` | `/v1/stream/{instrument}` | feed em tempo real (book updates + trades) |

Idempotência: o `client_order_id` funciona como chave de dedup -- se o mesmo valor for reenviado (ex: retry de rede), o Gateway responde com o resultado da primeira submissão em vez de criar ordem duplicada.

Autenticação: JWT por conta/cliente.

Rate limiting: por conta, para impedir que um único cliente sobrecarregue o Matching Engine.

## 5. Tipos de ordem e regras

- **LIMIT** - executa ao preço especificado ou melhor; o que não casar imediatamente entra no book aguardando.
- **MARKET** - executa imediatamente ao(s) melhor(es) preço(s) disponível(is); o que não conseguir casar (book vazio do lado oposto) é cancelado, nunca entra no book.
- **IOC (Immediate-Or-Cancel)** - casa o que der imediatamente ao preço especificado ou melhor; o restante é cancelado (não entra no book).
- **FOK (Fill-Or-Kill)** - só executa se for possível casar 100% da quantidade imediatamente; caso contrário, a ordem inteira é cancelada, nenhuma execução parcial acontece.

## 6. Schema dos eventos Kafka

Tópico "orders" (particionado por instrument, garante ordem estrita por instrumento):

```
OrderSubmitted { order_id, client_order_id, instrument, side,
                 type, price, quantity, timestamp }
```

Tópico "trades" (particionado por instrument):

```
OrderAccepted        { order_id, timestamp }
OrderRejected        { order_id, reason, timestamp }
OrderCancelled       { order_id, remaining_quantity, timestamp }
OrderPartiallyFilled { order_id, filled_quantity, remaining_quantity }
TradeExecuted        { trade_id, instrument, buy_order_id,
                       sell_order_id, price, quantity, timestamp }
```

Cada consumidor (Persistence Service, Market Data Service) reconstrói o estado que precisa a partir desses eventos atômicos e imutáveis -- nenhum serviço publica "o book inteiro" a cada mudança, isso não escalaria em throughput.

## 7. Precisão numérica (decisão de design)

Preço e quantidade NÃO são representados como float nem Decimal em tempo de execução dentro do Matching Engine -- são inteiros (menor unidade monetária, ex: centavos, para preço; menor lote para quantidade). É o padrão usado por exchanges reais: elimina qualquer risco de erro de arredondamento durante o casamento de ordens e é mais rápido que aritmética decimal. A conversão para Decimal/string acontece apenas na borda do sistema (payload JSON da API).

## 8. Particionamento e determinismo

Um único tópico Kafka "orders", particionado pela chave "instrument". Isso garante que todas as ordens de um mesmo instrumento cheguem ao Matching Engine na ordem exata em que foram publicadas -- sem isso, o resultado do casamento deixaria de ser determinístico. O Matching Engine roda um consumidor dedicado por partição (ou seja: por instrumento, ou por grupo de instrumentos atribuído àquela partição).

Esse desenho evita a alternativa ruim de "um tópico por instrumento", que não escala operacionalmente (gerenciar centenas/milhares de tópicos Kafka é inviável).

## 9. Recovery e replay

Snapshot periódico do estado do order book (ex: a cada N eventos processados ou a cada X segundos), persistido no Postgres. Em caso de restart do Matching Engine, o estado é reconstruído a partir do último snapshot + replay dos eventos do Kafka a partir daquele ponto (offset conhecido) -- o book nunca precisa ser reconstruído do zero a partir do início dos tempos.

## 10. Testes

- Unitários do Order Book (lib pura, sem infraestrutura):
  - casamento total (ordem consome outra inteiramente)
  - casamento parcial
  - sem cruzamento de preço (ordem entra no book)
  - cancelamento de ordem existente
  - cada tipo de ordem (limit, market, ioc, fok)
  - price-time priority (duas ordens no mesmo preço, a mais antiga deve ser consumida primeiro)
- Testes de propriedade (invariantes que sempre devem ser verdadeiras): book sempre ordenado, quantidade nunca negativa, soma de trades == quantidade original das ordens envolvidas
- Testes de integração: Gateway -> Kafka -> Matching Engine -> Kafka de trades, ponta a ponta
- Teste de resiliência: matar o Matching Engine no meio do processamento e validar que a recuperação (snapshot + replay) resulta no mesmo estado
- Teste de carga: throughput de ordens processadas por segundo

## 11. Observabilidade

- Logs estruturados com order_id/trade_id como correlation ID
- Métricas: latência de matching (tempo entre chegada da ordem e emissão do resultado), throughput (ordens/segundo), profundidade média do book por instrumento

## 12. Stack técnica

- Order Gateway API: Python + FastAPI
- Matching Engine: Python (processo dedicado, consumidor Kafka via aiokafka ou confluent-kafka-python)
- Persistence Service: Python + SQLAlchemy + PostgreSQL
- Market Data Service: Python + FastAPI (WebSocket)
- Mensageria: Apache Kafka
- Cache/warm start (opcional): Redis
- Orquestração local: Docker Compose
- Testes: pytest

## 13. Plano de sprints (contexto multi-repo)

Como os 4 serviços são repositórios separados, os números abaixo representam a ORDEM CRONOLÓGICA GERAL do projeto (a sequência em que os repositórios vão sendo criados e trabalhados) -- eles não significam "sprint N igual em todo repositório". Cada repositório, quando chegar sua vez, começa do zero com o seu próprio setup (sua própria "sprint 1" interna, seu próprio docker-compose só com o que aquele serviço precisa, seu próprio CI).

### Repositório 1: Matching Engine (inclui o Order Book)

**Sprint 1 - Setup do repositório**

- Repositório próprio do Matching Engine
- Ambiente mínimo: só Python + pytest + CI básico (lint + testes)
- Nada de Kafka/Postgres ainda -- não é necessário nesta etapa

**Sprint 2 - Order Book (lib pura)**

- Implementação da estrutura de dados (seção 3)
- Suite de testes unitários exaustiva (seção 10, itens 1-2)
- Ainda sem nenhuma dependência externa (nem Kafka, nem rede)

**Sprint 3 - Matching Engine como serviço, isolado**

- Empacota o Order Book da Sprint 2 dentro de um processo
- Consome de uma fila local (em memória), Kafka ainda não entra
- Prova a lógica de matching ponta a ponta isoladamente

**Sprint 4 - Integração com Kafka de verdade**

- Adiciona Kafka ao docker-compose DESTE repositório
- Consome do tópico "orders", publica no tópico "trades"
- Primeira vez que o serviço depende de infraestrutura externa

### Repositório 2: Order Gateway API

**Sprint 5 - Setup + contrato REST**

- Repositório próprio do Order Gateway
- REST, validação de payload, autenticação JWT, idempotência (seção 4)
- Publicação no Kafka mockada/logada localmente (o Matching Engine real já existe da Sprint 4, mas a integração ponta a ponta só acontece na Sprint 6)

**Sprint 6 - Integração real Gateway -> Matching Engine**

- Order Gateway passa a publicar de fato no tópico "orders"
- Matching Engine (repo 1) consome e responde no tópico "trades"
- Fluxo ponta a ponta funcionando entre os dois primeiros repos

### Repositório 3: Persistence Service

**Sprint 7 - Setup + consumo de eventos**

- Repositório próprio, consome o tópico "trades"
- Grava no PostgreSQL (schema de orders/trades)
- Endpoint de consulta de status/histórico de ordem

### Repositório 4: Market Data Service

**Sprint 8 - Setup + feed em tempo real**

- Repositório próprio, consome o tópico "trades"
- WebSocket com feed em tempo real (book + trades)
- Snapshot inicial via REST antes de assinar o WebSocket

### Fechamento (envolve o conjunto dos repositórios)

**Sprint 9 - Recovery**

- Snapshot periódico do book (Matching Engine)
- Replay a partir de snapshot + eventos Kafka
- Teste de resiliência (matar o processo e validar recuperação)

**Sprint 10 - Observabilidade e fechamento**

- Logs estruturados, métricas em cada serviço
- Teste de carga ponta a ponta
- Documentação final de cada repositório (README, diagrama de arquitetura geral apontando para os 4 repositórios)

## 14. Fluxo de trabalho deste projeto

1. Claude define a especificação técnica de cada etapa
2. Usuário revisa e ajusta as definições antes da implementação
3. Claude entrega o código correspondente à etapa
4. Usuário valida o código, os testes unitários e testes manuais
5. Segue para a próxima sprint
