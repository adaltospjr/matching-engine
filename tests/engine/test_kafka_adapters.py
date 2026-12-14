import asyncio
import json
import logging
from dataclasses import dataclass

import pytest

from matching_engine.engine.kafka_adapters import KafkaCommandSource, KafkaEventPublisher
from matching_engine.engine.messages import CancelOrder, OrderAccepted


@dataclass
class Record:
    value: bytes | None
    topic: str = "orders"
    partition: int = 0
    offset: int = 0


class FakeConsumer:
    def __init__(self, records: list[Record] | None = None) -> None:
        self.queue: asyncio.Queue[Record] = asyncio.Queue()
        for record in records or []:
            self.queue.put_nowait(record)

    async def getone(self) -> Record:
        return await self.queue.get()


class FailingConsumer:
    async def getone(self) -> Record:
        raise ConnectionError("broker down")


class FakeProducer:
    def __init__(self) -> None:
        self.sent: list[tuple[str, bytes, bytes]] = []

    async def send_and_wait(self, topic: str, value: bytes, key: bytes) -> None:
        self.sent.append((topic, value, key))


def cancel_record(order_id: str, offset: int = 0) -> Record:
    payload = {"type": "cancel_order", "instrument": "PETR4", "order_id": order_id}
    return Record(value=json.dumps(payload).encode(), offset=offset)


def test_source_decodes_records_into_commands():
    async def scenario():
        source = KafkaCommandSource(FakeConsumer([cancel_record("a")]), asyncio.Event())
        return await source.get()

    assert asyncio.run(scenario()) == CancelOrder(instrument="PETR4", order_id="a")


def test_source_skips_invalid_records_and_logs_their_position(caplog):
    records = [
        Record(value=b"{not json", offset=1),
        Record(value=b'{"type": "replace_order"}', offset=2),
        Record(value=None, offset=3),
        Record(value=b"\xff\xfe", offset=4),
        cancel_record("a", offset=5),
    ]

    async def scenario():
        source = KafkaCommandSource(FakeConsumer(records), asyncio.Event())
        return await source.get()

    with caplog.at_level(logging.WARNING):
        command = asyncio.run(scenario())

    assert command == CancelOrder(instrument="PETR4", order_id="a")
    skipped = [r.getMessage() for r in caplog.records]
    assert len(skipped) == 4
    assert all(m.startswith("skipping invalid command at orders[0]@") for m in skipped)
    assert "unknown command type" in skipped[1]


def test_source_returns_none_when_stopped_while_waiting():
    async def scenario():
        stopping = asyncio.Event()
        source = KafkaCommandSource(FakeConsumer(), stopping)
        pending = asyncio.create_task(source.get())
        await asyncio.sleep(0)
        stopping.set()
        return await asyncio.wait_for(pending, timeout=1)

    assert asyncio.run(scenario()) is None


def test_source_returns_none_without_fetching_once_stopped():
    async def scenario():
        stopping = asyncio.Event()
        stopping.set()
        consumer = FakeConsumer([cancel_record("a")])
        result = await KafkaCommandSource(consumer, stopping).get()
        return result, consumer.queue.qsize()

    assert asyncio.run(scenario()) == (None, 1)


def test_source_propagates_consumer_failures():
    async def scenario():
        await KafkaCommandSource(FailingConsumer(), asyncio.Event()).get()

    with pytest.raises(ConnectionError):
        asyncio.run(scenario())


def test_publisher_sends_json_keyed_by_instrument():
    producer = FakeProducer()
    event = OrderAccepted(instrument="VALE3", sequence=1, order_id="a")

    asyncio.run(KafkaEventPublisher(producer, "trades").publish(event))

    [(topic, value, key)] = producer.sent
    assert topic == "trades"
    assert key == b"VALE3"
    assert json.loads(value) == {
        "type": "order_accepted",
        "instrument": "VALE3",
        "sequence": 1,
        "order_id": "a",
    }
