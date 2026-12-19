"""Un informe o importación cancelados por arq no se quedan «en curso» 24 h (F-5)."""

import asyncio
import uuid
from typing import Any

import pytest
from sqlalchemy import text

import rastro_worker.imports as worker_imports
import rastro_worker.reports as worker_reports
from rastro_api.db.base import get_engine
from rastro_worker import recovery, report_render
from rastro_worker.imports import run_import
from rastro_worker.reports import run_report
from tests.conftest import Client
from tests.graph_api_helpers import new_graph
from tests.test_imports_api import CSV, MAPPING, upload
from tests.test_imports_api import ctx as import_ctx
from tests.test_reports_api import body, graph_with
from tests.test_reports_api import ctx as report_ctx


async def _cancel_midway(coro: Any, client: Client, url: str) -> dict[str, Any]:
    task = asyncio.create_task(coro)
    for _ in range(100):
        await asyncio.sleep(0.05)
        if (await client.get(url)).json()["status"] == "running":
            break
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    out: dict[str, Any] = (await client.get(url)).json()
    return out


async def test_informe_cancelado_pasa_a_error(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def forever(*_a: Any, **_k: Any) -> bytes:
        await asyncio.sleep(60)
        return b""

    monkeypatch.setattr(worker_reports, "render_report", forever)
    _, gid = await graph_with(admin, "a.com")
    rep = (await admin.post(f"/api/graphs/{gid}/reports", json=body())).json()
    st = await _cancel_midway(
        run_report(report_ctx(), rep["id"]), admin, f"/api/reports/{rep['id']}"
    )
    assert st["status"] == "error" and st["error"]
    # ya puede pedir otro
    assert (await admin.post(f"/api/graphs/{gid}/reports", json=body())).status_code == 202


async def test_importacion_cancelada_pasa_a_error(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def forever(*_a: Any, **_k: Any) -> Any:
        await asyncio.sleep(60)

    monkeypatch.setattr(worker_imports, "_parse", forever)
    _, gid = await new_graph(admin)
    iid = (await upload(admin, gid, CSV.encode("latin-1"), "d.csv")).json()["import"]["id"]
    await admin.post(f"/api/imports/{iid}/start", json={"mapping": MAPPING})
    st = await _cancel_midway(run_import(import_ctx(), iid), admin, f"/api/imports/{iid}")
    assert st["status"] == "error" and st["error"]
    again = await upload(admin, gid, CSV.encode("latin-1"), "d.csv")
    assert again.status_code == 201  # el grafo ya no está bloqueado por «import_running»


async def test_el_hueco_de_render_tiene_espera_acotada(monkeypatch: pytest.MonkeyPatch) -> None:
    sem = asyncio.Semaphore(1)
    await sem.acquire()
    monkeypatch.setattr(report_render, "_SLOTS", sem)
    monkeypatch.setattr(report_render, "SLOT_WAIT", 0.2)
    with pytest.raises(TimeoutError):
        await report_render.render_report("x.y", object(), 5.0)  # type: ignore[arg-type]


async def test_al_arrancar_el_worker_lo_que_quedo_en_curso_pasa_a_error(
    admin: Client,
) -> None:
    _, gid = await graph_with(admin, "a.com")
    rid = (await admin.post(f"/api/graphs/{gid}/reports", json=body())).json()["id"]
    iid = (await upload(admin, gid, CSV.encode("latin-1"), "d.csv")).json()["import"]["id"]
    await admin.post(f"/api/imports/{iid}/start", json={"mapping": MAPPING})
    async with get_engine().begin() as conn:
        await conn.execute(
            text("UPDATE report_jobs SET status='running' WHERE id=:i"), {"i": uuid.UUID(rid)}
        )
        await conn.execute(
            text("UPDATE import_jobs SET status='running' WHERE id=:i"), {"i": uuid.UUID(iid)}
        )
    await recovery.fail_running_jobs()
    assert (await admin.get(f"/api/reports/{rid}")).json()["status"] == "error"
    assert (await admin.get(f"/api/imports/{iid}")).json()["status"] == "error"
