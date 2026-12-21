"""Programaciones: tope por usuario y confirmación ligada a la definición revisada
(hallazgos de seguridad F10 y F14 del 21/12/2026)."""

import pytest

from rastro_api.core.machines import caps
from tests.conftest import Client, MakeClient
from tests.graph_api_helpers import add, new_graph, post_ok
from tests.machine_run_fixtures import create_machine, graph_dns
from tests.schedule_fixtures import PERSONAL_MACHINE, WATCH_MACHINE, Watch, schedule_body, watch

__all__ = ["watch"]


async def test_tope_de_programaciones_activas_por_usuario(
    watch: Watch, make_user: MakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(caps, "MAX_SCHEDULES_PER_USER", 2, raising=False)
    ana, luis = await make_user("ana"), await make_user("luis")
    ref = await create_machine(ana, WATCH_MACHINE)
    made = []
    for _ in range(3):  # un grafo cada una: el tope por grafo no interviene
        gid, ids = await graph_dns(ana, "www.ejemplo.com")
        made.append((gid, ids))
    first = await ana.post(
        f"/api/graphs/{made[0][0]}/schedules", json=schedule_body(ref, made[0][1])
    )
    assert first.status_code == 201, first.text
    second = await ana.post(
        f"/api/graphs/{made[1][0]}/schedules", json=schedule_body(ref, made[1][1])
    )
    assert second.status_code == 201, second.text
    third = await ana.post(
        f"/api/graphs/{made[2][0]}/schedules", json=schedule_body(ref, made[2][1])
    )
    assert third.status_code == 429, third.text
    assert third.json()["detail"] == "schedule_limit" and third.json()["limit"] == 2
    # las desactivadas no cuentan
    off = await ana.post(
        f"/api/graphs/{made[2][0]}/schedules", json=schedule_body(ref, made[2][1], enabled=False)
    )
    assert off.status_code == 201, off.text
    # reactivarla pasaría del tope
    r = await ana.patch(f"/api/schedules/{off.json()['id']}", json={"enabled": True})
    assert r.status_code == 429 and r.json()["detail"] == "schedule_limit"
    # el tope es de cada usuario
    lgid, lids = await graph_dns(luis, "www.otro.com")
    lref = await create_machine(luis, WATCH_MACHINE.replace("Vigilancia", "Vigilancia 2"))
    ok = await luis.post(f"/api/graphs/{lgid}/schedules", json=schedule_body(lref, lids))
    assert ok.status_code == 201, ok.text


async def _domain_graph(client: Client) -> tuple[str, list[str]]:
    _, gid = await new_graph(client)
    res = await post_ok(client, gid, 0, add("ejemplo.com"))
    return gid, [f["id"] for f in res["results"][0]["effects"] if f["kind"] == "id_map"]


async def _sha(client: Client, ref: str) -> str:
    sha: str = (await client.get(f"/api/machines/{ref}")).json()["definition_sha256"]
    return sha


async def test_crear_con_la_huella_revisada_y_con_otra(watch: Watch, make_user: MakeClient) -> None:
    ana = await make_user("ana")
    ref = await create_machine(ana, WATCH_MACHINE)
    gid, ids = await graph_dns(ana, "www.ejemplo.com")
    url = f"/api/graphs/{gid}/schedules"
    r = await ana.post(url, json=schedule_body(ref, ids, definition_sha256="0" * 64))
    assert r.status_code == 409 and r.json()["detail"] == "machine_changed", r.text
    assert r.json()["definition_sha256"] == await _sha(ana, ref)
    assert (await ana.get(url)).json() == []  # no se creó nada
    good = schedule_body(ref, ids, definition_sha256=await _sha(ana, ref))
    r = await ana.post(url, json=good)
    assert r.status_code == 201, r.text


async def test_confirmar_una_programacion_exige_la_huella_vigente(
    watch: Watch, make_user: MakeClient
) -> None:
    ana = await make_user("ana")
    ref = await create_machine(ana, PERSONAL_MACHINE)
    gid, ids = await graph_dns(ana, "www.ejemplo.com")
    # una machine de datos personales; se revisó su versión 1 y luego se edita
    old = await _sha(ana, ref)
    version = (await ana.get(f"/api/machines/{ref}")).json()["version"]
    v2 = PERSONAL_MACHINE.replace("Con datos personales", "Con datos personales v2")
    assert (
        await ana.put(f"/api/machines/{ref}", json={"yaml": v2, "version": version})
    ).status_code == 200
    r = await ana.post(
        f"/api/graphs/{gid}/schedules",
        json=schedule_body(
            ref, ids, confirm=True, disclaimers_accepted=True, definition_sha256=old
        ),
    )
    assert r.status_code == 409 and r.json()["detail"] == "machine_changed", r.text
    # PATCH al activar también
    dgid, dids = await _domain_graph(ana)
    base = schedule_body(ref, dids, enabled=False)
    made = await ana.post(f"/api/graphs/{dgid}/schedules", json=base)
    assert made.status_code == 201, made.text
    s = made.json()
    r = await ana.patch(
        f"/api/schedules/{s['id']}",
        json={
            "enabled": True,
            "confirm": True,
            "disclaimers_accepted": True,
            "definition_sha256": old,
        },
    )
    assert r.status_code == 409 and r.json()["detail"] == "machine_changed", r.text
