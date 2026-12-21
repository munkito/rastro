"""El worker del informe no carga todo el grafo antes de mirar el tope (F-4)."""

import io
from typing import Any

import pytest
from docx import Document

import rastro_api.core.reports.jobs as jobs
from rastro_api.core.imports import export as export_mod
from rastro_worker.reports import run_report
from tests.conftest import Client
from tests.graph_api_helpers import add, new_graph, post_ok, state
from tests.test_reports_api import body, ctx, graph_with


@pytest.fixture
def no_full_state(monkeypatch: pytest.MonkeyPatch) -> None:
    async def never(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("no debía cargar el estado entero del grafo")

    monkeypatch.setattr(export_mod, "state_json", never)


async def test_la_seleccion_solo_lee_lo_seleccionado(admin: Client, no_full_state: None) -> None:
    _, gid = await graph_with(admin, "uno.com", "dos.com", "tres.com")
    ids = {e["value"]: e["id"] for e in (await state(admin, gid))["entities"]}
    r = await admin.post(
        f"/api/graphs/{gid}/reports",
        json=body(format="core.docx", scope="selection", entity_ids=[ids["dos.com"]]),
    )
    rep = r.json()
    assert await run_report(ctx(), rep["id"]) == "done"
    data = (await admin.get(f"/api/reports/{rep['id']}/file")).content
    doc = Document(io.BytesIO(data))
    text = " ".join(c.text for t in doc.tables for row in t.rows for c in row.cells)
    assert "dos.com" in text and "uno.com" not in text and "tres.com" not in text


async def test_el_tope_se_mira_antes_de_cargar_el_grafo(
    admin: Client, no_full_state: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, gid = await new_graph(admin)
    await post_ok(admin, gid, 0, add("a.com", "b.com", "c.com"))
    rep = (await admin.post(f"/api/graphs/{gid}/reports", json=body())).json()
    monkeypatch.setattr(jobs, "MAX_REPORT_ENTITIES", 2)  # el grafo crece tras el pedido
    assert await run_report(ctx(), rep["id"]) == "error"
    st = (await admin.get(f"/api/reports/{rep['id']}")).json()
    assert st["status"] == "error" and "tope" in st["error"]


async def test_el_presupuesto_de_bytes_se_mira_antes_de_cargar_nada(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F7: un grafo con pocas entidades pero muy pesado no entra en el worker de 1 GB."""
    import rastro_worker.reports as worker

    _, gid = await graph_with(admin, "a.com", "b.com")
    rep = (await admin.post(f"/api/graphs/{gid}/reports", json=body())).json()
    monkeypatch.setattr(jobs, "MAX_REPORT_BYTES", 10, raising=False)

    async def never(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("no debía reunir los datos de un grafo que no cabe")

    monkeypatch.setattr(worker, "report_data", never)
    assert await run_report(ctx(), rep["id"]) == "error"
    st = (await admin.get(f"/api/reports/{rep['id']}")).json()
    assert st["status"] == "error" and "report_too_large" in st["error"]


async def test_la_estimacion_respeta_la_seleccion(admin: Client) -> None:
    import uuid

    from sqlalchemy.ext.asyncio import AsyncSession

    from rastro_api.core.reports.gather import estimate_report_bytes
    from rastro_api.db.base import get_engine

    _, gid = await graph_with(admin, "uno.com", "dos.com", "tres.com")
    ids = {e["value"]: e["id"] for e in (await state(admin, gid))["entities"]}
    async with AsyncSession(get_engine()) as db:
        whole = await estimate_report_bytes(db, uuid.UUID(gid), None)
        one = await estimate_report_bytes(db, uuid.UUID(gid), [uuid.UUID(ids["dos.com"])])
    assert 0 < one < whole
