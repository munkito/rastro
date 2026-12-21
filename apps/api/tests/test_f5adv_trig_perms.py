"""Adversarial (ciego): permisos, pérdida de acceso y avisos de los triggers (F5-16, F5.md §4)."""

import asyncio
import uuid
from datetime import date, timedelta
from typing import Any

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.db.base import get_engine
from rastro_api.db.models import Case
from tests.conftest import AuditReader, Client, MakeClient
from tests.f5adv_trig_fixtures import add_dns, ctx_for, fired, inbox, settle, user_id
from tests.machine_run_fixtures import add_member, case_of, create_machine, graph_dns
from tests.trigger_fixtures import (
    DNS,
    enable,
    enabled_machine,
    notifications,
    trigger_row,
    trigger_runs,
    trigger_yaml,
)

pytest_plugins = ["tests.trigger_fixtures"]

SUB = trigger_yaml("Sub", DNS, "demo.t.dns_sub")
DOM = "entity.type == 'rastro.Domain'"
PERSONAL = trigger_yaml("Personal", DOM, "demo.x.personal", "rastro.Domain")
SENTINEL = "centinela-9f3a.ejemplo.com"


async def editor(admin: Client, make_user: MakeClient, gid: str, name: str = "ana") -> Client:
    c = await make_user(name)
    await add_member(admin, gid, name, "editor")
    return c


async def test_lector_no_activa_ni_desactiva(
    admin: Client, make_user: MakeClient, treg: TransformRegistry
) -> None:
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    ref = await enabled_machine(admin, gid, SUB)
    vera = await make_user("vera", role="viewer")
    await add_member(admin, gid, "vera", "viewer")
    assert (await enable(vera, gid, ref)).status_code == 403
    r = await vera.put(f"/api/graphs/{gid}/triggers/{ref}", json={"enabled": False})
    assert r.status_code == 403
    assert (await trigger_row(gid, ref)).enabled is True
    assert (await enable(vera, gid, "custom.no-existe")).status_code == 403  # 403 antes que 404
    ana = await make_user("ana")
    assert (await enable(ana, gid, "custom.no-existe")).status_code == 404
    assert (await ana.get(f"/api/graphs/{gid}/triggers")).status_code == 404


@pytest.mark.parametrize(
    "body",
    [{}, {"enabled": None}, {"enabled": [True]}, {"enabled": True, "confirm": "si"}],
)
async def test_cuerpo_malformado_da_422(admin: Client, treg: TransformRegistry, body: Any) -> None:
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    ref = await create_machine(admin, SUB)
    r = await admin.put(f"/api/graphs/{gid}/triggers/{ref}", json=body)
    assert r.status_code == 422


@pytest.mark.parametrize("ref", ["../../etc/passwd", "custom." + "a" * 5000, "x y"])
async def test_ref_hostil_no_da_500(admin: Client, treg: TransformRegistry, ref: str) -> None:
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    r = await admin.put(f"/api/graphs/{gid}/triggers/{ref}", json={"enabled": True})
    assert r.status_code in (404, 405, 422)


@pytest.mark.xfail(
    strict=True,
    reason="HALLAZGO: activaciones simultáneas de una fila nueva dan IntegrityError "
    "(graph_triggers_pkey) = 500 en vez de 200 (F5.md §4: PUT -> 200 la fila)",
)
async def test_activaciones_simultaneas_dejan_una_sola_fila(
    admin: Client, treg: TransformRegistry
) -> None:
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    ref = await create_machine(admin, SUB)
    rs = await asyncio.gather(*(enable(admin, gid, ref) for _ in range(10)), return_exceptions=True)
    assert all(not isinstance(r, Exception) and r.status_code == 200 for r in rs)
    assert len((await admin.get(f"/api/graphs/{gid}/triggers")).json()) == 1


@pytest.mark.xfail(
    strict=True,
    reason="HALLAZGO: un machine_ref con byte NUL (%00) llega a Postgres y da 500 "
    "(CharacterNotInRepertoireError) en vez de 404 not_found (F5.md §4)",
)
async def test_ref_con_nul_da_404(admin: Client, treg: TransformRegistry) -> None:
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    r = await admin.put(f"/api/graphs/{gid}/triggers/custom.%00", json={"enabled": True})
    assert r.status_code in (404, 422)


async def test_desactivado_a_mitad_pierde_el_acceso_y_se_audita_una_vez(
    admin: Client, make_user: MakeClient, treg: TransformRegistry, audit_log: AuditReader
) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    ana = await editor(admin, make_user, gid)
    ref = await enabled_machine(ana, gid, SUB)
    await add_dns(admin, gid, "a.ejemplo.com")
    await settle(ctx, 2)
    assert await fired(gid) == 1
    r = await admin.patch(f"/api/users/{await user_id(admin, 'ana')}", json={"disabled": True})
    assert r.status_code == 200
    await add_dns(admin, gid, "b.ejemplo.com")
    await settle(ctx, 4)
    assert await fired(gid) == 1  # nada más corre como ella
    row = await trigger_row(gid, ref)
    assert row.enabled is False and row.disabled_reason == "access_lost"
    assert len(await audit_log(action="trigger.disabled")) == 1
    assert len(await notifications("trigger_disabled")) == 1
    assert len(await audit_log(action="transform.run")) == 1


