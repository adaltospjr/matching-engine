import asyncio
import json
import logging
from typing import Any, Protocol

from matching_engine.engine.codec import CommandDecodeError, decode_command, encode_event
from matching_engine.engine.messages import Command, Event

logger = logging.getLogger(__name__)


class ConsumerRecord(Protocol):
    topic: str
    partition: int
    offset: int
    value: bytes | None


class Consumer(Protocol):
    async def getone(self) -> Any: ...


class Producer(Protocol):
    async def send_and_wait(self, topic: str, value: bytes, key: bytes) -> Any: ...


class KafkaCommandSource:
    def __init__(self, consumer: Consumer, stopping: asyncio.Event) -> None:
        self._consumer = consumer
        self._stopping = stopping

    async def get(self) -> Command | None:
        while (record := await self._next_record()) is not None:
            command = self._decode(record)
            if command is not None:
                return command
        return None

    async def _next_record(self) -> ConsumerRecord | None:
        if self._stopping.is_set():
            return None
        fetch = asyncio.ensure_future(self._consumer.getone())
        stop = asyncio.ensure_future(self._stopping.wait())
        try:
            await asyncio.wait({fetch, stop}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in (fetch, stop):
                if not task.done():
                    task.cancel()
        if self._stopping.is_set():
            return None
        return fetch.result()

    @staticmethod
    def _decode(record: ConsumerRecord) -> Command | None:
        try:
            if record.value is None:
                raise CommandDecodeError("empty message")
            return decode_command(json.loads(record.value))
        except (UnicodeDecodeError, json.JSONDecodeError, CommandDecodeError) as error:
            logger.warning(
                "skipping invalid command at %s[%d]@%d: %s",
                record.topic,
                record.partition,
                record.offset,
                error,
            )
            return None


class KafkaEventPublisher:
    def __init__(self, producer: Producer, topic: str) -> None:
        self._producer = producer
        self._topic = topic

    async def publish(self, event: Event) -> None:
        await self._producer.send_and_wait(
            self._topic,
            value=json.dumps(encode_event(event)).encode(),
            key=event.instrument.encode(),
        )
