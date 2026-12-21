"""Adversariales F5 · E6: permisos de programaciones y avisos, paginación, campos inyectados y
webhooks adjuntos (F5-18, F5-20; F5.md §5 y §6.1). Caja negra."""
# ruff: noqa: E501

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.db.base import get_engine
from rastro_api.db.models import User
from rastro_api.db.notification_models import Notification
from tests.conftest import Client, MakeClient
from tests.f5adv_sched_support import ctx_for, cycle, mk_hook, mk_sched, notices, runs_of, sched_row
from tests.graph_api_helpers import add, new_graph, post_ok
from tests.machine_run_fixtures import add_member, create_machine, graph_dns
from tests.schedule_fixtures import (
    PERSONAL_MACHINE,
    WATCH_MACHINE,
    Clock,
    Receiver,
    Watch,
    schedule_body,
    watch,
)

__all__ = ["watch"]


async def _setup(c: Client, *vals: str) -> tuple[str, str, list[str]]:
    ref = await create_machine(c, WATCH_MACHINE)
    gid, ids = await graph_dns(c, *(vals or ("www.ejemplo.com",)))
    return ref, gid, ids


async def _seed(username: str, n: int, *, same_instant: bool = False) -> list[str]:
    at = datetime.now(UTC) - timedelta(hours=1)
    async with AsyncSession(get_engine()) as db:
        uid = await db.scalar(select(User.id).where(User.username == username))
        rows = [
            Notification(id=uuid.uuid4(), user_id=uid, kind="schedule_diff",
                         payload={"counts": {"new": i}},
                         **({"created_at": at} if same_instant else {}))
            for i in range(n)
        ]  # fmt: skip
        ids = [str(x.id) for x in rows]
        db.add_all(rows)
        await db.commit()
        return ids


# ---------- avisos ----------


async def test_paginar_con_marcas_de_tiempo_iguales_no_pierde_ni_repite(
    make_user: MakeClient,
) -> None:
    ana = await make_user("ana")
    ids = set(await _seed("ana", 37, same_instant=True))
    seen: list[str] = []
    before: str | None = None
    for _ in range(40):
        params: dict[str, Any] = {"limit": 7}
        if before:
            params["before"] = before
        page = (await ana.get("/api/notifications", params=params)).json()["items"]
        if not page:
            break
        seen += [i["id"] for i in page]
        before = page[-1]["id"]
    assert len(seen) == len(set(seen)) and set(seen) == ids


async def test_limites_de_limit_y_formas_raras(make_user: MakeClient) -> None:
    ana = await make_user("ana")
    await _seed("ana", 120)
    got = (await ana.get("/api/notifications", params={"limit": 100})).json()
    assert len(got["items"]) == 100 and got["unread"] == 120
    assert len((await ana.get("/api/notifications")).json()["items"]) == 50
    assert len((await ana.get("/api/notifications", params={"limit": 1})).json()["items"]) == 1
    for bad in ("0", "-1", "abc", "1.5", "", "1e2", "101", "100000"):
        r = await ana.get("/api/notifications", params={"limit": bad})
        assert r.status_code in (200, 422), bad
        if r.status_code == 200:
            assert 1 <= len(r.json()["items"]) <= 100, bad
    assert (await ana.get("/api/notifications", params={"limit": 0})).status_code == 422
    assert (await ana.get("/api/notifications", params={"limit": 101})).status_code == 422
    for unread in ("maybe", "2", "yes-please"):
        assert (await ana.get("/api/notifications", params={"unread": unread})).status_code == 422


async def test_before_ajeno_inexistente_o_malformado(make_user: MakeClient, admin: Client) -> None:
    ana = await make_user("ana")
    await _seed("ana", 2)
    other = (await _seed("root", 1))[0]
    for before in (other, str(uuid.uuid4()), "no-es-uuid", "' OR 1=1 --", "0" * 200, "%00", "null"):
        r = await ana.get("/api/notifications", params={"before": before})
        assert r.status_code == 422, before
        if len(before) <= 64:
            assert r.json()["detail"] == "invalid_before", before
    # y el cursor propio sigue valiendo
    first = (await ana.get("/api/notifications")).json()["items"][0]["id"]
    assert (await ana.get("/api/notifications", params={"before": first})).status_code == 200


