import asyncio
import logging
import os
import signal
import sys
from collections.abc import Mapping
from dataclasses import dataclass

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer

from matching_engine.engine.engine import MatchingEngine
from matching_engine.engine.kafka_adapters import KafkaCommandSource, KafkaEventPublisher
from matching_engine.engine.service import MatchingEngineService

logger = logging.getLogger("matching_engine")


class MissingTopicError(RuntimeError):
    pass


@dataclass(frozen=True)
class KafkaSettings:
    bootstrap_servers: str = "localhost:9092"
    orders_topic: str = "orders"
    trades_topic: str = "trades"

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "KafkaSettings":
        defaults = cls()
        return cls(
            bootstrap_servers=env.get("KAFKA_BOOTSTRAP_SERVERS", defaults.bootstrap_servers),
            orders_topic=env.get("KAFKA_ORDERS_TOPIC", defaults.orders_topic),
            trades_topic=env.get("KAFKA_TRADES_TOPIC", defaults.trades_topic),
        )


async def run(settings: KafkaSettings, stopping: asyncio.Event) -> int:
    consumer = AIOKafkaConsumer(
        bootstrap_servers=settings.bootstrap_servers,
        group_id=None,
        auto_offset_reset="earliest",
        enable_auto_commit=False,
    )
    producer = AIOKafkaProducer(
        bootstrap_servers=settings.bootstrap_servers,
        acks="all",
        enable_idempotence=True,
    )

    await producer.start()
    try:
        await consumer.start()
        try:
            await _ensure_topics_exist(consumer, settings)
            consumer.subscribe([settings.orders_topic])
            service = MatchingEngineService(
                MatchingEngine(),
                KafkaCommandSource(consumer, stopping),
                KafkaEventPublisher(producer, settings.trades_topic),
            )
            logger.info(
                "consuming %s and publishing %s at %s",
                settings.orders_topic,
                settings.trades_topic,
                settings.bootstrap_servers,
            )
            await service.run()
            logger.info("stopped after %d commands", service.processed_commands)
            return service.processed_commands
        finally:
            await consumer.stop()
    finally:
        await producer.stop()


async def _ensure_topics_exist(consumer: AIOKafkaConsumer, settings: KafkaSettings) -> None:
    existing = await consumer.topics()
    missing = sorted({settings.orders_topic, settings.trades_topic} - existing)
    if missing:
        raise MissingTopicError(
            f"missing Kafka topics: {', '.join(missing)} (run: docker compose up -d)"
        )


async def _serve(settings: KafkaSettings) -> None:
    stopping = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stopping.set)
    await run(settings, stopping)


def main() -> int:
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    try:
        asyncio.run(_serve(KafkaSettings.from_env()))
    except MissingTopicError as error:
        logger.error("%s", error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
