"""Testes de ponta a ponta do processo isolado (Sprint 3).

Exercitam o caminho completo: linhas JSON -> fila em memória -> serviço ->
engine -> order book -> eventos JSON.
"""

import asyncio
import io
import json
import os
import subprocess
import sys
from pathlib import Path

from matching_engine.app import EXIT_INVALID_INPUT, EXIT_OK, EXIT_USAGE, main, run

SRC = Path(__file__).resolve().parent.parent / "src"


def run_lines(lines: list[str], queue_size: int = 1024) -> tuple[int, list[dict], str]:
    out, err = io.StringIO(), io.StringIO()
    code = asyncio.run(run(lines, out, err, queue_size=queue_size))
    events = [json.loads(line) for line in out.getvalue().splitlines()]
    return code, events, err.getvalue()


def order(order_id: str, side: str, quantity: int, price: int) -> str:
    return json.dumps(
        {
            "type": "new_order",
            "instrument": "PETR4",
            "order_id": order_id,
            "client_order_id": f"c-{order_id}",
            "side": side,
            "order_type": "limit",
            "quantity": quantity,
            "price": price,
        }
    )


def run_process(*args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    # PYTHONPATH explícito: o teste roda o processo real sem depender de o
    # pacote estar instalado no ambiente.
    env = {**os.environ, "PYTHONPATH": str(SRC)}
    return subprocess.run(
        [sys.executable, "-m", "matching_engine", *args],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
        env=env,
    )


def test_reads_commands_from_stdin():
    stdin = "\n".join([order("s1", "sell", 10, 3250), order("b1", "buy", 10, 3250)])

    result = run_process(stdin=stdin)

    assert result.returncode == EXIT_OK
    types = [json.loads(line)["type"] for line in result.stdout.splitlines()]
    assert types == ["order_accepted", "order_accepted", "trade_executed"]


def test_missing_input_file_is_a_usage_error(tmp_path, capsys):
    code = main([str(tmp_path / "missing.jsonl")])

    assert code == EXIT_USAGE
    assert "cannot read" in capsys.readouterr().err


def test_comments_and_blank_lines_are_ignored():
    code, events, err = run_lines(["# comentário", "", "   ", order("b1", "buy", 10, 3200)])

    assert code == EXIT_OK
    assert err == ""
    assert [e["order_id"] for e in events] == ["b1"]


def test_invalid_lines_are_reported_and_skipped_without_stopping_the_stream():
    lines = [
        order("s1", "sell", 10, 3250),
        "{not json",
        '{"type": "new_order", "instrument": "PETR4"}',
        order("b1", "buy", 10, 3250),
    ]

    code, events, err = run_lines(lines)

    assert code == EXIT_INVALID_INPUT
    assert "line 2: invalid command" in err
    assert "line 3: invalid command: missing field" in err
    assert [e["type"] for e in events] == ["order_accepted", "order_accepted", "trade_executed"]
    # Linha inválida não consome número de sequência.
    assert [e["sequence"] for e in events] == [1, 2, 3]


def test_bounded_queue_applies_backpressure_without_losing_or_reordering_commands():
    lines = [order(f"b{i}", "buy", 1, 3000 + i) for i in range(200)]

    code, events, _ = run_lines(lines, queue_size=1)

    assert code == EXIT_OK
    assert [e["order_id"] for e in events] == [f"b{i}" for i in range(200)]
    assert [e["sequence"] for e in events] == list(range(1, 201))