async def test_leer_lo_ajeno_no_cambia_nada(make_user: MakeClient, admin: Client) -> None:
    ana = await make_user("ana")
    mine = (await _seed("ana", 2))[0]
    theirs = (await _seed("root", 3))[0]
    assert (await ana.post(f"/api/notifications/{theirs}/read")).status_code == 404
    assert (await admin.get("/api/notifications")).json()["unread"] == 3
    assert (await ana.post("/api/notifications/read-all")).status_code == 204
    assert (await admin.get("/api/notifications")).json()["unread"] == 3
    assert (await admin.post(f"/api/notifications/{mine}/read")).status_code == 404
    items = (await ana.get("/api/notifications")).json()["items"]
    assert all(i["read_at"] for i in items)
    for path in ("/api/notifications/%00/read", "/api/notifications/../read"):
        assert (await ana.post(path)).status_code in (404, 405, 422)


async def test_forma_de_los_avisos_y_sin_sesion(make_user: MakeClient, anon: Client) -> None:
    ana = await make_user("ana")
    await _seed("ana", 1)
    body = (await ana.get("/api/notifications")).json()
    assert set(body) == {"items", "unread"}
    assert set(body["items"][0]) == {"id", "kind", "payload", "created_at", "read_at"}
    for call in (anon.get("/api/notifications"), anon.post("/api/notifications/read-all"),
                 anon.post(f"/api/notifications/{uuid.uuid4()}/read")):  # fmt: skip
        assert (await call).status_code == 401


async def test_marcar_leido_a_la_vez_es_idempotente(make_user: MakeClient) -> None:
    ana = await make_user("ana")
    ids = await _seed("ana", 5)
    rs = await asyncio.gather(*[ana.post(f"/api/notifications/{ids[0]}/read") for _ in range(5)],
                              *[ana.post("/api/notifications/read-all") for _ in range(3)])  # fmt: skip
    assert {r.status_code for r in rs} == {204}
    assert (await ana.get("/api/notifications")).json()["unread"] == 0


# ---------- permisos de las programaciones ----------


async def test_nadie_ve_ni_toca_lo_de_otro_caso(
    watch: Watch, make_user: MakeClient, admin: Client
) -> None:
    ana, luis = await make_user("ana"), await make_user("luis")
    ref, gid, ids = await _setup(ana)
    s = await mk_sched(ana, gid, ref, ids)
    sid = s["id"]
    mine = await _setup(luis)
    for call in (
        luis.get(f"/api/graphs/{gid}/schedules"), luis.get(f"/api/schedules/{sid}"),
        luis.post(f"/api/graphs/{gid}/schedules", json=schedule_body(ref, ids)),
        luis.patch(f"/api/schedules/{sid}", json={"enabled": False}), luis.delete(f"/api/schedules/{sid}"),
    ):  # fmt: skip
        assert (await call).status_code == 404
    # entradas de un grafo propio en un grafo ajeno, y a la inversa
    r = await luis.post(f"/api/graphs/{mine[1]}/schedules", json=schedule_body(mine[0], ids))
    assert (r.status_code, r.json()["detail"]) == (422, "entity_not_found")
    assert (await sched_row(sid)).enabled and (
        await ana.get(f"/api/schedules/{sid}")
    ).status_code == 200
    assert (await admin.get(f"/api/schedules/{sid}")).status_code in (200, 404)


async def test_entradas_de_otro_grafo_del_mismo_usuario(
    watch: Watch, make_user: MakeClient
) -> None:
    ana = await make_user("ana")
    ref, gid, ids = await _setup(ana)
    _, _, ids_b = await _setup(ana, "otro.ejemplo.com")
    r = await ana.post(f"/api/graphs/{gid}/schedules", json=schedule_body(ref, ids_b))
    assert (r.status_code, r.json()["detail"]) == (422, "entity_not_found")
    s = await mk_sched(ana, gid, ref, ids)
    r = await ana.patch(f"/api/schedules/{s['id']}", json={"entity_ids": ids_b})
    assert r.status_code == 422 and (await sched_row(s["id"])).input_entity_ids == [
        uuid.UUID(i) for i in ids
    ]


async def test_revocar_la_escritura_detiene_y_avisa_una_sola_vez(
    watch: Watch, make_user: MakeClient, admin: Client
) -> None:
    ana, luis = await make_user("ana"), await make_user("luis")
    ref, gid, ids = await _setup(ana)
    await add_member(admin, gid, "luis", "editor")
    s = await mk_sched(luis, gid, ref, ids)
    await add_member(admin, gid, "luis", "viewer")
    clock = Clock(datetime.fromisoformat(s["next_run_at"]))
    ctx = ctx_for(watch, clock)
    for _ in range(3):
        await cycle(ctx)
        clock.advance(hours=1)
    row = await sched_row(s["id"])
    assert (row.enabled, row.stopped_reason, row.next_run_at) == (False, "access_lost", None)
    assert await runs_of(s["id"]) == []
    stops = [n for n in await notices(luis) if n["kind"] == "schedule_stopped"]
    assert len(stops) == 1 and stops[0]["payload"]["reason"] == "access_lost"
    assert not [
        n for n in await notices(ana) if n["kind"] == "schedule_stopped"
    ]  # no al dueño del caso
    r = await luis.patch(f"/api/schedules/{s['id']}", json={"enabled": True})
    assert r.status_code == 403


