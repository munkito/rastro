"""La machine cambia después de confirmarla (hallazgos de seguridad F2, F13 y F16 del 21/12/2026).

- Una programación o un trigger de otra persona no corre la versión nueva con `confirmed`: lo
  pierde, se audita y se avisa a su dueño una vez; se reconfirma con el PATCH o el PUT de siempre.
- Al lanzar a mano, la huella que se revisó (`definition_sha256` del detalle) debe seguir siendo
  la actual (`409 machine_changed`).
"""

from datetime import datetime

from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.main import app
from tests.conftest import AuditReader, Client, MakeClient
from tests.f5adv_sched_support import ctx_for, cycle, mk_sched, notices, runs_of, sched_row
from tests.graph_api_helpers import add, new_graph, post_ok
from tests.machine_run_fixtures import create_machine, graph_dns, launch, tick, wctx
from tests.schedule_fixtures import PERSONAL_MACHINE, WATCH_MACHINE, Clock, Watch, watch
from tests.trigger_fixtures import enable, notifications, trigger_row, trigger_runs, trigger_yaml

__all__ = ["watch"]
pytest_plugins = ["tests.trigger_fixtures"]

PERSONAL_V2 = PERSONAL_MACHINE.replace("Con datos personales", "Con datos personales v2")
TRIGGER = trigger_yaml(
    "Personal", "entity.type == 'rastro.Domain'", "demo.x.personal", "rastro.Domain"
)
TRIGGER_V2 = TRIGGER.replace("Personal\n", "Personal v2\n", 1)


async def _edit(client: Client, ref: str, yaml_text: str) -> None:
    version = (await client.get(f"/api/machines/{ref}")).json()["version"]
    r = await client.put(f"/api/machines/{ref}", json={"yaml": yaml_text, "version": version})
    assert r.status_code == 200, r.text


async def _domain_graph(client: Client) -> tuple[str, list[str]]:
    _, gid = await new_graph(client)
    res = await post_ok(client, gid, 0, add("ejemplo.com"))
    return gid, [f["id"] for f in res["results"][0]["effects"] if f["kind"] == "id_map"]


async def test_editar_la_machine_quita_la_confirmacion_de_la_programacion_de_otro(
    watch: Watch, make_user: MakeClient, audit_log: AuditReader
) -> None:
    ana, luis = await make_user("ana"), await make_user("luis")
    ref = await create_machine(ana, PERSONAL_MACHINE)
    gid, ids = await _domain_graph(luis)
    s = await mk_sched(luis, gid, ref, ids, confirm=True)
    assert s["confirmed"] is True
    await _edit(ana, ref, PERSONAL_V2)

    clock = Clock(datetime.fromisoformat(s["next_run_at"]))
    await cycle(ctx_for(watch, clock))
    [run] = await runs_of(s["id"])
    assert run.confirmed is False  # la versión nueva no corre confirmada
    assert run.status == "waiting_user" and run.prompt is not None and run.prompt["implicit"]
    row = await sched_row(s["id"])
    assert row.confirmed is False and row.definition_sha256 == run.definition_sha256
    changed = [n for n in await notices(luis) if n["kind"] == "schedule_machine_changed"]
    assert len(changed) == 1 and changed[0]["payload"]["schedule_id"] == s["id"]
    assert not [n for n in await notices(ana) if n["kind"] == "schedule_machine_changed"]
    [entry] = await audit_log(action="schedule.machine_changed")
    assert entry["details"]["was_confirmed"] is True

    # el aviso sale una vez
    clock.advance(hours=1)
    await cycle(ctx_for(watch, clock))
    assert len([n for n in await notices(luis) if n["kind"] == "schedule_machine_changed"]) == 1

    # se reconfirma con el PATCH de siempre
    url = f"/api/schedules/{s['id']}"
    r = await luis.patch(url, json={"cron": "0 9 * * *"})
    assert (r.status_code, r.json()["detail"]) == (428, "confirmation_required")
    r = await luis.patch(url, json={"enabled": True})
    assert (r.status_code, r.json()["detail"]) == (428, "confirmation_required")
    r = await luis.patch(url, json={"enabled": True, "confirm": True})
    assert r.status_code == 200 and r.json()["confirmed"] is True


