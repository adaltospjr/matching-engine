"""Processo do Matching Engine rodando isolado (Sprint 3).

Monta o pipeline completo sem infraestrutura externa:

    linhas JSON (arquivo ou stdin)
        -> produtor -> InMemoryCommandQueue
        -> MatchingEngineService -> MatchingEngine
        -> JsonLinesEventPublisher -> stdout

Produtor e serviço rodam como tarefas concorrentes ligadas por uma fila
limitada, como acontecerá com o Kafka na Sprint 4: o produtor só avança
quando há espaço na fila (backpressure), e o serviço processa um comando
por vez, na ordem de chegada.

Formato de entrada: um comando JSON por linha (ver `engine/codec.py`).
Linhas vazias e linhas iniciadas por `#` são ignoradas. Linhas inválidas
são reportadas no stderr e descartadas, sem derrubar o processo.
"""

import argparse
import asyncio
import json
import sys
from collections.abc import Iterable, Sequence
from typing import TextIO

from matching_engine.engine.codec import CommandDecodeError, decode_command, encode_event
from matching_engine.engine.engine import MatchingEngine
from matching_engine.engine.in_memory import InMemoryCommandQueue
from matching_engine.engine.messages import Event
from matching_engine.engine.service import MatchingEngineService

EXIT_OK = 0
EXIT_INVALID_INPUT = 1
EXIT_USAGE = 2


class JsonLinesEventPublisher:
    """Publisher que escreve cada evento como uma linha JSON."""

    def __init__(self, stream: TextIO) -> None:
        self._stream = stream

    async def publish(self, event: Event) -> None:
        self._stream.write(json.dumps(encode_event(event)) + "\n")
        self._stream.flush()


async def run(
    lines: Iterable[str],
    out: TextIO,
    err: TextIO,
    queue_size: int = 1024,
) -> int:
    """Processa os comandos de `lines` e devolve o código de saída do processo."""
    queue = InMemoryCommandQueue(maxsize=queue_size)
    service = MatchingEngineService(MatchingEngine(), queue, JsonLinesEventPublisher(out))
    invalid_lines = 0

    async def produce() -> None:
        nonlocal invalid_lines
        for line_number, line in enumerate(lines, start=1):
            text = line.strip()
            if not text or text.startswith("#"):
                continue
            try:
                command = decode_command(json.loads(text))
            except (json.JSONDecodeError, CommandDecodeError) as error:
                invalid_lines += 1
                print(f"line {line_number}: invalid command: {error}", file=err)
                continue
            await queue.put(command)
        # Fecha só no caminho feliz: se o serviço falhar, o TaskGroup cancela
        # o produtor, e esperar espaço numa fila cheia travaria o encerramento.
        await queue.close()

    async with asyncio.TaskGroup() as group:
        group.create_task(produce())
        group.create_task(service.run())

    return EXIT_INVALID_INPUT if invalid_lines else EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m matching_engine",
        description="Run the matching engine over a JSON Lines stream of commands.",
    )
    parser.add_argument(
        "input",
        nargs="?",
        default="-",
        help="file with one JSON command per line (default: stdin)",
    )
    args = parser.parse_args(argv)

    if args.input == "-":
        return asyncio.run(run(sys.stdin, sys.stdout, sys.stderr))

    try:
        source = open(args.input, encoding="utf-8")
    except OSError as error:
        print(f"cannot read {args.input}: {error.strerror}", file=sys.stderr)
        return EXIT_USAGE

    with source:
        return asyncio.run(run(source, sys.stdout, sys.stderr))
