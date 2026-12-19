"""Memoria y estados colgados en importar y exportar (hallazgos F2, F5, F10 y F14 del escaneo)."""

import asyncio
import copy
import hashlib
import io
import json
import threading
import uuid
import zipfile
from typing import Any

import pytest
from sqlalchemy import event, text

from rastro_api.core.imports import export as export_mod
from rastro_api.core.imports import jobs
from rastro_api.db.base import get_engine
from rastro_sdk.formats import ImporterSpec
from rastro_worker.imports import run_import
from tests.conftest import Client
from tests.graph_api_helpers import add, new_graph, post_ok
from tests.test_imports_api import CSV, ctx, upload

# --- F2: consultar el estado no trae el fichero subido ---------------------------------------


async def test_el_estado_no_carga_el_fichero(admin: Client) -> None:
    _, gid = await new_graph(admin)
    r = await upload(admin, gid, CSV.encode("latin-1"), "datos.csv")
    iid = r.json()["import"]["id"]
    seen: list[str] = []

    def spy(conn: Any, cursor: Any, statement: str, *_: Any) -> None:
        seen.append(statement)

    sync = get_engine().sync_engine
    event.listen(sync, "before_cursor_execute", spy)
    try:
        assert (await admin.get(f"/api/imports/{iid}")).status_code == 200
        assert (await admin.post(f"/api/imports/{iid}/cancel")).status_code == 202
    finally:
        event.remove(sync, "before_cursor_execute", spy)
    selects = [s for s in seen if s.lstrip().upper().startswith("SELECT") and "import_jobs" in s]
    assert selects and not any("import_jobs.data" in s for s in selects), selects


async def test_repreview_sigue_leyendo_el_fichero(admin: Client) -> None:
    _, gid = await new_graph(admin)
    r = await upload(admin, gid, CSV.encode("latin-1"), "datos.csv")
    iid = r.json()["import"]["id"]
    r2 = await admin.post(f"/api/imports/{iid}/preview")
    assert r2.status_code == 200 and r2.json()["preview"]["columns"][0] == "dominio"


# --- F5: la vista previa no apila hilos ------------------------------------------------------


async def test_la_vista_previa_no_apila_hilos(monkeypatch: pytest.MonkeyPatch) -> None:
    release = threading.Event()
    started = threading.Event()

    def slow(_src: Any) -> Any:
        started.set()
        release.wait(10)
        raise RuntimeError("fin")

    spec = ImporterSpec(
        id="x.slow",
        display_name="x",
        extensions=(".slow",),
        needs_mapping=True,
        parse=lambda s: None,  # type: ignore[arg-type,return-value]
        preview_func=slow,
    )
    monkeypatch.setattr(jobs, "PREVIEW_TIMEOUT", 0.2)
    monkeypatch.setattr(jobs, "_PREVIEW_SLOTS", asyncio.Semaphore(1))
    with pytest.raises(jobs.ImportRejected) as first:
        await jobs.preview(spec, b"x", "a.slow", {})
    assert first.value.code == "preview_timeout"
    assert started.is_set()
    # el hilo sigue vivo: el hueco no se libera hasta que acabe
    with pytest.raises(jobs.ImportRejected) as second:
        await jobs.preview(spec, b"x", "a.slow", {})
    assert second.value.status == 429 and second.value.code == "preview_busy"
    release.set()
    await asyncio.sleep(0.3)
    with pytest.raises(jobs.ImportRejected) as third:
        await jobs.preview(spec, b"x", "a.slow", {})
    assert third.value.code == "unreadable"  # ya hay hueco: se ejecutó de nuevo


# --- F10: exportar con evidencias ------------------------------------------------------------


async def _plant(gid: str, bodies: list[bytes]) -> None:
    import gzip
    import hashlib

    async with get_engine().begin() as conn:
        for body in bodies:
            await conn.execute(
                text(
                    "INSERT INTO evidence (id, graph_id, sha256, url, body_gz, created_at)"
                    " VALUES (:i, :g, :s, 'http://x', :b, now())"
                ),
                {
                    "i": uuid.uuid4(),
                    "g": uuid.UUID(gid),
                    "s": hashlib.sha256(body).hexdigest(),
                    "b": gzip.compress(body),
                },
            )


async def test_exportar_con_evidencias_dentro_del_tope(admin: Client) -> None:
    _, gid = await new_graph(admin)
    await _plant(gid, [b"uno" * 10, b"dos" * 10])
    r = await admin.get(
        f"/api/graphs/{gid}/export", params={"format": "core.rastro", "evidences": 1}
    )
    assert r.status_code == 200, r.text
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert sum(n.startswith("evidences/") for n in names) == 2


