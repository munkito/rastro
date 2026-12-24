"""F8-07: una importación cuyo análisis no vuelve o se come la memoria termina en error, con un
mensaje claro, y suelta su hueco; el worker sigue vivo."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from rastro_api.core.formats.registry import load_format_registry
from rastro_api.core.imports.parse_run import MEMORY_MSG, TIMEOUT_MSG
from rastro_api.main import app
from rastro_api.settings import get_settings
from rastro_worker import imports as wi
from rastro_worker.imports import run_import
from tests.conftest import AuditReader, Client
from tests.graph_api_helpers import new_graph
from tests.import_child_fixtures import write_format_package
from tests.test_imports_api import upload


@pytest.fixture
def hostile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, Any]]:
    formats = load_format_registry(write_format_package(tmp_path / "plugins"))
    real = app.state.formats  # `State` no se lleva bien con `monkeypatch.setattr`
    app.state.formats = formats
    monkeypatch.setattr(get_settings(), "import_parse_seconds", 2)
    monkeypatch.setattr(get_settings(), "import_parse_mem_mb", 384)
    yield {"redis": app.state.redis, "catalog": app.state.catalog, "formats": formats}
    app.state.formats = real


async def _import(c: Client, ctx: dict[str, Any], body: bytes) -> dict[str, Any]:
    _, gid = await new_graph(c)
    r = await upload(c, gid, body, "x.hostil")
    assert r.status_code == 201, r.text
    iid = r.json()["import"]["id"]
    assert await run_import(ctx, iid) == "error"
    assert await app.state.redis.zscore(wi.SLOT_KEY, iid) is None
    assert iid not in wi._LIVE_PARSES
    job: dict[str, Any] = (await c.get(f"/api/imports/{iid}")).json()
    return job


async def test_un_analisis_que_no_vuelve_acaba_en_error(
    admin: Client, hostile: dict[str, Any], audit_log: AuditReader
) -> None:
    job = await _import(admin, hostile, b"hang")
    assert (job["status"], job["error"]) == ("error", TIMEOUT_MSG)
    [entry] = await audit_log(action="graph.import_failed")
    assert entry["details"]["error"] == TIMEOUT_MSG


async def test_un_analisis_que_se_come_la_memoria_acaba_en_error(
    admin: Client, hostile: dict[str, Any]
) -> None:
    job = await _import(admin, hostile, b"oom")
    assert (job["status"], job["error"]) == ("error", MEMORY_MSG)


async def test_format_error_y_fallo_inesperado_como_antes(
    admin: Client, hostile: dict[str, Any]
) -> None:
    job = await _import(admin, hostile, b"format")
    assert job["error"] == "El fichero se descomprime en demasiado"
    job = await _import(admin, hostile, b"crash")
    assert job["error"] == "No se puede leer el fichero (KeyError)"
