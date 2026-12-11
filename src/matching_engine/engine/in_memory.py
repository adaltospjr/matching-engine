"""Adaptadores em memória para os ports do Matching Engine.

Substituem o Kafka nesta etapa (Sprint 3): o serviço roda isolado,
consumindo comandos de uma fila local e publicando eventos em memória.
Na Sprint 4 serão trocados por adaptadores Kafka que implementam os
mesmos protocolos de `ports.py`, sem mudança no serviço.
"""

import asyncio
from typing import Final

from matching_engine.engine.messages import Command, Event

_END_OF_STREAM: Final = object()


class QueueClosedError(RuntimeError):
    """Levantada ao tentar enfileirar um comando numa fila já fechada."""


class InMemoryCommandQueue:
    """Fila FIFO de comandos que implementa `CommandSource`.

    Ordem estrita: os comandos saem na mesma ordem em que entraram, o que
    simula a garantia de uma partição Kafka (seção 8 da especificação).

    `close()` sinaliza fim do fluxo: os comandos já enfileirados continuam
    sendo entregues e, depois deles, `get()` passa a retornar `None`.
    """

    def __init__(self, maxsize: int = 0) -> None:
        self._queue: asyncio.Queue[object] = asyncio.Queue(maxsize=maxsize)
        self._closed = False
        self._drained = False

    @property
    def closed(self) -> bool:
        return self._closed

    async def put(self, command: Command) -> None:
        if self._closed:
            raise QueueClosedError("cannot put a command into a closed queue")
        await self._queue.put(command)

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        await self._queue.put(_END_OF_STREAM)

    async def get(self) -> Command | None:
        if self._drained:
            return None
        item = await self._queue.get()
        if item is _END_OF_STREAM:
            self._drained = True
            return None
        return item  # type: ignore[return-value]


class InMemoryEventPublisher:
    """Publisher que implementa `EventPublisher` guardando os eventos em ordem."""

    def __init__(self) -> None:
        self._events: list[Event] = []

    @property
    def events(self) -> list[Event]:
        return list(self._events)

    async def publish(self, event: Event) -> None:
        self._events.append(event)