async def test_usuario_desactivado_detiene_sus_programaciones(
    watch: Watch, make_user: MakeClient, admin: Client
) -> None:
    luis = await make_user("luis")
    ref, gid, ids = await _setup(luis)
    s = await mk_sched(luis, gid, ref, ids)
    uid = next(u["id"] for u in (await admin.get("/api/users")).json() if u["username"] == "luis")
    assert (await admin.patch(f"/api/users/{uid}", json={"disabled": True})).status_code == 200
    ctx = ctx_for(watch, Clock(datetime.fromisoformat(s["next_run_at"])))
    await cycle(ctx)
    row = await sched_row(s["id"])
    assert await runs_of(s["id"]) == [] and not row.enabled and row.stopped_reason == "access_lost"


@pytest.mark.xfail(
    strict=True,
    reason="HALLAZGO: borrar la machine hace desaparecer sus programaciones sin aviso; F5.md §5 "
    "define stopped_reason `machine_missing` (enabled false, con aviso) y nada lo dispara",
)
async def test_machine_borrada_detiene_y_avisa(watch: Watch, make_user: MakeClient) -> None:
    ana = await make_user("ana")
    ref, gid, ids = await _setup(ana)
    s = await mk_sched(ana, gid, ref, ids)
    clock = Clock(datetime.fromisoformat(s["next_run_at"]))
    assert (await ana.delete(f"/api/machines/{ref}")).status_code in (200, 204)
    await cycle(ctx_for(watch, clock))
    assert await runs_of(s["id"]) == []
    row = await sched_row(s["id"])
    assert not row.enabled and row.stopped_reason == "machine_missing"
    stops = [n for n in await notices(ana) if n["kind"] == "schedule_stopped"]
    assert len(stops) == 1


async def test_transform_apagado_detiene_y_avisa_una_vez(
    watch: Watch, make_user: MakeClient, admin: Client
) -> None:
    ana = await make_user("ana")
    ref, gid, ids = await _setup(ana)
    s = await mk_sched(ana, gid, ref, ids)
    clock = Clock(datetime.fromisoformat(s["next_run_at"]))
    r = await admin.put("/api/admin/transforms/watch.x.list", json={"enabled": False})
    assert r.status_code == 200, r.text
    ctx = ctx_for(watch, clock)
    for _ in range(3):
        await cycle(ctx)
        clock.advance(hours=1)
    row = await sched_row(s["id"])
    assert await runs_of(s["id"]) == []
    assert not row.enabled and row.stopped_reason == "machine_unavailable"
    assert len([n for n in await notices(ana) if n["kind"] == "schedule_stopped"]) == 1


async def test_campos_inyectados_no_se_aceptan(watch: Watch, make_user: MakeClient) -> None:
    ana = await make_user("ana")
    ref = await create_machine(ana, PERSONAL_MACHINE)
    _, gid = await new_graph(ana)
    res = await post_ok(ana, gid, 0, add("ejemplo.com"))
    ids = [f["id"] for f in res["results"][0]["effects"] if f["kind"] == "id_map"]
    past = "2020-01-01T00:00:00Z"
    inj: dict[str, Any] = {"next_run_at": past, "confirmed": True, "created_by": str(uuid.uuid4()),
                           "stopped_reason": "x", "last_run_id": str(uuid.uuid4()),
                           "retry_until": past, "graph_id": str(uuid.uuid4()), "id": str(uuid.uuid4())}  # fmt: skip
    r = await ana.post(f"/api/graphs/{gid}/schedules", json=schedule_body(ref, ids, **inj))
    # `confirmed: true` inyectado no sustituye a `confirm`: sigue pidiendo confirmación
    assert r.status_code in (422, 428), r.text
    r = await ana.post(
        f"/api/graphs/{gid}/schedules", json=schedule_body(ref, ids, confirm=True, **inj)
    )
    if r.status_code == 201:
        s = r.json()
        assert s["graph_id"] == gid and s["id"] != inj["id"] and s["next_run_at"] != past
        assert s["created_by"]["username"] == "ana" and s["last_run_id"] is None
        r = await ana.patch(
            f"/api/schedules/{s['id']}", json={"next_run_at": past, "graph_id": str(uuid.uuid4())}
        )
        assert r.status_code in (200, 422)
        assert (await ana.get(f"/api/schedules/{s['id']}")).json()["graph_id"] == gid
        assert (await sched_row(s["id"])).next_run_at is None or (
            await sched_row(s["id"])
        ).next_run_at.year > 2020  # type: ignore[union-attr]
    else:
        assert r.status_code == 422


