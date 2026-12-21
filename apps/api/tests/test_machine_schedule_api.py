"""CRUD de programaciones (F5-18; docs/api/F5.md §5): cron, zona, confirmación y permisos."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.db.base import get_engine
from rastro_api.db.models import Case
from tests.conftest import AuditReader, Client, MakeClient
from tests.graph_api_helpers import add, new_graph, post_ok
from tests.machine_run_fixtures import add_member, case_of, create_machine, graph_dns
from tests.schedule_fixtures import PERSONAL_MACHINE, WATCH_MACHINE, Watch, schedule_body, watch

__all__ = ["watch"]


async def _setup(client: Client) -> tuple[str, str, list[str]]:
    ref = await create_machine(client, WATCH_MACHINE)
    gid, ids = await graph_dns(client, "www.ejemplo.com")
    return ref, gid, ids


async def test_crear_listar_ver_editar_y_borrar(
    watch: Watch, make_user: MakeClient, audit_log: AuditReader
) -> None:
    ana = await make_user("ana")
    ref, gid, ids = await _setup(ana)
    r = await ana.post(f"/api/graphs/{gid}/schedules", json=schedule_body(ref, ids))
    assert r.status_code == 201, r.text
    s = r.json()
    assert s["cron"] == "0 * * * *" and s["tz"] == "Europe/Madrid" and s["enabled"] is True
    assert s["entity_ids"] == ids and s["display_name"] == "Vigilancia"
    assert len(s["next_runs"]) == 3 and s["next_run_at"] == s["next_runs"][0]
    assert s["created_by"]["username"] == "ana" and s["stopped_reason"] is None
    assert [x["id"] for x in (await ana.get(f"/api/graphs/{gid}/schedules")).json()] == [s["id"]]
    assert (await ana.get(f"/api/schedules/{s['id']}")).json()["id"] == s["id"]

    r = await ana.patch(f"/api/schedules/{s['id']}", json={"enabled": False})
    assert r.status_code == 200, r.text
    assert r.json()["enabled"] is False and r.json()["next_run_at"] is None
    assert r.json()["next_runs"] == []
    r = await ana.patch(f"/api/schedules/{s['id']}", json={"enabled": True, "cron": "30 7 * * 1"})
    assert r.status_code == 200, r.text
    assert r.json()["cron"] == "30 7 * * 1" and r.json()["next_run_at"]
    assert (await ana.delete(f"/api/schedules/{s['id']}")).status_code == 204
    assert (await ana.get(f"/api/schedules/{s['id']}")).status_code == 404
    actions = [e["action"] for e in await audit_log() if e["action"].startswith("schedule.")]
    assert actions.count("schedule.updated") == 2
    assert {"schedule.created", "schedule.deleted"} <= set(actions)


async def test_cron_y_zona_invalidos(watch: Watch, make_user: MakeClient) -> None:
    ana = await make_user("ana")
    ref, gid, ids = await _setup(ana)
    url = f"/api/graphs/{gid}/schedules"
    for cron, code in (("* * * * *", "cron_minute"), ("0,30 * * * *", "cron_minute"),
                       ("0 25 * * *", "cron_range"), ("0 * *", "cron_fields")):  # fmt: skip
        r = await ana.post(url, json=schedule_body(ref, ids, cron=cron))
        assert (r.status_code, r.json()["detail"]) == (422, "cron_invalid"), cron
        assert r.json()["problem"]["code"] == code, (cron, r.json())
    for tz in ("Marte/Olimpo", "../../etc/passwd", " UTC", "Europe/Madrid\x00"):
        r = await ana.post(url, json=schedule_body(ref, ids, tz=tz))
        assert (r.status_code, r.json()["detail"]) == (422, "tz_invalid"), tz
    assert (await ana.get(url)).json() == []


async def test_entradas_y_webhook(watch: Watch, make_user: MakeClient) -> None:
    ana = await make_user("ana")
    ref, gid, ids = await _setup(ana)
    url = f"/api/graphs/{gid}/schedules"
    for raw, code in (
        (["x"], "invalid_entity_id"), ([], "invalid_entity_count"),
        ([str(uuid.uuid4())], "entity_not_found"),
    ):  # fmt: skip
        r = await ana.post(url, json=schedule_body(ref, raw))
        assert (r.status_code, r.json()["detail"]) == (422, code)
    dom = await post_ok(ana, gid, 1, add("192.0.2.9", type_id="rastro.IPv4Address"))
    dom_id = next(f["id"] for f in dom["results"][0]["effects"] if f["kind"] == "id_map")
    r = await ana.post(url, json=schedule_body(ref, [dom_id]))
    assert (r.status_code, r.json()["detail"]) == (422, "not_applicable")
    r = await ana.post(url, json=schedule_body(ref, ids, webhook_id=str(uuid.uuid4())))
    assert (r.status_code, r.json()["detail"]) == (422, "webhook_not_found")
    r = await ana.post(url, json=schedule_body("custom.no", ids))
    assert (r.status_code, r.json()["detail"]) == (404, "not_found")


async def test_confirmacion_al_crear_y_al_activar(watch: Watch, make_user: MakeClient) -> None:
    ana = await make_user("ana")
    ref = await create_machine(ana, PERSONAL_MACHINE)
    _, gid = await new_graph(ana)
    res = await post_ok(ana, gid, 0, add("ejemplo.com"))
    ids = [f["id"] for f in res["results"][0]["effects"] if f["kind"] == "id_map"]
    url = f"/api/graphs/{gid}/schedules"
    r = await ana.post(url, json=schedule_body(ref, ids))
    assert (r.status_code, r.json()["detail"]) == (428, "confirmation_required")
    assert r.json()["reasons"] == ["personal_data"]
    # desactivada no hace falta confirmar; al activarla, sí
    r = await ana.post(url, json=schedule_body(ref, ids, enabled=False))
    assert r.status_code == 201, r.text
    assert r.json()["confirmed"] is False
    sid = r.json()["id"]
    r = await ana.patch(f"/api/schedules/{sid}", json={"enabled": True})
    assert (r.status_code, r.json()["detail"]) == (428, "confirmation_required")
    r = await ana.patch(f"/api/schedules/{sid}", json={"enabled": True, "confirm": True})
    assert r.status_code == 200, r.text
    assert r.json()["confirmed"] is True and r.json()["enabled"] is True
    # cambiar solo la hora no pide confirmar otra vez
    r = await ana.patch(f"/api/schedules/{sid}", json={"cron": "0 8 * * *"})
    assert r.status_code == 200, r.text


async def test_permisos(watch: Watch, make_user: MakeClient, admin: Client) -> None:
    ana = await make_user("ana")
    ref, gid, ids = await _setup(ana)
    s = (await ana.post(f"/api/graphs/{gid}/schedules", json=schedule_body(ref, ids))).json()
    luis = await make_user("luis")
    # sin acceso al caso: 404 en todo
    assert (await luis.get(f"/api/graphs/{gid}/schedules")).status_code == 404
    assert (await luis.get(f"/api/schedules/{s['id']}")).status_code == 404
    assert (await luis.delete(f"/api/schedules/{s['id']}")).status_code == 404
    # lector del caso: ve, pero no crea ni edita
    await add_member(admin, gid, "luis", "viewer")
    assert (await luis.get(f"/api/schedules/{s['id']}")).status_code == 200
    r = await luis.post(f"/api/graphs/{gid}/schedules", json=schedule_body(ref, ids))
    assert r.status_code == 403
    # editor del caso, pero no su autor: 403
    await add_member(admin, gid, "luis", "editor")
    r = await luis.patch(f"/api/schedules/{s['id']}", json={"enabled": False})
    assert r.status_code == 403
    assert (await luis.delete(f"/api/schedules/{s['id']}")).status_code == 403
    # un admin sí
    r = await admin.patch(f"/api/schedules/{s['id']}", json={"enabled": False})
    assert r.status_code == 200, r.text
    assert (await admin.delete(f"/api/schedules/{s['id']}")).status_code == 204


async def test_base_juridica_vencida_no_deja_activar(watch: Watch, make_user: MakeClient) -> None:
    ana = await make_user("ana")
    ref, gid, ids = await _setup(ana)
    async with AsyncSession(get_engine()) as db:
        yesterday = datetime.now(UTC).date() - timedelta(days=1)
        await db.execute(
            update(Case)
            .where(Case.id == uuid.UUID(await case_of(gid)))
            .values(review_date=yesterday)
        )
        await db.commit()
    r = await ana.post(f"/api/graphs/{gid}/schedules", json=schedule_body(ref, ids))
    assert (r.status_code, r.json()["detail"]) == (403, "legal_basis_required")
    r = await ana.post(f"/api/graphs/{gid}/schedules", json=schedule_body(ref, ids, enabled=False))
    assert r.status_code == 201, r.text


async def test_desactivar_aunque_la_machine_no_este_disponible(
    watch: Watch, make_user: MakeClient, admin: Client
) -> None:
    ana = await make_user("ana")
    ref, gid, ids = await _setup(ana)
    s = (await ana.post(f"/api/graphs/{gid}/schedules", json=schedule_body(ref, ids))).json()
    r = await admin.put("/api/admin/transforms/watch.x.list", json={"enabled": False})
    assert r.status_code == 200, r.text
    r = await ana.patch(f"/api/schedules/{s['id']}", json={"enabled": False})
    assert r.status_code == 200, r.text
    r = await ana.patch(f"/api/schedules/{s['id']}", json={"enabled": True})
    assert (r.status_code, r.json()["detail"]) == (409, "machine_unavailable")
