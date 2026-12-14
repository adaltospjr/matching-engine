# Matching Engine: regras do código

Caminhos de código são relativos a `src/matching_engine/`; caminhos que começam com `tests/` são relativos à raiz do repositório.

## Camadas

```
order_book/          lib pura: sem rede, sem Kafka, sem asyncio, sem relógio
    ^
engine/engine.py     MatchingEngine: comandos -> eventos, um book e uma sequence por instrumento
    ^
engine/service.py    MatchingEngineService: loop que lê de um CommandSource e publica num EventPublisher
    ^
engine/in_memory.py  adaptadores em memória
engine/kafka_adapters.py  adaptadores Kafka
    ^
app.py / kafka_app.py  processos: montam as peças e cuidam de I/O, sinais e configuração
```

- As dependências só apontam para baixo. O `order_book/` não importa nada de `engine/`; o `engine.py` não conhece fila, Kafka nem JSON.
- Infraestrutura nova entra como adaptador de `engine/ports.py` (`CommandSource`, `EventPublisher`), sem mudar o serviço nem o engine.
- O `MatchingEngine` é síncrono e puro. Só o serviço e os adaptadores são assíncronos.

## Invariantes que não podem quebrar

- **Determinismo:** a mesma sequência de comandos gera sempre os mesmos eventos. Nada de relógio, aleatoriedade ou ordem de dicionário influenciando o resultado. A prioridade de tempo é a ordem de chegada, não um timestamp.
- **Um comando por vez:** o serviço termina de publicar todos os eventos de um comando antes de ler o próximo.
- **Preço e quantidade são inteiros** (centavos e lotes, seção 7 da especificação). Nunca `float` nem `Decimal` dentro do engine.
- **`sequence` por instrumento**, começando em 1 e sem lacunas. Rejeições também consomem um número; linhas ou mensagens inválidas que nem viram comando, não.
- **O trade executa no preço da ordem que já estava no book** (maker), não no da ordem que chegou.
- **FOK verifica a liquidez antes de executar**, sem alterar o book: um trade não pode ser desfeito.
- **MARKET precisa ser IOC ou FOK.** O restante de IOC, FOK e MARKET gera `OrderExpired`; só GTC fica no book.
- A regra de cruzamento de preço fica num único lugar: `OrderBook._crosses`.

## Erros

- Erro de negócio (ordem inválida, `order_id` duplicado, cancelamento de ordem inexistente) vira `OrderRejected`, nunca exceção.
- Payload malformado é recusado no `codec.py` com `CommandDecodeError`. O codec valida só a forma; regra de negócio fica no engine.
- Entrada inválida é registrada (stderr ou log com tópico, partição e offset) e descartada, sem parar o fluxo.
- Exceção inesperada no engine derruba o serviço de propósito: continuar poderia deixar o book inconsistente sem ninguém perceber.

## Mudando mensagens

Ao criar ou alterar um comando ou evento em `engine/messages.py`:

1. Atualize os unions `Command` ou `Event`.
2. Atualize `encode_command`/`decode_command` ou `encode_event` em `engine/codec.py`.
3. Cubra a mudança em `tests/engine/test_codec.py`, incluindo ida e volta (encode -> decode).
4. Lembre que outros serviços consomem esses JSONs pelo Kafka: renomear um campo quebra o contrato.

## Kafka

- Tópicos `orders` e `trades`, ambos com o `instrument` como chave de partição.
- O engine não grava offsets: a cada partida relê o `orders` desde o início para reconstruir o book. Os eventos republicados são idênticos e podem ser deduplicados por (`instrument`, `sequence`). Isso muda na Sprint 9 (snapshot + replay).
- O producer usa `acks="all"` e idempotência. Não troque por envio sem confirmação sem medir e discutir.
- Os tópicos são criados pelo `kafka-init` do docker-compose, nunca pelo código. Se faltar um tópico, o processo não sobe.

## Testes

```bash
pytest                       # tudo; os de integração são pulados sem Kafka
pytest -m integration        # só integração (antes: docker compose up -d)
ruff check src tests
```

- Testes de integração usam tópicos temporários com nome único, criados e apagados pelo próprio teste. Nunca use os tópicos `orders` e `trades` reais em teste.
- Para testar adaptadores sem Kafka, use fakes de consumer e producer, como em `tests/engine/test_kafka_adapters.py`.
- Depois de testar à mão contra o Kafka local, limpe os dados com `docker compose down -v`.

## Rodando

```bash
PYTHONPATH=src python -m matching_engine ordens.jsonl   # isolado, sem Kafka
PYTHONPATH=src python -m matching_engine.kafka_app      # com Kafka (docker compose up -d)
```
