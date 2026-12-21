"""Hallazgos F3, F13 y F16 (21/12/2026) sobre la activación de triggers."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.machines import caps
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.db.base import get_engine
from rastro_api.db.machine_models import GraphTrigger
from rastro_api.db.models import User
from tests.conftest import Client, MakeClient
from tests.machine_run_fixtures import add_member, create_machine, graph_dns
from tests.trigger_fixtures import DNS, enable, trigger_row, trigger_yaml

pytest_plugins = ["tests.trigger_fixtures"]

SUB = trigger_yaml("Sub", DNS, "demo.t.dns_sub")


async def _count(gid: str) -> int:
    async with AsyncSession(get_engine()) as db:
        n = await db.scalar(
            select(func.count())
            .select_from(GraphTrigger)
            .where(GraphTrigger.graph_id == uuid.UUID(gid))
        )
        return int(n or 0)


def _spellings(ref: str) -> list[str]:
    raw = ref.removeprefix("custom.")
    return [f"custom.{raw.upper()}", f"custom.{raw.replace('-', '')}", f"custom.{{{raw}}}",
            f"custom.urn:uuid:{raw}"]  # fmt: skip


async def test_desactivar_con_otra_grafia_no_crea_filas_nuevas(
    admin: Client, treg: TransformRegistry
) -> None:
    ref = await create_machine(admin, SUB)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    for spelling in _spellings(ref):
        r = await admin.put(f"/api/graphs/{gid}/triggers/{spelling}", json={"enabled": False})
        assert r.status_code in (200, 404), r.text
    assert await _count(gid) <= 1
    listed = (await admin.get(f"/api/graphs/{gid}/triggers")).json()
    assert all(x["machine_ref"] == ref for x in listed)


async def test_activar_con_otra_grafia_usa_la_fila_canonica(
    admin: Client, treg: TransformRegistry
) -> None:
    ref = await create_machine(admin, SUB)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    r = await enable(admin, gid, _spellings(ref)[0])
    assert r.status_code == 200 and r.json()["machine_ref"] == ref
    assert (await trigger_row(gid, ref)).enabled is True
    assert await _count(gid) == 1


async def test_tomar_una_fila_ajena_respeta_el_tope_por_usuario(
    admin: Client, make_user: MakeClient, treg: TransformRegistry
) -> None:
    ref = await create_machine(admin, SUB)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    assert (await enable(admin, gid, ref)).status_code == 200
    ana = await make_user("ana")
    await add_member(admin, gid, "ana", "editor")
    async with AsyncSession(get_engine()) as db:
        ana_id = await db.scalar(select(User.id).where(User.username == "ana"))
        for _ in range(caps.MAX_TRIGGERS_PER_USER):
            db.add(GraphTrigger(graph_id=uuid.UUID(gid), machine_ref=f"custom.{uuid.uuid4()}",
                                enabled=True, enabled_by=ana_id))  # fmt: skip
        await db.commit()
    r = await enable(ana, gid, ref)
    assert r.status_code == 429 and r.json()["detail"] == "trigger_limit"
    assert r.json()["scope"] == "user"
    assert (await trigger_row(gid, ref)).enabled_by != ana_id


async def test_activar_con_huella_distinta_da_409_machine_changed(
    admin: Client, treg: TransformRegistry
) -> None:
    ref = await create_machine(admin, SUB)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    r = await admin.put(
        f"/api/graphs/{gid}/triggers/{ref}",
        json={"enabled": True, "confirm": True, "definition_sha256": "0" * 64},
    )
    assert r.status_code == 409 and r.json()["detail"] == "machine_changed"
    current = r.json()["definition_sha256"]
    assert len(current) == 64
    r = await admin.put(
        f"/api/graphs/{gid}/triggers/{ref}",
        json={"enabled": True, "definition_sha256": current},
    )
    assert r.status_code == 200 and r.json()["definition_sha256"] == current
    assert (await trigger_row(gid, ref)).definition_sha256 == current
