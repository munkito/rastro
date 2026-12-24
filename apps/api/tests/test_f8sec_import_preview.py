"""Escaneo de F8 (F6, F32, F33): la vista previa de una subida no se lee dentro de la API. Corre
en un proceso hijo con plazo y tope de memoria, como el análisis del worker; si se pasa, el
hijo muere y la API contesta 422. Con un fichero normal, la vista previa es la misma."""

import asyncio
import time
from collections.abc import AsyncIterator
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest

from rastro_api.core.catalog.service import default_plugins_dir
from rastro_api.core.formats.registry import load_format_registry
from rastro_api.core.imports import jobs, limits, parse_run
from rastro_sdk.formats import ImporterSpec, ImportSource
from tests.import_child_fixtures import write_format_package
from tests.test_imports_api import CSV


def _left(tmp: Path) -> list[Path]:
    return list(tmp.glob("rastro-import-*"))


@pytest.fixture(autouse=True)
async def clean(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    """Sin Postgres ni Redis; huecos y puerta nuevos en cada prueba."""
    monkeypatch.setattr(limits, "gate", limits.Gate())
    monkeypatch.setattr(jobs.limits, "gate", limits.gate)
    monkeypatch.setattr(jobs, "_PREVIEW_SLOTS", asyncio.Semaphore(jobs.PREVIEW_CONCURRENCY))
    yield


def _hostile(tmp: Path) -> tuple[ImporterSpec, Path]:
    root = write_format_package(tmp / "plugins")
    return load_format_registry(root).importers["ftest.hostil"], root


async def _pv(spec: ImporterSpec, root: Path, body: bytes, name: str = "x.hostil") -> Any:
    return await jobs.preview(spec, body, name, {}, "u1", plugins_dir=root)


async def test_la_vista_previa_de_un_csv_es_la_misma_que_en_el_proceso() -> None:
    spec = load_format_registry().importers["core.table"]
    data = CSV.encode("latin-1")
    assert spec.preview_func is not None
    before = asdict(spec.preview_func(ImportSource(data, "datos.csv", None, {})))
    got = await jobs.preview(spec, data, "datos.csv", {}, "u1", plugins_dir=default_plugins_dir())
    assert got == before


async def test_la_que_se_come_la_memoria_muere_sin_tumbar_la_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(jobs, "preview_mem_mb", lambda: 256)
    spec, root = _hostile(tmp_path)
    with pytest.raises(jobs.ImportRejected) as exc:
        await _pv(spec, root, b"oom")
    assert exc.value.status == 422 and "memoria" in exc.value.detail
    assert await _pv(spec, root, b"ok")  # la API sigue y el hueco quedó libre
    assert not limits.gate.previews


async def test_la_que_no_vuelve_se_mata_al_vencer_el_plazo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(jobs, "PREVIEW_TIMEOUT", 1.5)
    spec, root = _hostile(tmp_path)
    start = time.monotonic()
    with pytest.raises(jobs.ImportRejected) as exc:
        await _pv(spec, root, b"hang")
    assert exc.value.code == "preview_timeout"
    assert time.monotonic() - start < 15
    # el hijo está muerto: su hueco ya está libre, no hay hilo que siga trabajando
    assert not jobs._PREVIEW_SLOTS.locked() and not limits.gate.previews


async def test_errores_del_importador_como_antes(tmp_path: Path) -> None:
    spec, root = _hostile(tmp_path)
    with pytest.raises(jobs.ImportRejected) as fmt:
        await _pv(spec, root, b"format")
    assert (fmt.value.code, fmt.value.detail) == (
        "zip_bomb",
        "El fichero se descomprime en demasiado",
    )
    with pytest.raises(jobs.ImportRejected) as crash:
        await _pv(spec, root, b"crash")
    assert crash.value.code == "unreadable" and "KeyError" in crash.value.detail
    assert "secreto" not in crash.value.detail


async def test_una_vista_previa_enorme_se_corta(tmp_path: Path) -> None:
    spec, root = _hostile(tmp_path)
    with pytest.raises(jobs.ImportRejected) as exc:
        await _pv(spec, root, b"huge")
    assert exc.value.status == 422
    assert _left(tmp_path) == []


async def test_lo_que_devuelve_el_hijo_llega_entero(tmp_path: Path) -> None:
    spec, root = _hostile(tmp_path)
    got = await _pv(spec, root, b"ok")
    assert got["columns"] == ["a", "b"] and got["rows"] == [["1", "2"]] and got["sheet"] == "h"


async def test_preview_isolated_no_deja_temporales(tmp_path: Path) -> None:
    root = write_format_package(tmp_path / "plugins")
    pv = await parse_run.preview_isolated(
        plugins_dir=root,
        format_id="ftest.hostil",
        data=b"ok",
        filename="x.hostil",
        options={},
        timeout=30,
        mem_mb=384,
        tmp_dir=str(tmp_path),
    )
    assert pv["columns"] == ["a", "b"]
    assert _left(tmp_path) == []
