"""Serviço do Matching Engine: liga uma fonte de comandos ao engine e a um publisher.

O loop é deliberadamente sequencial: um comando por vez, e os eventos dele
são todos publicados antes de ler o próximo. Isso mantém o processamento
determinístico (seção 2 da especificação), já que nunca há dois comandos
sendo processados ao mesmo tempo.
"""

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
        """Consome comandos até a fonte sinalizar fim do fluxo (`None`).

        Erros de negócio já viram `OrderRejected` dentro do engine. Qualquer
        outra exceção indica um bug ou estado inconsistente e é propagada:
        seguir processando poderia divergir o book de forma silenciosa.
        """
        while (command := await self._source.get()) is not None:
            for event in self._engine.handle(command):
                await self._publisher.publish(event)
            self._processed += 1
