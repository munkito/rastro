"""Corre como su autor (F5-12): antes de cada paso el worker comprueba que sigue activo, con
escritura en el caso y base jurídica; si no, error y `machine.failed`. Reanudar también lo
comprueba (F5-10)."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.db.base import get_engine
from rastro_api.db.models import Case, User
from tests.conftest import AuditReader, Client, MakeClient
from tests.machine_run_fixtures import (
    FLOW,
    add_member,
    case_of,
    create_machine,
    drain,
    get_run,
    graph_dns,
    launch,
    wctx,
)

pytest_plugins = ["tests.machine_run_fixtures"]


async def _waiting(admin: Client, author: Client) -> tuple[str, dict[str, str]]:
    """El autor (editor del caso de `admin`) lanza FLOW, que se queda en la pregunta."""
    ref = await create_machine(author, FLOW)
    gid, ids = await graph_dns(admin, "www.ejemplo.com")
    await add_member(admin, gid, "ana", "editor")
    r = await launch(author, gid, ref, ids)
    assert r.status_code == 202, r.text
    return gid, r.json()


async def _answer(client: Client, run_id: str) -> int:
    prompt = (await get_run(client, run_id))["prompt"]
    r = await client.post(
        f"/api/machine-runs/{run_id}/answer",
        json={"prompt_id": prompt["prompt_id"], "answer": "continue"},
    )
    return r.status_code


async def test_el_autor_pierde_el_rol_a_mitad(
    admin: Client, make_user: MakeClient, reg: TransformRegistry, audit_log: AuditReader
) -> None:
    ctx = wctx(reg)
    ana = await make_user("ana")
    gid, run = await _waiting(admin, ana)
    await drain(ctx)
    assert (await get_run(admin, run["id"]))["status"] == "waiting_user"
    await add_member(admin, gid, "ana", "viewer")
    assert await _answer(admin, run["id"]) == 202  # responde otro con escritura
    await drain(ctx)
    got = await get_run(admin, run["id"])
    assert got["status"] == "error" and got["error"]["code"] == "forbidden"
    assert got["jobs"] == 1  # el paso siguiente no llegó a lanzar nada
    [entry] = await audit_log(action="machine.failed")
    assert entry["actor"] == "ana" and entry["actor_kind"] == "machine"


async def test_el_caso_vence_a_mitad(
    admin: Client, make_user: MakeClient, reg: TransformRegistry
) -> None:
    ctx = wctx(reg)
    ana = await make_user("ana")
    gid, run = await _waiting(admin, ana)
    await drain(ctx)
    async with AsyncSession(get_engine()) as db:
        await db.execute(
            update(Case)
            .where(Case.id == uuid.UUID(await case_of(gid)))
            .values(review_date=datetime.now(UTC).date() - timedelta(days=1))
        )
        await db.commit()
    assert await _answer(ana, run["id"]) == 202
    await drain(ctx)
    got = await get_run(admin, run["id"])
    assert got["status"] == "error" and got["error"]["code"] == "legal_basis_required"


async def test_el_autor_desactivado(
    admin: Client, make_user: MakeClient, reg: TransformRegistry
) -> None:

    ctx = wctx(reg)
    ana = await make_user("ana")
    _, run = await _waiting(admin, ana)
    await drain(ctx)
    async with AsyncSession(get_engine()) as db:
        await db.execute(update(User).where(User.username == "ana").values(disabled=True))
        await db.commit()
    assert await _answer(admin, run["id"]) == 202
    await drain(ctx)
    assert (await get_run(admin, run["id"]))["error"]["code"] == "forbidden"


async def test_reanudar_comprueba_la_base_juridica(admin: Client, reg: TransformRegistry) -> None:
    ref = await create_machine(admin, FLOW)
    gid, ids = await graph_dns(admin, "www.ejemplo.com")
    run = (await launch(admin, gid, ref, ids)).json()
    r = await admin.post(f"/api/machine-runs/{run['id']}/pause")
    assert r.status_code == 202
    await drain(wctx(reg))
    assert (await get_run(admin, run["id"]))["status"] == "paused"
    async with AsyncSession(get_engine()) as db:
        await db.execute(
            update(Case).where(Case.id == uuid.UUID(await case_of(gid))).values(status="closed")
        )
        await db.commit()
    r = await admin.post(f"/api/machine-runs/{run['id']}/resume")
    assert r.status_code == 403 and r.json()["detail"] == "legal_basis_required"
    assert (await get_run(admin, run["id"]))["status"] == "paused"