async def test_evidencias_sobre_el_tope_dan_error_claro(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(export_mod, "MAX_EVIDENCE_BYTES", 1_000)
    _, gid = await new_graph(admin)
    await _plant(gid, [b"a" * 600, b"b" * 600])
    r = await admin.get(
        f"/api/graphs/{gid}/export", params={"format": "core.rastro", "evidences": 1}
    )
    assert r.status_code == 413 and r.json()["detail"] == "evidences_too_large"


async def test_el_tope_mira_los_bytes_comprimidos_antes_de_leerlos(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(export_mod, "MAX_EVIDENCE_COMPRESSED", 100)
    _, gid = await new_graph(admin)
    import os

    await _plant(gid, [os.urandom(400)])  # no comprime: ~400 bytes gz
    fetched: list[str] = []

    def spy(conn: Any, cursor: Any, statement: str, *_: Any) -> None:
        fetched.append(statement)

    sync = get_engine().sync_engine
    event.listen(sync, "before_cursor_execute", spy)
    try:
        r = await admin.get(
            f"/api/graphs/{gid}/export", params={"format": "core.rastro", "evidences": 1}
        )
    finally:
        event.remove(sync, "before_cursor_execute", spy)
    assert r.status_code == 413
    assert not any("body_gz" in s and "octet_length" not in s for s in fetched)


async def test_las_evidencias_repetidas_no_se_traen_dos_veces(admin: Client) -> None:
    _, gid = await new_graph(admin)
    await _plant(gid, [b"x" * 50, b"x" * 50, b"x" * 50])
    async with get_engine().connect() as conn:
        from sqlalchemy.ext.asyncio import AsyncSession

        got = await export_mod._evidences(AsyncSession(bind=conn), uuid.UUID(gid))
    assert len(got) == 1


# --- F14: procedencia mal formada --------------------------------------------------------------

GOOD = {
    "transform_id": "t.x",
    "transform_version": "1",
    "run_id": None,
    "input_entity_id": None,
    "parameters": {},
    "executed_by": "u",
    "executed_at": "2026-01-01T00:00:00Z",
    "source_name": "s",
    "source_url": None,
    "raw_response_sha256": None,
    "raw_response_ref": None,
}
BAD = [
    {"run_id": "x"},
    {"run_id": 7},
    {"input_entity_id": "no-uuid"},
    {"executed_at": "not-a-date"},
    {"executed_at": 5},
    {"executed_at": None},
    {"raw_response_sha256": ["a"]},
    {"parameters": "texto"},
    {"transform_id": "a" * 500},
    {"source_name": "a" * 500},
    {"source_name": "nul\x00"},
    {"parameters": {"k": "nul\x00"}},
    {"executed_by": 5},
    {"transform_id": None},
]


async def _rastro_with(admin: Client, rec: dict[str, Any]) -> bytes:
    _, gid = await new_graph(admin)
    await post_ok(admin, gid, 0, add("a.com"))
    raw = (await admin.get(f"/api/graphs/{gid}/export", params={"format": "core.rastro"})).content
    zin = zipfile.ZipFile(io.BytesIO(raw))
    doc = json.loads(zin.read("graph.json"))
    doc["entities"][0]["provenance"] = ["p1"]
    doc["provenance"] = {"p1": rec}
    members = {n: zin.read(n) for n in zin.namelist()}
    members["graph.json"] = json.dumps(doc).encode()
    manifest = json.loads(members["manifest.json"])
    manifest["files"]["graph.json"] = {
        "sha256": hashlib.sha256(members["graph.json"]).hexdigest(),
        "size": len(members["graph.json"]),
    }
    members["manifest.json"] = json.dumps(manifest).encode()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zout:
        for name, body in members.items():
            zout.writestr(name, body)
    return out.getvalue()


@pytest.mark.parametrize("over", BAD, ids=lambda o: json.dumps(o)[:40])
async def test_procedencia_mal_formada_no_deja_la_importacion_colgada(
    admin: Client, over: dict[str, Any]
) -> None:
    rec = {**copy.deepcopy(GOOD), **over}
    data = await _rastro_with(admin, rec)
    _, gid = await new_graph(admin)
    r = await upload(admin, gid, data, "x.rastro")
    assert r.status_code == 201, r.text
    iid = r.json()["import"]["id"]
    outcome = await run_import(ctx(), iid)
    job = (await admin.get(f"/api/imports/{iid}")).json()
    assert outcome in ("done", "error") and job["status"] == outcome, job
    assert job["status"] != "running"
    # y el grafo vuelve a admitir otra subida
    again = await upload(admin, gid, b"a\n1\n", "x.csv")
    assert again.status_code == 201


async def test_un_fallo_inesperado_al_aplicar_acaba_en_error(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    import rastro_worker.imports as worker

    async def boom(*_: Any) -> dict[str, Any]:
        raise ValueError("inesperado")

    monkeypatch.setattr(worker, "_apply", boom)
    _, gid = await new_graph(admin)
    r = await upload(admin, gid, b"a,b\n1,2\n", "x.csv")
    iid = r.json()["import"]["id"]
    mapping = {
        "header": True,
        "columns": [{"index": 0, "role": "entity", "type_id": "rastro.Domain"}],
    }
    await admin.post(f"/api/imports/{iid}/start", json={"mapping": mapping})
    assert await run_import(ctx(), iid) == "error"
    job = (await admin.get(f"/api/imports/{iid}")).json()
    assert job["status"] == "error" and job["error"]
