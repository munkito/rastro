"""Pasada dirigida a las pistas del escaneo de F8 (importación): base jurídica al repetir la
vista previa y bajo el cerrojo del grafo al subir, hueco retenido mientras `build` sigue vivo
tras cancelar, y auditoría sin el nombre del fichero ni textos que citen el fichero."""

import asyncio
import threading
import uuid
from typing import Any

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.imports import jobs, limits
from rastro_api.db.base import get_engine
from rastro_api.db.models import Case
from rastro_api.main import app
from rastro_worker import imports as wi
from tests.conftest import AuditReader, Client
from tests.graph_api_helpers import new_graph
from tests.test_imports_api import CSV, MAPPING, ctx, upload


@pytest.fixture(autouse=True)
def _fresh_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(limits, "gate", limits.Gate())
    monkeypatch.setattr(jobs.limits, "gate", limits.gate)


async def _awaiting(c: Client, name: str = "Cliente Pérez.csv") -> tuple[str, str, str]:
    cid, gid = await new_graph(c)
    r = await upload(c, gid, CSV.encode("latin-1"), name)
    assert r.status_code == 201, r.text
    return cid, gid, r.json()["import"]["id"]


# --- repreview: con el caso cerrado ya no se vuelve a leer el fichero ----------------------


async def test_repreview_con_el_caso_cerrado_403(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    cid, _, iid = await _awaiting(admin)
    await admin.patch(f"/api/cases/{cid}", json={"status": "closed"})
    called: list[int] = []

    async def spy(*a: Any, **kw: Any) -> dict[str, Any]:
        called.append(1)
        return {"columns": []}

    monkeypatch.setattr(jobs, "preview", spy)
    r = await admin.post(f"/api/imports/{iid}/preview")
    assert r.status_code == 403 and r.json()["detail"] == "legal_basis_required"
    assert called == []
    # cancelar sigue pudiéndose: suelta el fichero
    assert (await admin.post(f"/api/imports/{iid}/cancel")).status_code == 202


async def test_repreview_con_el_caso_purgado_409(admin: Client) -> None:
    cid, _, iid = await _awaiting(admin)
    async with AsyncSession(get_engine()) as db:
        await db.execute(
            update(Case).where(Case.id == uuid.UUID(cid)).values(purged_at=Case.created_at)
        )
        await db.commit()
    r = await admin.post(f"/api/imports/{iid}/preview")
    assert r.status_code == 409 and r.json()["detail"] == "case_purged"


# --- subir: la base jurídica se mira otra vez bajo el cerrojo del grafo -------------------


async def test_subir_si_el_caso_se_cierra_mientras_llega_el_cuerpo(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    cid, gid = await new_graph(admin)
    real = jobs.purge_stale

    async def close_meanwhile(db: Any) -> None:  # tras la primera comprobación de la API
        async with AsyncSession(get_engine()) as other:
            await other.execute(
                update(Case).where(Case.id == uuid.UUID(cid)).values(status="closed")
            )
            await other.commit()
        await real(db)

    monkeypatch.setattr(jobs, "purge_stale", close_meanwhile)
    r = await upload(admin, gid, CSV.encode("latin-1"), "datos.csv")
    assert r.status_code == 403 and r.json()["detail"] == "legal_basis_required"
    monkeypatch.setattr(jobs, "purge_stale", real)
    await admin.patch(f"/api/cases/{cid}", json={"status": "open"})
    assert (await upload(admin, gid, CSV.encode("latin-1"), "datos.csv")).status_code == 201


async def test_subir_si_el_caso_se_purga_mientras_llega_el_cuerpo(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    cid, gid = await new_graph(admin)
    real = jobs.purge_stale

    async def purge_meanwhile(db: Any) -> None:
        async with AsyncSession(get_engine()) as other:
            await other.execute(
                update(Case).where(Case.id == uuid.UUID(cid)).values(purged_at=Case.created_at)
            )
            await other.commit()
        await real(db)

    monkeypatch.setattr(jobs, "purge_stale", purge_meanwhile)
    r = await upload(admin, gid, CSV.encode("latin-1"), "datos.csv")
    assert r.status_code == 409 and r.json()["detail"] == "case_purged"


# --- worker: si arq cancela durante `build`, el hueco sigue cogido hasta que acaba ---------


async def test_hueco_retenido_mientras_build_sigue_en_su_hilo(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, iid = await _awaiting(admin)
    assert (await admin.post(f"/api/imports/{iid}/start", json={"mapping": MAPPING})).status_code
    started, go = threading.Event(), threading.Event()
    real = wi.build

    def slow_build(*a: Any, **kw: Any) -> Any:
        started.set()
        go.wait(20)
        return real(*a, **kw)

    monkeypatch.setattr(wi, "build", slow_build)
    task = asyncio.ensure_future(wi.run_import(ctx(), iid))
    for _ in range(400):
        if started.is_set():
            break
        await asyncio.sleep(0.025)
    assert started.is_set()
    task.cancel()  # el tiempo máximo de arq
    with pytest.raises(asyncio.CancelledError):
        await task
    try:
        assert await app.state.redis.zscore(wi.SLOT_KEY, iid) is not None
        assert iid in wi._LIVE_PARSES  # cuenta para `MAX_PARALLEL`
    finally:
        go.set()
    for _ in range(400):
        if iid not in wi._LIVE_PARSES and await app.state.redis.zscore(wi.SLOT_KEY, iid) is None:
            break
        await asyncio.sleep(0.025)
    assert iid not in wi._LIVE_PARSES
    assert await app.state.redis.zscore(wi.SLOT_KEY, iid) is None


# --- auditoría: ni el nombre del fichero ni textos del importador -------------------------


async def test_auditoria_de_la_importacion_sin_nombre_de_fichero(
    admin: Client, audit_log: AuditReader
) -> None:
    _, _, iid = await _awaiting(admin)
    assert (await admin.post(f"/api/imports/{iid}/start", json={"mapping": MAPPING})).status_code
    assert await wi.run_import(ctx(), iid) == "done"
    [entry] = await audit_log(action="graph.import")
    assert "filename" not in entry["details"]
    assert "Pérez" not in str(entry["details"])
    assert entry["details"]["sha256"] and entry["details"]["entities_created"] == 3


async def test_auditoria_del_fallo_sin_el_mensaje_del_importador(
    admin: Client, audit_log: AuditReader
) -> None:
    _, gid = await new_graph(admin)
    r = await upload(admin, gid, b"no es un zip", "Juana Garcia.rastro")
    iid = r.json()["import"]["id"]
    assert await wi.run_import(ctx(), iid) == "error"
    job = (await admin.get(f"/api/imports/{iid}")).json()
    [entry] = await audit_log(action="graph.import_failed")
    assert job["error"] and job["error"] not in str(entry["details"])  # el usuario sí lo ve
    assert entry["details"]["error"].startswith("Formato no válido (")
