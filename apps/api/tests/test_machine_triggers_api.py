"""Activar triggers por grafo (F5-16; docs/api/F5.md §4) e interruptor del admin (§4.1)."""

from typing import Any

from rastro_api.core.transforms.registry import TransformRegistry
from tests.conftest import AuditReader, Client, MakeClient
from tests.graph_api_helpers import add, post_ok
from tests.machine_run_fixtures import FLOW, add_member, create_machine, graph_dns
from tests.trigger_fixtures import DNS, enable, trigger_row, trigger_yaml

pytest_plugins = ["tests.trigger_fixtures"]

SUB = trigger_yaml("Sub", DNS, "demo.t.dns_sub")
PERSONAL = trigger_yaml(
    "Personal", "entity.type == 'rastro.Domain'", "demo.x.personal", "rastro.Domain"
)
DISCLAIMER = trigger_yaml(
    "Condiciones", "entity.type == 'rastro.Domain'", "demo.x.disclaimer", "rastro.Domain"
)


async def test_activar_lista_y_desactivar(
    admin: Client, treg: TransformRegistry, audit_log: AuditReader
) -> None:
    ref = await create_machine(admin, SUB)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    r = await enable(admin, gid, ref)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["enabled"] is True and body["machine_ref"] == ref
    assert body["enabled_by"]["username"] == "root" and body["globally_disabled"] is False
    assert body["triggers"] == [{"when": DNS, "run": "demo.t.dns_sub", "limit": None}]
    assert body["cursor_seq"] >= 1  # empieza en lo más reciente: no dispara sobre lo que ya hay
    [listed] = (await admin.get(f"/api/graphs/{gid}/triggers")).json()
    assert listed["machine_ref"] == ref and listed["display_name"] == "Sub"
    [entry] = await audit_log(action="trigger.enabled")
    assert entry["target"] == ref and entry["details"]["graph_id"] == gid
    r = await admin.put(f"/api/graphs/{gid}/triggers/{ref}", json={"enabled": False})
    assert r.status_code == 200 and r.json()["enabled"] is False
    assert len(await audit_log(action="trigger.disabled")) == 1


async def test_reactivar_no_mueve_el_cursor_y_cambia_quien_corre(
    admin: Client, make_user: MakeClient, treg: TransformRegistry
) -> None:
    ref = await create_machine(admin, SUB)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    await enable(admin, gid, ref)
    before = (await trigger_row(gid, ref)).cursor_seq
    await post_ok(admin, gid, before, add("a.ejemplo.com", type_id="rastro.DNSName"))
    ana = await make_user("ana")
    await add_member(admin, gid, "ana", "editor")
    r = await enable(ana, gid, ref)
    assert r.status_code == 200 and r.json()["enabled_by"]["username"] == "ana"
    assert (await trigger_row(gid, ref)).cursor_seq == before


async def test_permisos_y_errores(
    admin: Client, make_user: MakeClient, treg: TransformRegistry
) -> None:
    ref = await create_machine(admin, SUB)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    viewer = await make_user("vera", role="viewer")
    await add_member(admin, gid, "vera", "viewer")
    assert (await enable(viewer, gid, ref)).status_code == 403
    assert (await viewer.get(f"/api/graphs/{gid}/triggers")).status_code == 200
    ana = await make_user("ana")
    assert (await enable(ana, gid, ref)).status_code == 404  # no ve el caso
    assert (await enable(admin, gid, "custom.no-existe")).status_code == 404
    no_triggers = await create_machine(admin, FLOW)
    r = await enable(admin, gid, no_triggers)
    assert r.status_code == 422 and r.json()["detail"] == "no_triggers"
    r = await admin.put(f"/api/graphs/{gid}/triggers/{ref}", json={"enabled": True, "x": 1})
    assert r.status_code == 422


async def test_confirmacion_y_disclaimer(
    admin: Client, treg: TransformRegistry, audit_log: AuditReader
) -> None:
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    ref = await create_machine(admin, PERSONAL)
    r = await enable(admin, gid, ref)
    assert r.status_code == 428 and r.json()["detail"] == "confirmation_required"
    assert r.json()["reasons"] == ["personal_data"]
    r = await enable(admin, gid, ref, confirm=True)
    assert r.status_code == 200 and r.json()["confirmed"] is True
    ref = await create_machine(admin, DISCLAIMER)
    r = await enable(admin, gid, ref)
    assert r.status_code == 428 and r.json()["detail"] == "disclaimer_required"
    assert r.json()["disclaimers"][0]["transform"] == "demo.x.disclaimer"
    r = await enable(admin, gid, ref, disclaimers_accepted=True)
    assert r.status_code == 200, r.text
    assert len(await audit_log(action="transform.disclaimer_accepted")) == 1


async def _settings(client: Client, **body: Any) -> Any:
    return await client.put("/api/admin/machines/settings", json=body)


async def test_interruptor_del_admin(
    admin: Client, make_user: MakeClient, treg: TransformRegistry, audit_log: AuditReader
) -> None:
    got = (await admin.get("/api/admin/machines/settings")).json()
    assert got["triggers_enabled"] is True and got["triggers_per_graph_hour"] is None
    assert got["effective"] == {"triggers": True, "schedules": True, "triggers_per_graph_hour": 200}
    assert got["env"] == {"triggers": True, "schedules": True, "triggers_per_graph_hour": 200}
    r = await _settings(admin, triggers_enabled=False, triggers_per_graph_hour=50)
    assert r.status_code == 200, r.text
    assert r.json()["effective"]["triggers"] is False and r.json()["updated_by"] == "root"
    assert r.json()["effective"]["triggers_per_graph_hour"] == 50
    [entry] = await audit_log(action="machine.settings_changed")
    assert entry["details"]["changes"]["triggers_enabled"] == [True, False]
    r = await _settings(admin, triggers_per_graph_hour=None)
    assert r.json()["triggers_per_graph_hour"] is None
    assert r.json()["effective"]["triggers_per_graph_hour"] == 200
    assert r.json()["triggers_enabled"] is False  # lo que no viene no cambia
    assert (await _settings(admin, triggers_per_graph_hour=0)).status_code == 422
    assert (await _settings(admin, triggers_per_graph_hour=10_001)).status_code == 422
    assert (await _settings(admin, otro=True)).status_code == 422
    ana = await make_user("ana")
    assert (await ana.get("/api/admin/machines/settings")).status_code == 403
    assert (await _settings(ana, triggers_enabled=True)).status_code == 403
    # activar con el interruptor apagado se guarda, pero avisa
    ref = await create_machine(admin, SUB)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    r = await enable(admin, gid, ref)
    assert r.status_code == 200 and r.json()["globally_disabled"] is True
