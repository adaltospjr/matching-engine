import asyncio

import pytest

from matching_engine.engine.engine import MatchingEngine
from matching_engine.engine.in_memory import InMemoryCommandQueue, InMemoryEventPublisher
from matching_engine.engine.messages import (
    CancelOrder,
    Command,
    NewOrder,
    OrderAccepted,
    OrderCancelled,
    OrderRejected,
    TradeExecuted,
)
from matching_engine.engine.service import MatchingEngineService
from matching_engine.order_book.order import OrderType, Side


def limit(order_id: str, side: Side, quantity: int, price: int) -> NewOrder:
    return NewOrder(
        instrument="PETR4",
        order_id=order_id,
        client_order_id=f"c-{order_id}",
        side=side,
        order_type=OrderType.LIMIT,
        quantity=quantity,
        price=price,
    )


async def run_service(commands: list[Command]) -> tuple[MatchingEngineService, list]:
    queue = InMemoryCommandQueue()
    publisher = InMemoryEventPublisher()
    service = MatchingEngineService(MatchingEngine(), queue, publisher)
    for command in commands:
        await queue.put(command)
    await queue.close()
    await service.run()
    return service, publisher.events


def test_service_consumes_queue_and_publishes_engine_events_in_order():
    commands = [
        limit("sell1", Side.SELL, quantity=100, price=3250),
        limit("buy1", Side.BUY, quantity=60, price=3250),
        CancelOrder(instrument="PETR4", order_id="sell1"),
    ]

    service, events = asyncio.run(run_service(commands))

    assert service.processed_commands == 3
    assert events[0] == OrderAccepted(instrument="PETR4", sequence=1, order_id="sell1")
    assert events[1] == OrderAccepted(instrument="PETR4", sequence=2, order_id="buy1")
    assert isinstance(events[2], TradeExecuted)
    assert events[2].trade.quantity == 60
    assert events[3] == OrderCancelled(
        instrument="PETR4", sequence=4, order_id="sell1", remaining_quantity=40
    )


def test_service_publishes_exactly_what_the_engine_returns():
    commands = [
        limit("sell1", Side.SELL, quantity=100, price=3250),
        limit("sell2", Side.SELL, quantity=50, price=3240),
        limit("buy1", Side.BUY, quantity=120, price=3250),
        CancelOrder(instrument="PETR4", order_id="nao-existe"),
    ]
    reference = MatchingEngine()
    expected = [event for command in commands for event in reference.handle(command)]

    _, events = asyncio.run(run_service(commands))

    assert events == expected


def test_service_publishes_rejections_and_keeps_running():
    commands = [
        CancelOrder(instrument="PETR4", order_id="x"),
        limit("buy1", Side.BUY, quantity=10, price=3200),
    ]

    service, events = asyncio.run(run_service(commands))

    assert service.processed_commands == 2
    assert isinstance(events[0], OrderRejected)
    assert events[1] == OrderAccepted(instrument="PETR4", sequence=2, order_id="buy1")


def test_service_stops_on_end_of_stream_without_commands():
    service, events = asyncio.run(run_service([]))

    assert service.processed_commands == 0
    assert events == []


def test_service_consumes_commands_produced_while_it_runs():
    async def scenario():
        queue = InMemoryCommandQueue()
        publisher = InMemoryEventPublisher()
        service = MatchingEngineService(MatchingEngine(), queue, publisher)
        consumer = asyncio.create_task(service.run())

        await queue.put(limit("sell1", Side.SELL, quantity=100, price=3250))
        await asyncio.sleep(0)
        await queue.put(limit("buy1", Side.BUY, quantity=100, price=3250))
        await queue.close()
        await asyncio.wait_for(consumer, timeout=1)
        return publisher.events

    events = asyncio.run(scenario())

    assert [type(e) for e in events] == [OrderAccepted, OrderAccepted, TradeExecuted]


def test_unexpected_engine_error_stops_the_service():
    class BrokenEngine(MatchingEngine):
        def handle(self, command):
            raise RuntimeError("boom")

    async def scenario():
        queue = InMemoryCommandQueue()
        service = MatchingEngineService(BrokenEngine(), queue, InMemoryEventPublisher())
        await queue.put(CancelOrder(instrument="PETR4", order_id="x"))
        await queue.close()
        await service.run()

    with pytest.raises(RuntimeError, match="boom"):
        asyncio.run(scenario())