async def test_ids_de_programacion_malformados(make_user: MakeClient) -> None:
    ana = await make_user("ana")
    for sid in ("no-es-uuid", str(uuid.uuid4()), "0" * 60, "%00", "1 OR 1=1"):
        for call in (ana.get(f"/api/schedules/{sid}"), ana.patch(f"/api/schedules/{sid}", json={}),
                     ana.delete(f"/api/schedules/{sid}")):  # fmt: skip
            assert (await call).status_code in (404, 422), sid
    for gid in ("no-es-uuid", str(uuid.uuid4())):
        assert (await ana.get(f"/api/graphs/{gid}/schedules")).status_code in (404, 422)


# ---------- webhooks adjuntos ----------


async def test_adjuntar_borrado_inexistente_o_desactivado(
    watch: Watch, make_user: MakeClient, admin: Client
) -> None:
    ana = await make_user("ana")
    ref, gid, ids = await _setup(ana)
    async with Receiver() as rx:
        dead = await mk_hook(admin, rx.url, "muerto")
        await admin.delete(f"/api/admin/webhooks/{dead['id']}")
        off = await mk_hook(admin, rx.url, "apagado")
        await admin.patch(f"/api/admin/webhooks/{off['id']}", json={"enabled": False})
        for wid in (dead["id"], str(uuid.uuid4()), "no-es-uuid"):
            r = await ana.post(
                f"/api/graphs/{gid}/schedules", json=schedule_body(ref, ids, webhook_id=wid)
            )
            assert r.status_code == 422, wid
        s = await mk_sched(ana, gid, ref, ids)
        for wid in (dead["id"], str(uuid.uuid4())):
            r = await ana.patch(f"/api/schedules/{s['id']}", json={"webhook_id": wid})
            assert r.status_code == 422 and r.json()["detail"] == "webhook_not_found"
        # con uno desactivado: o se rechaza o no se entrega nada
        r = await ana.patch(f"/api/schedules/{s['id']}", json={"webhook_id": off["id"]})
        assert r.status_code in (200, 422)
        if r.status_code == 200:
            clock = Clock(datetime.fromisoformat(s["next_run_at"]))
            watch.set("192.0.2.1")
            ctx = ctx_for(watch, clock)
            await cycle(ctx)
            watch.set("192.0.2.2")
            clock.advance(hours=1)
            await cycle(ctx)
        assert rx.requests == []
    # y quitarlo con null
    r = await ana.patch(f"/api/schedules/{s['id']}", json={"webhook_id": None})
    assert r.status_code == 200 and r.json()["webhook_id"] is None


async def test_el_webhook_de_otro_no_da_acceso_a_su_url(
    watch: Watch, make_user: MakeClient, admin: Client
) -> None:
    ana = await make_user("ana")
    ref, gid, ids = await _setup(ana)
    hook = await mk_hook(admin, "https://hooks.example/p?token=ABC", "soc")
    s = await mk_sched(ana, gid, ref, ids, webhook_id=hook["id"])
    text = str(s) + (await ana.get(f"/api/schedules/{s['id']}")).text
    text += (await ana.get(f"/api/graphs/{gid}/schedules")).text
    assert "hooks.example" not in text and "ABC" not in text and hook["secret"] not in text
    assert s["webhook_id"] == hook["id"]


async def test_un_webhook_caido_no_frena_el_barrido_ni_el_aviso(
    watch: Watch, make_user: MakeClient, admin: Client
) -> None:
    ana = await make_user("ana")
    ref, gid, ids = await _setup(ana)
    from tests.f5adv_sched_support import closed_port_url

    hook = await mk_hook(admin, closed_port_url())
    s = await mk_sched(ana, gid, ref, ids, webhook_id=hook["id"])
    clock = Clock(datetime.fromisoformat(s["next_run_at"]))
    ctx = ctx_for(watch, clock)
    watch.set("192.0.2.1")
    await cycle(ctx)
    watch.set("192.0.2.2")
    clock.advance(hours=1)
    await cycle(ctx)
    assert len(await runs_of(s["id"])) == 2
    assert [n["kind"] for n in await notices(ana)] == ["schedule_diff"]
    assert (await sched_row(s["id"])).enabled
