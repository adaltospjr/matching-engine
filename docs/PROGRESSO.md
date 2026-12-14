# Progresso do projeto

Acompanhamento das sprints da [especificação](especificacao.md), seção 13. Atualize este arquivo ao concluir cada item.

Legenda: ✅ concluída · 🔄 em andamento · ⏳ não iniciada

## Repositório 1: Matching Engine (este repositório)

### ✅ Sprint 1 - Setup do repositório

- [x] Repositório próprio do Matching Engine
- [x] Python + pytest + CI básico (ruff + testes com cobertura)

Entregue em `feat/1-setup` (PR #1).

### ✅ Sprint 2 - Order Book (lib pura)

- [x] Estrutura de dados: `Order`, `PriceLevel`, `BookSide`, `OrderBook`, `Trade`
- [x] Price-time priority, matching em vários níveis e execução parcial
- [x] Tipos LIMIT e MARKET; validades GTC, IOC e FOK (FOK checa a liquidez antes de executar)
- [x] Cancelamento em O(1) via índice de ordens
- [x] Suite de testes unitários

Entregue em `feat/order-book` (PR #3).

### ✅ Sprint 3 - Matching Engine como serviço, isolado

- [x] `MatchingEngine`: um book e uma `sequence` por instrumento, comandos entram e eventos saem
- [x] Ports `CommandSource` e `EventPublisher`
- [x] Fila de comandos e publisher em memória, serviço que processa um comando por vez
- [x] Processo isolado: `python -m matching_engine` (JSON Lines na entrada e na saída)

Entregue em `feat/isolated-engine` (PR #7).

### ✅ Sprint 4 - Integração com Kafka de verdade

- [x] Kafka 4.0 (KRaft, nó único) no `docker-compose.yml`, porta presa ao `127.0.0.1`
- [x] `kafka-init` cria `orders` e `trades` com 3 partições; criação automática de tópicos desligada
- [x] Consome do `orders` e publica no `trades`: `python -m matching_engine.kafka_app`
- [x] Testes de integração contra o broker local, em tópicos temporários

Entregue em `feat/kafka-integration` (PR #9).

## Repositório 2: Order Gateway API

> A Sprint 5 acontece em um **repositório novo**, separado deste (seção 2 da especificação). Ele começa com o seu próprio setup, CI e docker-compose.

### ⏳ Sprint 5 - Setup + contrato REST

Setup

- [ ] Criar o repositório do Order Gateway (Python + FastAPI)
- [ ] Ambiente: pytest + ruff + CI básico, no mesmo padrão deste repositório
- [ ] `AGENTS.md` do gateway apontando para o plano geral, que continua neste repositório: "a especificação e o progresso estão em `../matching-engine/docs/`" (`especificacao.md` e `PROGRESSO.md`)

Contrato REST (seção 4)

- [ ] `POST /v1/orders` respondendo `202 Accepted` com `order_id` gerado pelo servidor
- [ ] `DELETE /v1/orders/{order_id}`
- [ ] `GET /v1/orders/{order_id}`

Validação de payload

- [ ] Campos obrigatórios e tipos; `price` obrigatório em limit/ioc/fok e `null` em market
- [ ] Converter preço e quantidade de string decimal para inteiro na borda (centavos e lotes, seção 7)
- [ ] Mapear `type` (`limit`, `market`, `ioc`, `fok`) para `order_type` + `time_in_force` do engine

Segurança e controle

- [ ] Autenticação JWT por conta
- [ ] Idempotência por `client_order_id`: um reenvio devolve a resposta da primeira submissão
- [ ] Rate limiting por conta

Publicação

- [ ] Publicação no Kafka mockada ou logada localmente (a integração real fica para a Sprint 6)
- [ ] Mensagens no formato que o engine já aceita: `encode_command` em `src/matching_engine/engine/codec.py`

## ⏳ Sprints seguintes

- Sprint 6 - Integração real Gateway -> Matching Engine
- Sprint 7 - Persistence Service
- Sprint 8 - Market Data Service
- Sprint 9 - Recovery (snapshot + replay)
- Sprint 10 - Observabilidade e fechamento

## Pendências e decisões em aberto

Pontos identificados nas sprints anteriores que precisam de decisão antes da sprint indicada.

- **Eventos diferentes da especificação** (antes da Sprint 6): a seção 6 prevê `OrderPartiallyFilled`, que o engine não emite. O engine emite `OrderExpired` para o restante de IOC, FOK e MARKET, enquanto a especificação fala em cancelamento.
- **`trade_id` recomeça em cada instrumento** (antes da Sprint 7): a chave dos trades no Postgres precisa ser (`instrument`, `trade_id`), ou o `trade_id` passa a ser único no sistema.
- **Replay completo a cada partida** (Sprint 9): o engine não grava offsets e relê o `orders` desde o início. Os eventos republicados são idênticos e podem ser deduplicados por (`instrument`, `sequence`). A Sprint 9 troca isso por snapshot + replay a partir de um offset.
- **Retenção do tópico `orders`** (Sprint 9): está no padrão do Kafka (7 dias), o que limita o replay.
- **Testes de integração fora do CI**: o GitHub Actions não tem Kafka, então `tests/integration/` é pulado lá.
- **Vazão do publisher** (Sprint 10): cada evento espera a confirmação do Kafka antes do próximo.
