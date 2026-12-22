"""Análisis aislado en un proceso hijo (F6b-1 D2, ADR 0015 punto 5): límites de memoria, CPU y
salida, y errores sin valores de registros (sin BD)."""

import json
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from rastro_api.core.datasets.child import ParseFailed, ParseJob, run_parser
from tests.dataset_fixtures import CSV, write_package


@pytest.fixture(autouse=True)
async def clean() -> AsyncIterator[None]:
    """Sin Postgres ni Redis."""
    yield


def _job(tmp: Path, behavior: str = "ok", **over: object) -> ParseJob:
    pkg = write_package(tmp / "plugins")
    data = tmp / "l.csv"
    data.write_text(CSV, encoding="utf-8")
    base: dict[str, object] = {
        "package_dir": str(pkg),
        "parser": "datasets/lista.py:parse",
        "files": {"https://lista.example/l.csv": str(data)},
        "settings": {"behavior": behavior},
        "partition": None,
        "out": str(tmp / "out.jsonl"),
        "max_records": 100,
        "mem_mb": 512,
        "cpu_seconds": 20,
        "max_output_bytes": 1024 * 1024,
    }
    base.update(over)
    return ParseJob(**base)  # type: ignore[arg-type]


async def test_parses_to_json_lines(tmp_path: Path) -> None:
    out = await run_parser(_job(tmp_path), timeout=30)
    lines = [json.loads(x) for x in out.read_text().splitlines()]
    assert [x["key"] for x in lines] == ["a1", "a2"]
    assert lines[0]["aliases"] == ["Ana P. García"]
    assert lines[0]["kind"] == "person"


async def test_memory_hog_dies(tmp_path: Path) -> None:
    with pytest.raises(ParseFailed, match="memoria"):
        await run_parser(_job(tmp_path, "oom"), timeout=30)


async def test_infinite_loop_is_killed_by_deadline(tmp_path: Path) -> None:
    with pytest.raises(ParseFailed, match="plazo"):
        await run_parser(_job(tmp_path, "loop"), timeout=2)


async def test_infinite_loop_is_killed_by_cpu_limit(tmp_path: Path) -> None:
    with pytest.raises(ParseFailed, match="CPU"):
        await run_parser(_job(tmp_path, "loop", cpu_seconds=1), timeout=30)


async def test_exception_message_does_not_leak_values(tmp_path: Path) -> None:
    with pytest.raises(ParseFailed) as info:
        await run_parser(_job(tmp_path, "raise"), timeout=30)
    assert "ValueError" in str(info.value)
    assert "12345" not in str(info.value)


async def test_too_many_records_stops_child(tmp_path: Path) -> None:
    with pytest.raises(ParseFailed, match="más de 10 registros"):
        await run_parser(_job(tmp_path, "many", max_records=10), timeout=30)


async def test_endless_printing_is_capped(tmp_path: Path) -> None:
    with pytest.raises(ParseFailed):
        await run_parser(_job(tmp_path, "noise", max_output_bytes=256 * 1024), timeout=30)
    assert not (tmp_path / "out.jsonl.err").exists()


async def test_missing_parser(tmp_path: Path) -> None:
    with pytest.raises(ParseFailed, match="no se pudo cargar"):
        await run_parser(_job(tmp_path, parser="datasets/nada.py:parse"), timeout=30)
