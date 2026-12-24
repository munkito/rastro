"""Escaneo de F8 (F7, F14, F17, F18, F22): reparto de subidas, la vista previa repetida sin
bloqueo de fila, tope de cola al empezar, segunda comprobación del autor con datos frescos y
op_ids de la importación que nadie puede adivinar."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.imports import apply, jobs, limits
from rastro_api.db.base import get_engine
from rastro_api.db.models import User
from rastro_api.settings import get_settings
from rastro_worker import imports as wi
from tests.conftest import Client, MakeClient
from tests.graph_api_helpers import add, new_graph, post_ok, state
from tests.test_imports_api import CSV, MAPPING, ctx, upload
from tests.test_imports_s5e import BODY, _analyst_editor


@pytest.fixture(autouse=True)
def _fresh_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(limits, "gate", limits.Gate())
    monkeypatch.setattr(jobs.limits, "gate", limits.gate)


# --- F7: una subida lenta no retiene el presupuesto de todos ------------------------------


def test_f7_un_usuario_no_reserva_mas_que_un_fichero_entero() -> None:
    g = limits.Gate()
    g.start_upload("u1", 50, 100, user_cap=50)
    with pytest.raises(limits.ImportRejected) as exc:
        g.start_upload("u1", 1, 100, user_cap=50)
    assert exc.value.code == "import_busy"
    g.start_upload("u2", 50, 100, user_cap=50)  # el resto del presupuesto, para los demás
    g.end_upload("u1", 50)
    assert g.user_bytes == {"u2": 50} and g.bytes == 50


async def test_f7_la_api_aplica_el_tope_de_bytes_por_usuario(admin: Client) -> None:
    _, gid = await new_graph(admin)
    me = (await admin.get("/api/auth/me")).json()["id"]
    # ya tiene en vuelo una subida del tamaño máximo; el presupuesto de todos sigue libre
    limits.gate.start_upload(me, get_settings().import_max_bytes, 10**12)
    r = await upload(admin, gid, CSV.encode("latin-1"), "datos.csv")
    assert r.status_code == 429 and r.json()["detail"] == "import_busy"


async def test_f7_un_cuerpo_gota_a_gota_vence_su_plazo(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, gid = await new_graph(admin)
    monkeypatch.setattr(get_settings(), "import_upload_seconds", 1)

    async def slow() -> AsyncIterator[bytes]:
        yield b"a;b\n"
        await asyncio.sleep(3)
        yield b"c;d\n"

    r = await admin.post(
        f"/api/graphs/{gid}/imports",
        params={"filename": "x.csv"},
        content=slow(),
        headers={"Content-Type": "application/octet-stream"},
    )
    assert r.status_code == 408 and r.json()["detail"] == "upload_too_slow"
    assert limits.gate.bytes == 0 and not limits.gate.uploads


# --- F14: la vista previa repetida no bloquea la fila mientras lee ------------------------


async def test_f14_repreview_no_bloquea_la_fila_durante_la_vista_previa(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, gid = await new_graph(admin)
    iid = (await upload(admin, gid, CSV.encode("latin-1"), "datos.csv")).json()["import"]["id"]
    seen: list[str] = []
    real = jobs.preview

    async def probe(*a: Any, **kw: Any) -> dict[str, Any]:
        async with AsyncSession(get_engine()) as db:  # otra conexión: falla si hay FOR UPDATE
            await db.execute(
                text("SELECT id FROM import_jobs WHERE id = :i FOR UPDATE NOWAIT"), {"i": iid}
            )
            seen.append("libre")
        return await real(*a, **kw)

    monkeypatch.setattr(jobs, "preview", probe)
    r = await admin.post(f"/api/imports/{iid}/preview", params={"sheet": "h"})
    assert r.status_code == 200, r.text
    assert seen == ["libre"]


async def test_f14_si_se_cancela_durante_la_vista_previa_no_se_reabre(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, gid = await new_graph(admin)
    iid = (await upload(admin, gid, CSV.encode("latin-1"), "datos.csv")).json()["import"]["id"]

    async def cancel_meanwhile(*a: Any, **kw: Any) -> dict[str, Any]:
        async with AsyncSession(get_engine()) as db:
            await db.execute(
                text("UPDATE import_jobs SET status='cancelled' WHERE id = :i"), {"i": iid}
            )
            await db.commit()
        return {"columns": []}

    monkeypatch.setattr(jobs, "preview", cancel_meanwhile)
    r = await admin.post(f"/api/imports/{iid}/preview")
    assert r.status_code == 409
    assert (await admin.get(f"/api/imports/{iid}")).json()["status"] == "cancelled"


# --- F17: el tope de cola también cuenta al empezar una importación con mapeo -------------


async def test_f17_empezar_respeta_el_tope_de_cola(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(limits, "MAX_QUEUED_PER_USER", 1)
    _, g1 = await new_graph(admin)
    _, g2 = await new_graph(admin)
    assert (await upload(admin, g1, BODY, "a.rastro")).status_code == 201  # en cola
    iid = (await upload(admin, g2, CSV.encode("latin-1"), "datos.csv")).json()["import"]["id"]
    r = await admin.post(f"/api/imports/{iid}/start", json={"mapping": MAPPING})
    assert r.status_code == 429 and r.json()["detail"] == "import_busy"
    assert (await admin.get(f"/api/imports/{iid}")).json()["status"] == "awaiting_mapping"


# --- F18: la segunda comprobación del autor relee el usuario ------------------------------


async def test_f18_desactivado_durante_el_analisis_no_aplica(
    admin: Client, make_user: MakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    ana, _, gid, uid = await _analyst_editor(admin, make_user, "ana18")
    exp = await admin.get(f"/api/graphs/{gid}/export", params={"format": "core.rastro"})
    job = (await upload(ana, gid, exp.content, "x.rastro")).json()["import"]
    real = wi.free_space

    async def disable_then(db: Any, graph_id: Any) -> Any:  # tras la primera comprobación
        async with AsyncSession(get_engine()) as other:
            u = await other.get(User, uuid.UUID(uid))
            assert u is not None
            u.disabled = True
            await other.commit()
        return await real(db, graph_id)

    monkeypatch.setattr(wi, "free_space", disable_then)
    assert await wi.run_import(ctx(), job["id"]) == "error"
    out = (await admin.get(f"/api/imports/{job['id']}")).json()
    assert "permiso" in out["error"] and out["seq_from"] is None


# --- F22: op_ids de la importación que otro editor no puede plantar -----------------------


async def test_f22_una_op_plantada_con_el_id_previsible_no_se_adopta(admin: Client) -> None:
    _, gid = await new_graph(admin)
    iid = (await upload(admin, gid, CSV.encode("latin-1"), "datos.csv")).json()["import"]["id"]
    guess = str(uuid.uuid5(apply.OP_NS, f"{iid}:entities:0"))
    planted = add("plantado.example", "otro.example", "tercero.example")
    planted["op_id"] = guess
    for i, e in enumerate(planted["payload"]["entities"]):
        e["tmp_id"] = f"e{i}"
    await post_ok(admin, gid, 0, planted)
    assert (await admin.post(f"/api/imports/{iid}/start", json={"mapping": MAPPING})).status_code
    assert await wi.run_import(ctx(), iid) == "done"
    values = {e["value"] for e in (await state(admin, gid))["entities"]}
    assert "ejemplo.com" in values and "10.0.0.1" in values


async def test_f22_el_409_no_da_el_id_de_la_importacion_de_otro(
    admin: Client, make_user: MakeClient
) -> None:
    ana, _, gid, _ = await _analyst_editor(admin, make_user, "ana22")
    first = await upload(admin, gid, CSV.encode("latin-1"), "datos.csv")
    iid = first.json()["import"]["id"]
    other = await upload(ana, gid, b"x", "x.csv")
    assert other.status_code == 409 and other.json()["detail"] == "import_running"
    assert iid not in other.text
    mine = await upload(admin, gid, b"x", "x.csv")
    assert mine.status_code == 409 and mine.json()["info"] == iid  # a su dueño, sí


# --- F6: por la API, la vista previa siempre va en un proceso hijo ------------------------


async def test_f6_subir_y_repreview_usan_el_proceso_hijo(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    from rastro_api.core.imports import parse_run

    calls: list[str] = []
    real = parse_run.preview_isolated

    async def spy(**kw: Any) -> dict[str, Any]:
        calls.append(kw["format_id"])
        return await real(**kw)

    monkeypatch.setattr(parse_run, "preview_isolated", spy)
    _, gid = await new_graph(admin)
    r = await upload(admin, gid, CSV.encode("latin-1"), "datos.csv")
    assert r.status_code == 201 and r.json()["preview"]["columns"][0] == "dominio"
    r2 = await admin.post(f"/api/imports/{r.json()['import']['id']}/preview")
    assert r2.status_code == 200 and r2.json()["preview"]["columns"][0] == "dominio"
    assert calls == ["core.table", "core.table"]