async def test_editar_antes_del_disparo_obliga_a_reconfirmar_en_el_patch(
    watch: Watch, make_user: MakeClient
) -> None:
    ana, luis = await make_user("ana"), await make_user("luis")
    ref = await create_machine(ana, PERSONAL_MACHINE)
    gid, ids = await _domain_graph(luis)
    s = await mk_sched(luis, gid, ref, ids, confirm=True)
    await _edit(ana, ref, PERSONAL_V2)
    # cambiar solo la hora no confirma la versión nueva sin decirlo
    r = await luis.patch(f"/api/schedules/{s['id']}", json={"cron": "0 9 * * *"})
    assert (r.status_code, r.json()["detail"]) == (428, "confirmation_required")
    r = await luis.patch(f"/api/schedules/{s['id']}", json={"cron": "0 9 * * *", "confirm": True})
    assert r.status_code == 200 and r.json()["confirmed"] is True
    clock = Clock(datetime.fromisoformat(r.json()["next_run_at"]))
    await cycle(ctx_for(watch, clock))
    [run] = await runs_of(s["id"])
    assert run.confirmed is True
    assert not [n for n in await notices(luis) if n["kind"] == "schedule_machine_changed"]


async def test_un_comentario_no_cambia_la_huella(watch: Watch, make_user: MakeClient) -> None:
    ana = await make_user("ana")
    ref = await create_machine(ana, PERSONAL_MACHINE)
    gid, ids = await _domain_graph(ana)
    s = await mk_sched(ana, gid, ref, ids, confirm=True)
    await _edit(ana, ref, "# solo un comentario\n" + PERSONAL_MACHINE)
    await cycle(ctx_for(watch, Clock(datetime.fromisoformat(s["next_run_at"]))))
    [run] = await runs_of(s["id"])
    assert run.confirmed is True and (await sched_row(s["id"])).confirmed is True


async def test_editar_la_machine_quita_la_confirmacion_del_trigger_de_otro(
    make_user: MakeClient, treg: TransformRegistry, audit_log: AuditReader
) -> None:
    ctx = {**wctx(treg), "machines": app.state.machines}
    ana, luis = await make_user("ana"), await make_user("luis")
    ref = await create_machine(ana, TRIGGER)
    gid, _ = await _domain_graph(luis)
    r = await enable(luis, gid, ref, confirm=True)
    assert r.status_code == 200 and r.json()["confirmed"] is True
    await _edit(ana, ref, TRIGGER_V2)

    version = (await luis.get(f"/api/graphs/{gid}/state")).json()["version"]
    await post_ok(luis, gid, version, add("otro.com"))
    await tick(ctx)
    assert await trigger_runs(gid) == []  # sin la confirmación no dispara
    row = await trigger_row(gid, ref)
    assert row.confirmed is False and row.enabled is True
    [notice] = await notifications("trigger_machine_changed")
    assert notice.payload["machine_ref"] == ref and notice.payload["reason"] == "machine_changed"
    [entry] = await audit_log(action="trigger.machine_changed")
    assert entry["actor"] == "luis" and entry["details"]["was_confirmed"] is True
    await tick(ctx)
    assert len(await notifications("trigger_machine_changed")) == 1

    # se reconfirma con el PUT de siempre y vuelve a disparar
    assert (await enable(luis, gid, ref)).status_code == 428
    r = await enable(luis, gid, ref, confirm=True)
    assert r.status_code == 200 and r.json()["confirmed"] is True
    version = (await luis.get(f"/api/graphs/{gid}/state")).json()["version"]
    await post_ok(luis, gid, version, add("tercero.com"))
    await tick(ctx)
    assert len(await trigger_runs(gid)) == 1


async def test_lanzar_con_la_huella_revisada(watch: Watch, make_user: MakeClient) -> None:
    ana = await make_user("ana")
    ref = await create_machine(ana, WATCH_MACHINE)
    gid, ids = await graph_dns(ana, "www.ejemplo.com")
    seen = (await ana.get(f"/api/machines/{ref}")).json()["definition_sha256"]
    assert isinstance(seen, str) and len(seen) == 64
    await _edit(ana, ref, WATCH_MACHINE.replace("Vigilancia", "Vigilancia v2"))
    now = (await ana.get(f"/api/machines/{ref}")).json()["definition_sha256"]
    assert now != seen

    r = await launch(ana, gid, ref, ids, definition_sha256=seen)
    assert (r.status_code, r.json()["detail"]) == (409, "machine_changed")
    assert r.json()["definition_sha256"] == now
    r = await launch(ana, gid, ref, ids, definition_sha256="x" * 64)
    assert r.status_code == 422
    r = await launch(ana, gid, ref, ids, definition_sha256=now)
    assert r.status_code == 202, r.text
    assert r.json()["definition_sha256"] == now
