import asyncio

import pytest

from matching_engine.engine.in_memory import (
    InMemoryCommandQueue,
    InMemoryEventPublisher,
    QueueClosedError,
)
from matching_engine.engine.messages import CancelOrder, OrderAccepted


def cancel(order_id: str) -> CancelOrder:
    return CancelOrder(instrument="PETR4", order_id=order_id)


def test_queue_delivers_commands_in_fifo_order():
    async def scenario():
        queue = InMemoryCommandQueue()
        for order_id in ("a", "b", "c"):
            await queue.put(cancel(order_id))
        return [await queue.get() for _ in range(3)]

    assert asyncio.run(scenario()) == [cancel("a"), cancel("b"), cancel("c")]


def test_close_drains_pending_commands_before_signalling_end_of_stream():
    async def scenario():
        queue = InMemoryCommandQueue()
        await queue.put(cancel("a"))
        await queue.close()
        return [await queue.get(), await queue.get(), await queue.get()]

    assert asyncio.run(scenario()) == [cancel("a"), None, None]


def test_put_after_close_is_refused():
    async def scenario():
        queue = InMemoryCommandQueue()
        await queue.close()
        await queue.put(cancel("a"))

    with pytest.raises(QueueClosedError):
        asyncio.run(scenario())


def test_close_is_idempotent():
    async def scenario():
        queue = InMemoryCommandQueue()
        await queue.close()
        await queue.close()
        return queue.closed, await queue.get()

    assert asyncio.run(scenario()) == (True, None)


def test_get_waits_until_a_command_arrives():
    async def scenario():
        queue = InMemoryCommandQueue()
        consumer = asyncio.create_task(queue.get())
        await asyncio.sleep(0)
        assert not consumer.done()
        await queue.put(cancel("a"))
        return await asyncio.wait_for(consumer, timeout=1)

    assert asyncio.run(scenario()) == cancel("a")


def test_publisher_keeps_events_in_publish_order():
    async def scenario():
        publisher = InMemoryEventPublisher()
        first = OrderAccepted(instrument="PETR4", sequence=1, order_id="a")
        second = OrderAccepted(instrument="PETR4", sequence=2, order_id="b")
        await publisher.publish(first)
        await publisher.publish(second)
        return publisher.events, [first, second]

    published, expected = asyncio.run(scenario())
    assert published == expected
