"""F8-07 (F8-PLAN D4): el análisis de una importación corre en un proceso hijo con plazo y tope
de memoria; si se pasa, se mata y el error es claro. Sin BD."""

import asyncio
import math
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from rastro_api.core.catalog.service import default_plugins_dir
from rastro_api.core.formats.registry import load_format_registry
from rastro_api.core.imports import parse_run
from rastro_api.core.imports.parse_run import (
    ParseKilled,
    ParserCrashed,
    ParseTimeout,
    parse_isolated,
)
from rastro_api.core.imports.parse_wire import BadOutput, decode, encode
from rastro_sdk.formats import ImportSource
from rastro_sdk.read_errors import FormatError
from tests.import_child_fixtures import write_format_package
from tests.test_imports_api import CSV, MAPPING


@pytest.fixture(autouse=True)
async def clean() -> AsyncIterator[None]:
    """Sin Postgres ni Redis."""
    yield


async def _run(tmp: Path, body: bytes, **over: Any) -> Any:
    args: dict[str, Any] = {
        "plugins_dir": write_format_package(tmp / "plugins"),
        "format_id": "ftest.hostil",
        "data": body,
        "filename": "x.hostil",
        "mapping": None,
        "options": {},
        "timeout": 30,
        "mem_mb": 384,
        "max_output_bytes": 8 * 1024 * 1024,
        "tmp_dir": str(tmp),
    }
    args.update(over)
    return await parse_isolated(**args)


def _left(tmp: Path) -> list[Path]:
    return list(tmp.glob("rastro-import-*"))


async def test_un_analizador_que_no_vuelve_se_mata_al_vencer_el_plazo(tmp_path: Path) -> None:
    start = time.monotonic()
    with pytest.raises(ParseTimeout, match="tarda demasiado"):
        await _run(tmp_path, b"hang", timeout=1.5)
    assert time.monotonic() - start < 15
    assert _left(tmp_path) == []  # los temporales se borran


async def test_un_bucle_de_cpu_tambien_se_mata(tmp_path: Path) -> None:
    with pytest.raises(ParseTimeout):
        await _run(tmp_path, b"spin", timeout=1.5)


async def test_el_que_se_come_la_memoria_muere_con_su_tope(tmp_path: Path) -> None:
    with pytest.raises(ParseKilled, match="memoria"):
        await _run(tmp_path, b"oom", mem_mb=384)


async def test_el_que_escribe_sin_fin_no_llena_nada(tmp_path: Path) -> None:
    with pytest.raises((ParseKilled, ParseTimeout)):
        await _run(tmp_path, b"noise", timeout=10, max_output_bytes=1024 * 1024)
    assert _left(tmp_path) == []


async def test_format_error_vuelve_con_su_codigo_y_mensaje(tmp_path: Path) -> None:
    with pytest.raises(FormatError) as exc:
        await _run(tmp_path, b"format")
    assert exc.value.code == "zip_bomb" and "demasiado" in exc.value.message


async def test_un_fallo_inesperado_solo_da_el_tipo(tmp_path: Path) -> None:
    with pytest.raises(ParserCrashed) as exc:
        await _run(tmp_path, b"crash")
    assert str(exc.value) == "KeyError"
    assert "secreto" not in str(exc.value)


async def test_formato_que_no_existe(tmp_path: Path) -> None:
    with pytest.raises(FormatError) as exc:
        await _run(tmp_path, b"ok", format_id="ftest.otro")
    assert exc.value.code == "unsupported_format"


async def test_cancelar_mata_al_hijo(tmp_path: Path) -> None:
    task = asyncio.ensure_future(_run(tmp_path, b"hang", timeout=60))
    await asyncio.sleep(1.5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0.2)
    assert _left(tmp_path) == []


async def test_lo_leido_llega_igual_que_en_el_mismo_proceso(tmp_path: Path) -> None:
    got = await _run(tmp_path, b"ok")
    [a, b] = got.entities
    assert math.isnan(a.x) and a.properties == {"n": 1, "f": 1.5, "l": [1, "x"]}
    assert (a.ref, a.value, a.row, a.bookmark, b.value) == ("a", "a.example", 1, "red", "b.example")
    assert got.links[0].count == 3 and got.links[0].label == "ab"
    assert got.evidences == {"0" * 64: b"\x00\xffcuerpo"}
    assert got.warnings == ["aviso"] and got.skipped[0].row == 3
    assert got.types_schema == [{"id": "x.Tipo"}]


async def test_csv_de_core_da_lo_mismo_que_antes(tmp_path: Path) -> None:
    spec = load_format_registry().importers["core.table"]
    data = CSV.encode("latin-1")
    before = spec.parse(ImportSource(data, "datos.csv", MAPPING, {}))
    after = await parse_isolated(
        plugins_dir=default_plugins_dir(),
        format_id="core.table",
        data=data,
        filename="datos.csv",
        mapping=MAPPING,
        options={},
        timeout=60,
        mem_mb=1024,
        max_output_bytes=parse_run.output_cap(1024),
    )
    assert after == before


def test_la_salida_mal_formada_se_rechaza() -> None:
    for bad in ('{"k":"e","ref":1}', '{"k":"e","ref":"a","type_id":"t","value":"v","zz":1}',
                '{"k":"v","sha":"a","b64":"%%%"}', '{"k":"?"}', "[1]", "no json"):  # fmt: skip
        with pytest.raises(BadOutput):
            decode([bad])


def test_ida_y_vuelta_del_formato_de_intercambio() -> None:
    spec = load_format_registry().importers["core.table"]
    g = spec.parse(ImportSource(CSV.encode("latin-1"), "datos.csv", MAPPING, {}))
    assert decode(encode(g)) == g
