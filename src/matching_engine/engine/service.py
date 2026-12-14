from matching_engine.engine.engine import MatchingEngine
from matching_engine.engine.ports import CommandSource, EventPublisher


class MatchingEngineService:
    def __init__(
        self,
        engine: MatchingEngine,
        source: CommandSource,
        publisher: EventPublisher,
    ) -> None:
        self._engine = engine
        self._source = source
        self._publisher = publisher
        self._processed = 0

    @property
    def processed_commands(self) -> int:
        return self._processed

    async def run(self) -> None:
        while (command := await self._source.get()) is not None:
            for event in self._engine.handle(command):
                await self._publisher.publish(event)
            self._processed += 1
