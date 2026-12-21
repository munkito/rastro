"""Auditoría S5e (F10, F12, F15): tope de importaciones en cola por usuario, comprobación del
acceso del autor al aplicar y reparto de huecos del worker entre usuarios."""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.imports import limits
from rastro_api.db.base import get_engine
from rastro_api.db.import_models import ImportJob
from rastro_api.db.models import User
from rastro_api.main import app
from rastro_worker import imports as wi
from tests.conftest import Client, MakeClient
from tests.graph_api_helpers import new_graph
from tests.test_imports_api import ctx, upload

BODY = b"no importa: se rechaza al leerlo"


async def _stored(iid: str) -> int | None:
    async with AsyncSession(get_engine()) as db:
        return await db.scalar(
            select(ImportJob.size).where(
                ImportJob.id == uuid.UUID(iid), ImportJob.data.is_not(None)
            )
        )


async def test_s5e_f10_tope_de_importaciones_en_cola_por_usuario(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(limits, "MAX_QUEUED_PER_USER", 1)
    _, g1 = await new_graph(admin)
    _, g2 = await new_graph(admin)
    first = await upload(admin, g1, BODY, "a.rastro")
    assert first.status_code == 201
    second = await upload(admin, g2, BODY, "b.rastro")
    assert second.status_code == 429 and second.json()["detail"] == "import_busy"
    iid = first.json()["import"]["id"]
    assert await _stored(iid) is not None
    assert (await admin.post(f"/api/imports/{iid}/cancel")).status_code == 202
    assert await _stored(iid) is None  # cancelar suelta el cuerpo
    assert (await upload(admin, g2, BODY, "b.rastro")).status_code == 201


async def test_s5e_f10_tope_de_bytes_guardados_por_usuario(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(limits, "MAX_STORED_BYTES_PER_USER", len(BODY) + 5)
    _, g1 = await new_graph(admin)
    _, g2 = await new_graph(admin)
    assert (await upload(admin, g1, BODY, "a.rastro")).status_code == 201
    r = await upload(admin, g2, BODY, "b.rastro")
    assert r.status_code == 429 and r.json()["detail"] == "import_busy"


async def test_s5e_f10_una_importacion_acabada_suelta_el_cuerpo(admin: Client) -> None:
    _, gid = await new_graph(admin)
    iid = (await upload(admin, gid, BODY, "a.rastro")).json()["import"]["id"]
    assert await wi.run_import(ctx(), iid) == "error"
    assert await _stored(iid) is None


async def _analyst_editor(
    admin: Client, make_user: MakeClient, name: str
) -> tuple[Client, str, str, str]:
    c = await make_user(name)
    cid, gid = await new_graph(admin)
    users = {u["username"]: u["id"] for u in (await admin.get("/api/users")).json()}
    r = await admin.put(f"/api/cases/{cid}/members/{users[name]}", json={"role": "editor"})
    assert r.status_code == 200
    return c, cid, gid, users[name]


async def test_s5e_f12_pierde_el_acceso_antes_de_aplicar(
    admin: Client, make_user: MakeClient
) -> None:
    ana, cid, gid, uid = await _analyst_editor(admin, make_user, "ana")
    exp = await admin.get(f"/api/graphs/{gid}/export", params={"format": "core.rastro"})
    job = (await upload(ana, gid, exp.content, "x.rastro")).json()["import"]
    assert (await admin.delete(f"/api/cases/{cid}/members/{uid}")).status_code == 204
    assert await wi.run_import(ctx(), job["id"]) == "error"
    out = (await admin.get(f"/api/imports/{job['id']}")).json()
    assert out["status"] == "error" and "permiso" in out["error"]
    assert out["seq_from"] is None  # no escribió nada


async def test_s5e_f12_usuario_desactivado_no_aplica(admin: Client, make_user: MakeClient) -> None:
    ana, _, gid, uid = await _analyst_editor(admin, make_user, "ana2")
    exp = await admin.get(f"/api/graphs/{gid}/export", params={"format": "core.rastro"})
    job = (await upload(ana, gid, exp.content, "x.rastro")).json()["import"]
    async with AsyncSession(get_engine()) as db:
        u = await db.get(User, uuid.UUID(uid))
        assert u is not None
        u.disabled = True
        await db.commit()
    assert await wi.run_import(ctx(), job["id"]) == "error"
    out = (await admin.get(f"/api/imports/{job['id']}")).json()
    assert "permiso" in out["error"]


async def test_s5e_f15_un_usuario_no_se_queda_con_todos_los_huecos() -> None:
    r = app.state.redis
    a1, a2, b1 = (str(uuid.uuid4()) for _ in range(3))
    assert await wi._slot(r, a1, "ana")
    assert not await wi._slot(r, a2, "ana")  # su cuota está llena aunque quede un hueco libre
    assert await wi._slot(r, b1, "beto")  # el otro usuario sí entra
    await wi._release_slot(r, a1)
    assert await wi._slot(r, a2, "ana")  # al liberar, vuelve a caber
    for k in (a2, b1):
        await wi._release_slot(r, k)
    assert await r.zcard(wi.SLOT_KEY) == 0
