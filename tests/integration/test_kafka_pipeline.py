import asyncio
import json
import os
import socket
import uuid
from contextlib import asynccontextmanager

import pytest
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from aiokafka.admin import AIOKafkaAdminClient, NewTopic

from matching_engine.engine.codec import encode_command
from matching_engine.engine.messages import CancelOrder, Command, NewOrder
from matching_engine.kafka_app import KafkaSettings, MissingTopicError, run
from matching_engine.order_book.order import OrderType, Side

BOOTSTRAP = os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
TIMEOUT = 30


def kafka_is_reachable() -> bool:
    host, _, port = BOOTSTRAP.rpartition(":")
    try:
        with socket.create_connection((host, int(port)), timeout=1):
            return True
    except OSError:
        return False


pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not kafka_is_reachable(), reason=f"Kafka not reachable at {BOOTSTRAP}"),
]


def limit(order_id: str, side: Side, price: int, instrument: str = "PETR4") -> NewOrder:
    return NewOrder(
        instrument=instrument,
        order_id=order_id,
        client_order_id=f"c-{order_id}",
        side=side,
        order_type=OrderType.LIMIT,
        quantity=100,
        price=price,
    )


@asynccontextmanager
async def isolated_topics():
    suffix = uuid.uuid4().hex[:8]
    settings = KafkaSettings(
        bootstrap_servers=BOOTSTRAP,
        orders_topic=f"orders-test-{suffix}",
        trades_topic=f"trades-test-{suffix}",
    )
    names = [settings.orders_topic, settings.trades_topic]
    admin = AIOKafkaAdminClient(bootstrap_servers=BOOTSTRAP)
    await admin.start()
    try:
        await admin.create_topics(
            [NewTopic(name, num_partitions=3, replication_factor=1) for name in names]
        )
        yield settings
    finally:
        await admin.delete_topics(names)
        await admin.close()


async def produce(settings: KafkaSettings, messages: list[tuple[bytes, bytes]]) -> None:
    producer = AIOKafkaProducer(bootstrap_servers=BOOTSTRAP)
    await producer.start()
    try:
        for key, value in messages:
            await producer.send_and_wait(settings.orders_topic, value=value, key=key)
    finally:
        await producer.stop()


def as_message(command: Command) -> tuple[bytes, bytes]:
    return command.instrument.encode(), json.dumps(encode_command(command)).encode()


async def read_events(settings: KafkaSettings, count: int) -> list[tuple[str, int, dict]]:
    consumer = AIOKafkaConsumer(
        settings.trades_topic,
        bootstrap_servers=BOOTSTRAP,
        group_id=None,
        auto_offset_reset="earliest",
    )
    await consumer.start()
    events: list[tuple[str, int, dict]] = []
    try:
        async with asyncio.timeout(TIMEOUT):
            while len(events) < count:
                batch = await consumer.getmany(timeout_ms=500)
                for partition, records in batch.items():
                    events += [
                        (r.key.decode(), partition.partition, json.loads(r.value))
                        for r in records
                    ]
    finally:
        await consumer.stop()
    return events


async def run_engine_until(settings: KafkaSettings, expected_events: int) -> list:
    stopping = asyncio.Event()
    engine = asyncio.create_task(run(settings, stopping))
    try:
        events = await read_events(settings, expected_events)
    finally:
        stopping.set()
        await asyncio.wait_for(engine, timeout=TIMEOUT)
    return events


def by_instrument(events: list[tuple[str, int, dict]], instrument: str) -> list[dict]:
    return sorted(
        (payload for key, _, payload in events if key == instrument),
        key=lambda payload: payload["sequence"],
    )


def test_engine_consumes_orders_and_publishes_results_to_trades():
    async def scenario():
        async with isolated_topics() as settings:
            await produce(
                settings,
                [
                    as_message(limit("sell1", Side.SELL, 3250)),
                    (b"PETR4", b"{not json"),
                    as_message(limit("v-buy1", Side.BUY, 6000, instrument="VALE3")),
                    as_message(limit("buy1", Side.BUY, 3250)),
                    as_message(CancelOrder(instrument="PETR4", order_id="sell1")),
                ],
            )
            return await run_engine_until(settings, expected_events=5)

    events = asyncio.run(scenario())

    petr4 = by_instrument(events, "PETR4")
    assert [e["type"] for e in petr4] == [
        "order_accepted",
        "order_accepted",
        "trade_executed",
        "order_rejected",
    ]
    assert [e["sequence"] for e in petr4] == [1, 2, 3, 4]
    assert petr4[2]["buy_order_id"] == "buy1"
    assert petr4[2]["sell_order_id"] == "sell1"
    assert petr4[3]["reason"] == "order sell1 not found"

    assert by_instrument(events, "VALE3") == [
        {"type": "order_accepted", "instrument": "VALE3", "sequence": 1, "order_id": "v-buy1"}
    ]

    assert all(key == payload["instrument"] for key, _, payload in events)
    assert len({p for key, p, _ in events if key == "PETR4"}) == 1


def test_restart_replays_orders_and_republishes_identical_events():
    async def scenario():
        async with isolated_topics() as settings:
            await produce(
                settings,
                [
                    as_message(limit("sell1", Side.SELL, 3250)),
                    as_message(limit("buy1", Side.BUY, 3250)),
                ],
            )
            first = await run_engine_until(settings, expected_events=3)
            both = await run_engine_until(settings, expected_events=6)
            return first, both

    first, both = asyncio.run(scenario())

    first_run = by_instrument(first, "PETR4")
    replayed = by_instrument(both, "PETR4")
    assert [e["sequence"] for e in first_run] == [1, 2, 3]
    assert replayed[0::2] == first_run
    assert replayed[1::2] == first_run


def test_engine_refuses_to_start_without_its_topics():
    settings = KafkaSettings(
        bootstrap_servers=BOOTSTRAP,
        orders_topic=f"missing-{uuid.uuid4().hex[:8]}",
        trades_topic="trades",
    )

    with pytest.raises(MissingTopicError, match="missing Kafka topics"):
        asyncio.run(asyncio.wait_for(run(settings, asyncio.Event()), timeout=TIMEOUT))