async def test_quitada_del_caso_o_bajada_de_rol_global(
    admin: Client, make_user: MakeClient, treg: TransformRegistry
) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    cid = await case_of(gid)
    ana = await editor(admin, make_user, gid)
    bea = await editor(admin, make_user, gid, "bea")
    r1 = await enabled_machine(ana, gid, SUB)
    r2 = await enabled_machine(bea, gid, trigger_yaml("Otra", DNS, "demo.t.dns_sub"))
    assert (
        await admin.delete(f"/api/cases/{cid}/members/{await user_id(admin, 'ana')}")
    ).status_code == 204
    r = await admin.patch(f"/api/users/{await user_id(admin, 'bea')}", json={"role": "viewer"})
    assert r.status_code == 200
    await add_dns(admin, gid, "a.ejemplo.com")
    await settle(ctx, 3)
    assert await trigger_runs(gid) == []
    for ref in (r1, r2):
        row = await trigger_row(gid, ref)
        assert row.enabled is False and row.disabled_reason == "access_lost"


async def test_otro_usuario_reactivando_cambia_quien_corre(
    admin: Client, make_user: MakeClient, treg: TransformRegistry, audit_log: AuditReader
) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    ana = await editor(admin, make_user, gid)
    ref = await enabled_machine(admin, gid, SUB)
    assert (await enable(ana, gid, ref)).status_code == 200
    await add_dns(admin, gid, "a.ejemplo.com")
    await settle(ctx, 2)
    [entry] = await audit_log(action="transform.run")
    assert entry["actor"] == "ana"


async def test_caso_cerrado_no_dispara_datos_personales_y_el_cursor_avanza(
    admin: Client, treg: TransformRegistry
) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    ref = await create_machine(admin, PERSONAL)
    assert (await enable(admin, gid, ref, confirm=True)).status_code == 200
    cid = await case_of(gid)
    r = await admin.patch(f"/api/cases/{cid}", json={"status": "closed"})
    assert r.status_code == 200, r.text
    await add_dns(admin, gid, "d.ejemplo.com", type_id="rastro.Domain")
    await settle(ctx, 3)
    assert await trigger_runs(gid) == []
    assert (await trigger_row(gid, ref)).cursor_seq == (
        await admin.get(f"/api/graphs/{gid}/state")
    ).json()["version"]


async def test_revision_vencida_permite_desactivar_pero_no_activar(
    admin: Client, treg: TransformRegistry
) -> None:
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    ref = await enabled_machine(admin, gid, SUB)
    async with AsyncSession(get_engine()) as db:
        await db.execute(
            update(Case)
            .where(Case.id == uuid.UUID(await case_of(gid)))
            .values(review_date=date.today() - timedelta(1))
        )
        await db.commit()
    r = await admin.put(f"/api/graphs/{gid}/triggers/{ref}", json={"enabled": False})
    assert r.status_code == 200 and r.json()["enabled"] is False
    r = await enable(admin, gid, ref)
    assert r.status_code == 403 and r.json()["detail"] == "legal_basis_required"
    assert (await trigger_row(gid, ref)).enabled is False


async def test_machine_borrada_se_lleva_sus_triggers_y_el_barrido_sigue(
    admin: Client, treg: TransformRegistry, audit_log: AuditReader
) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    ref = await enabled_machine(admin, gid, SUB)
    keep = await enabled_machine(admin, gid, trigger_yaml("Otra", DNS, "demo.t.dns_sub"))
    assert (await admin.delete(f"/api/machines/{ref}")).status_code == 204
    assert [t["machine_ref"] for t in (await admin.get(f"/api/graphs/{gid}/triggers")).json()] == [
        keep
    ]
    await add_dns(admin, gid, "a.ejemplo.com")
    await settle(ctx, 3)  # no debe romperse por la fila desaparecida
    assert {r.trigger_ref for r in await trigger_runs(gid)} == {keep}
    assert len(await audit_log(action="machine.deleted")) == 1


async def _edit(admin: Client, ref: str, yaml: str) -> None:
    detail = (await admin.get(f"/api/machines/{ref}")).json()
    r = await admin.put(f"/api/machines/{ref}", json={"yaml": yaml, "version": detail["version"]})
    assert r.status_code == 200, r.text


async def test_machine_editada_sin_triggers_no_dispara(
    admin: Client, treg: TransformRegistry
) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    ref = await enabled_machine(admin, gid, SUB)
    await _edit(
        admin, ref, "display_name: Sub\ninput: rastro.DNSName\nsteps:\n  - run: demo.t.dns_sub\n"
    )
    await add_dns(admin, gid, "a.ejemplo.com")
    await settle(ctx, 3)  # no debe romperse
    assert await trigger_runs(gid) == []
    assert (await admin.get(f"/api/graphs/{gid}/triggers")).status_code == 200


async def test_machine_editada_que_ahora_pide_confirmacion_no_dispara(
    admin: Client, treg: TransformRegistry
) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    ref = await enabled_machine(admin, gid, SUB)
    await _edit(admin, ref, PERSONAL)
    await add_dns(admin, gid, "d.ejemplo.com", type_id="rastro.Domain")
    await settle(ctx, 3)
    assert await trigger_runs(gid) == []
    version = (await admin.get(f"/api/graphs/{gid}/state")).json()["version"]
    assert (await trigger_row(gid, ref)).cursor_seq == version


async def test_los_avisos_son_del_que_activo_y_sin_valores(
    admin: Client, make_user: MakeClient, treg: TransformRegistry
) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    ana = await editor(admin, make_user, gid)
    await enabled_machine(ana, gid, SUB)
    await admin.put("/api/admin/machines/settings", json={"triggers_per_graph_hour": 1})
    await add_dns(admin, gid, SENTINEL, "otra.ejemplo.com")
    await settle(ctx, 3)
    mine = await inbox(ana, "trigger_throttled")
    assert len(mine) == 1 and mine[0]["payload"]["case_id"] == await case_of(gid)
    assert SENTINEL not in str(mine[0]) and "ejemplo" not in str(mine[0]["payload"])
    assert await inbox(admin, "trigger_throttled") == []  # el admin no es quien lo activó
