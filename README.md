# MatchBook

Motor de casamento de ordens (*matching engine*) com livro de ofertas (*order book*), escrito em Python. Projeto de estudo que simula o núcleo de uma bolsa de valores: receber ordens de compra e venda, mantê-las organizadas por preço e tempo, e gerar negócios (*trades*) quando elas se cruzam.

> Projeto em desenvolvimento, organizado em sprints. A estrutura e a API podem mudar.

## Funcionalidades

- **Livro de ofertas por instrumento** (ex.: `PETR4`), com lado comprador (*bids*) e vendedor (*asks*)
- **Prioridade preço-tempo**: melhor preço primeiro; no mesmo preço, a ordem mais antiga primeiro
- **Execução no preço da ordem que estava no book** (*maker*), não no da ordem que chegou
- **Matching em múltiplos níveis de preço** e execução parcial
- **Tipos de ordem**
  - `LIMIT`: executa só no preço-limite ou melhor
  - `MARKET`: executa contra a melhor oferta disponível, a qualquer preço
- **Validade (*time in force*)**
  - `GTC` (*Good 'Til Cancelled*): o que não executar fica no book
  - `IOC` (*Immediate or Cancel*): executa o que puder na hora e descarta o resto
  - `FOK` (*Fill or Kill*): executa a ordem inteira de uma vez, ou não executa nada
- **Cancelamento de ordens** e consulta de *best bid*, *best ask* e *spread*

### Regras de negócio importantes

- Ordens `MARKET` não podem ficar paradas no book: precisam ser `IOC` ou `FOK`.
- No `FOK`, o motor **verifica a liquidez antes de executar**, sem alterar o book. Um negócio fechado não pode ser desfeito, então a checagem precisa vir antes de qualquer efeito colateral.
- A regra de cruzamento (se uma ordem cruza um nível de preço) fica centralizada em um único método, `OrderBook._crosses`.

## Estrutura

```
src/matching_engine/
├── order_book/          # Lib pura: estrutura de dados e algoritmo de matching
│   ├── order.py         # Order, Side, OrderType, TimeInForce e validações
│   ├── price_level.py   # Fila FIFO de ordens em um mesmo preço
│   ├── book_side.py     # Um lado do book (bids ou asks), ordenado por preço
│   ├── book.py          # OrderBook: entrada de ordens e motor de matching
│   └── trade.py         # Negócio gerado pelo casamento de duas ordens
├── engine/              # Serviço que empacota o order book
│   ├── messages.py      # Comandos (NewOrder, CancelOrder) e eventos de resultado
│   ├── engine.py        # MatchingEngine: um book e uma sequência por instrumento
│   ├── ports.py         # Protocolos CommandSource e EventPublisher
│   ├── in_memory.py     # Fila de comandos e publisher em memória
│   ├── service.py       # Loop que consome comandos e publica eventos, um por vez
│   ├── codec.py         # Conversão de comandos e eventos de/para JSON
│   └── kafka_adapters.py # Fonte de comandos e publisher sobre Kafka
├── app.py               # Processo isolado: JSON Lines -> fila -> engine -> JSON Lines
├── kafka_app.py         # Processo com Kafka: tópico orders -> engine -> tópico trades
└── __main__.py          # Ponto de entrada: python -m matching_engine

src/order_gateway/       # API REST que recebe as ordens (Sprint 5, em andamento)
├── app.py               # create_app(): monta o app FastAPI e suas rotas
└── __main__.py          # Ponto de entrada: python -m order_gateway

tests/                   # Testes do order book, do engine, dos processos e do gateway
docker-compose.yml       # Kafka local (KRaft) e criação dos tópicos
```

## Rodando o engine isolado

O engine roda como um processo que lê um comando JSON por linha (de um arquivo ou do stdin) e escreve um evento JSON por linha no stdout. Os comandos passam por uma fila em memória, sem Kafka.

```bash
python -m matching_engine ordens.jsonl   # a partir de um arquivo
python -m matching_engine < ordens.jsonl # a partir do stdin
```

Preços em centavos e quantidades em lotes, ambos inteiros. Linhas vazias e linhas iniciadas por `#` são ignoradas. Linhas inválidas são reportadas no stderr e descartadas, e o processo termina com código `1`.

```jsonl
{"type": "new_order", "instrument": "PETR4", "order_id": "b1", "client_order_id": "c-b1", "side": "buy", "order_type": "limit", "quantity": 100, "price": 3250, "time_in_force": "gtc"}
{"type": "cancel_order", "instrument": "PETR4", "order_id": "b1"}
```

Eventos emitidos: `order_accepted`, `order_rejected`, `trade_executed`, `order_cancelled` e `order_expired`, cada um com uma `sequence` que cresce sem lacunas dentro de cada instrumento.

## Exemplo de uso

```python
from matching_engine.order_book.book import OrderBook
from matching_engine.order_book.order import Order, OrderType, Side, TimeInForce

book = OrderBook(instrument="PETR4")

book.submit(Order(
    order_id="sell1", client_order_id="c-sell1",
    side=Side.SELL, order_type=OrderType.LIMIT,
    quantity=100, price=3250, time_in_force=TimeInForce.GTC,
))

trades = book.submit(Order(
    order_id="buy1", client_order_id="c-buy1",
    side=Side.BUY, order_type=OrderType.LIMIT,
    quantity=100, price=3250, time_in_force=TimeInForce.GTC,
))

print(trades[0].price, trades[0].quantity)  # 3250 100
```

## Como rodar

Requer **Python 3.13+**.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

Testes com cobertura:

```bash
pytest --cov=src --cov-report=term-missing
```

## Kafka local

O `docker-compose.yml` sobe um Kafka de nó único em modo KRaft (sem ZooKeeper) e cria os tópicos do engine. Requer Docker com o Compose v2.

```bash
docker compose up -d     # sobe o broker e cria os tópicos
docker compose down      # para, mantendo tópicos e mensagens
docker compose down -v   # para e apaga todos os dados
```

| Tópico   | Conteúdo                          | Chave de partição |
|----------|-----------------------------------|-------------------|
| `orders` | Comandos que chegam ao engine     | `instrument`      |
| `trades` | Eventos de resultado do matching  | `instrument`      |

- **Do host**, conecte em `localhost:9092`. **De outro container** na mesma rede do compose, use `kafka:19092`.
- A criação automática de tópicos está desligada: produzir num tópico que não existe dá erro, em vez de criar um tópico novo com a configuração errada.
- Variáveis opcionais: `KAFKA_HOST_PORT` (porta no host, padrão `9092`) e `KAFKA_TOPIC_PARTITIONS` (partições por tópico, padrão `3`). O número de partições só vale na criação; para mudar depois, rode `docker compose down -v`.

## Rodando o engine com Kafka

Com o Kafka local no ar (`docker compose up -d`):

```bash
python -m matching_engine.kafka_app
```

O engine consome o tópico `orders` e publica cada evento no tópico `trades`, em JSON e com o `instrument` como chave. Ctrl+C encerra de forma limpa. Se algum dos tópicos não existir, o processo para na partida com código `1`.

| Variável                  | Padrão           |
|---------------------------|------------------|
| `KAFKA_BOOTSTRAP_SERVERS` | `localhost:9092` |
| `KAFKA_ORDERS_TOPIC`      | `orders`         |
| `KAFKA_TRADES_TOPIC`      | `trades`         |
| `LOG_LEVEL`               | `INFO`           |

Mensagens inválidas no `orders` são registradas no log com tópico, partição e offset, e descartadas.

**Limitação atual:** o book vive só em memória. A cada partida, o engine relê o `orders` desde o início para reconstruir o book. Como o matching é determinístico, os eventos republicados são idênticos aos anteriores, com a mesma `sequence`, e os consumidores podem descartar duplicatas pelo par (`instrument`, `sequence`). A Sprint 9 troca esse replay completo por snapshot + replay a partir de um offset.

### Testes de integração

Os testes em `tests/integration/` rodam contra o Kafka local, em tópicos temporários criados e apagados pelo próprio teste. Sem o broker no ar, eles são pulados.

```bash
docker compose up -d
pytest -m integration
```

## Rodando o Order Gateway

```bash
python -m order_gateway
```

O servidor sobe em `http://127.0.0.1:8000`. Host e porta mudam com `GATEWAY_HOST` e `GATEWAY_PORT`.

| Método | Rota      | Descrição                            |
|--------|-----------|--------------------------------------|
| `GET`  | `/health` | verifica se o serviço está no ar     |

## Autor

**Adalto Linhares**: [LinkedIn](https://www.linkedin.com/in/adalto-linhares/)