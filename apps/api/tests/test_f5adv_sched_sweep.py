"""Adversariales F5 · E6: barrido, solapamientos, paradas, avisos y cuerpo de los webhooks sin datos
personales (F5-18, F5-21; F5.md §5 y §6). Caja negra: reloj inyectado y centinelas."""
# ruff: noqa: RUF059

import asyncio
import json
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.db.base import get_engine
from rastro_api.db.models import Case
from rastro_worker import schedule_tick
from tests.conftest import Client, MakeClient, case_body
from tests.f5adv_sched_support import (
    Raw,
    canonical,
    ctx_for,
    cycle,
    mk_hook,
    mk_sched,
    notices,
    runs_of,
    sched_row,
    set_sched,
    signature_ok,
)
from tests.graph_api_helpers import add, post_ok
from tests.machine_run_fixtures import case_of, create_machine, drain, launch
from tests.schedule_fixtures import WATCH_MACHINE, Clock, Watch, watch


def utc_today() -> date:
    """Fecha UTC, la misma que usa el servidor para la base jurídica."""
    return datetime.now(UTC).date()


__all__ = ["watch"]
CASE_S, GRAPH_S, USER_S = "CASO-CENTINELA-77", "GRAFO-CENTINELA-77", "usuario_centinela_77"
DNS_S, NAME_S = "entrada-centinela-77.ejemplo.com", "VIGILANCIA-CENTINELA-77"
BODY_KEYS = {"event", "schedule_id", "machine_run_id", "graph_id", "machine_ref", "counts",
             "links", "at", "reason"}  # fmt: skip
SENTINELS = (CASE_S, GRAPH_S, USER_S, DNS_S, NAME_S, "192.0.2", "Purpose", "Investigar")


async def _world(make_user: MakeClient, c_admin: Client, *, hook: str | None = None) -> Any:
    ana = await make_user(USER_S)
    ref = await create_machine(ana, WATCH_MACHINE.replace("Vigilancia", NAME_S))
    r = await ana.post("/api/cases", json=case_body(name=CASE_S))
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    gid = (await ana.get(f"/api/cases/{cid}/graphs")).json()[0]["id"]
    assert (await ana.patch(f"/api/graphs/{gid}", json={"name": GRAPH_S})).status_code == 200
    res = await post_ok(ana, gid, 0, add(DNS_S, type_id="rastro.DNSName"))
    ids = [f["id"] for f in res["results"][0]["effects"] if f["kind"] == "id_map"]
    s = await mk_sched(ana, gid, ref, ids, **({"webhook_id": hook} if hook else {}))
    return ana, ref, gid, ids, s


def _check_body(req: Any, secret: str, event: str) -> dict[str, Any]:
    assert signature_ok(secret, req) and canonical(req.body)
    assert req.head["x-rastro-event"] == event
    text = req.body.decode()
    for sentinel in (*SENTINELS, secret):
        assert sentinel not in text, sentinel
    body: dict[str, Any] = json.loads(text)
    assert body["event"] == event and set(body) <= BODY_KEYS, set(body) - BODY_KEYS
    assert datetime.fromisoformat(body["at"]).tzinfo is not None
    for url in (body.get("links") or {}).values():
        assert url.startswith("http") and "@" not in url.split("/")[2]
    return body


async def test_cuerpos_y_avisos_sin_datos_personales(
    watch: Watch, make_user: MakeClient, admin: Client
) -> None:
    async with Raw() as srv:
        hook = await mk_hook(admin, srv.url)
        ana, ref, gid, ids, s = await _world(make_user, admin, hook=hook["id"])
        clock = Clock(datetime.fromisoformat(s["next_run_at"]))
        ctx = ctx_for(watch, clock)
        watch.set("192.0.2.1")
        await cycle(ctx)
        watch.set("192.0.2.2")
        clock.advance(hours=1)
        await cycle(ctx)  # schedule.diff
        manual = await launch(ana, gid, ref, ids)  # queda activa y bloquea la siguiente
        assert manual.status_code == 202, manual.text
        clock.advance(hours=1)
        await schedule_tick.run(ctx)
        clock.advance(hours=1, minutes=1)
        await schedule_tick.run(ctx)  # schedule.skipped
        await drain(ctx)
        async with AsyncSession(get_engine()) as db:  # el caso vence: schedule.stopped
            await db.execute(update(Case).where(Case.id == uuid.UUID(await case_of(gid)))
                             .values(review_date=utc_today() - timedelta(days=2)))  # fmt: skip
            await db.commit()
        clock.advance(hours=2)
        await cycle(ctx)
        await drain(ctx)
    events = {r.head["x-rastro-event"]: r for r in srv.requests}
    assert set(events) == {"schedule.diff", "schedule.skipped", "schedule.stopped"}, list(events)
    bodies = {e: _check_body(r, hook["secret"], e) for e, r in events.items()}
    assert bodies["schedule.diff"]["counts"] == {"new": 1, "gone": 1, "produced": 1}
    assert bodies["schedule.skipped"]["reason"] == "run_active"
    assert bodies["schedule.stopped"]["reason"] == "legal_basis"
    assert "machine_run_id" not in bodies["schedule.skipped"]
    items = await notices(ana)
    assert {n["kind"] for n in items} == {"schedule_diff", "schedule_skipped", "schedule_stopped"}
    cid = await case_of(gid)
    for n in items:
        text = json.dumps(n)
        assert not any(x in text for x in SENTINELS), n
        assert n["payload"]["case_id"] == cid and n["payload"]["graph_id"] == gid
        assert set(n["payload"]) <= BODY_KEYS | {"case_id"}, set(n["payload"])


async def test_un_caso_vencido_no_se_reactiva_solo(
    watch: Watch, make_user: MakeClient, admin: Client
) -> None:
    ana, ref, gid, ids, s = await _world(make_user, admin)
    async with AsyncSession(get_engine()) as db:
        await db.execute(update(Case).where(Case.id == uuid.UUID(await case_of(gid)))
                         .values(review_date=utc_today() - timedelta(days=1)))  # fmt: skip
        await db.commit()
    clock = Clock(datetime.fromisoformat(s["next_run_at"]))
    ctx = ctx_for(watch, clock)
    await cycle(ctx)
    assert (await sched_row(s["id"])).stopped_reason == "legal_basis"
    async with AsyncSession(get_engine()) as db:
        await db.execute(update(Case).where(Case.id == uuid.UUID(await case_of(gid)))
                         .values(review_date=utc_today() + timedelta(days=30)))  # fmt: skip
        await db.commit()
    for _ in range(3):
        clock.advance(hours=1)
        await cycle(ctx)
    assert await runs_of(s["id"]) == [] and not (await sched_row(s["id"])).enabled
    r = await ana.patch(f"/api/schedules/{s['id']}", json={"enabled": True})
    assert r.status_code == 200 and r.json()["stopped_reason"] is None  # a mano sí
    assert len([n for n in await notices(ana) if n["kind"] == "schedule_stopped"]) == 1


async def _two(watch: Watch, make_user: MakeClient) -> tuple[Client, Any, Any]:
    ana = await make_user("ana")
    ref = await create_machine(ana, WATCH_MACHINE)
    out = []
    for dns in ("uno.ejemplo.com", "dos.ejemplo.com"):
        r = await ana.post("/api/cases", json=case_body())
        gid = (await ana.get(f"/api/cases/{r.json()['id']}/graphs")).json()[0]["id"]
        res = await post_ok(ana, gid, 0, add(dns, type_id="rastro.DNSName"))
        ids = [f["id"] for f in res["results"][0]["effects"] if f["kind"] == "id_map"]
        out.append((gid, ids, await mk_sched(ana, gid, ref, ids), ref))
    return ana, out[0], out[1]


async def test_un_reintento_no_bloquea_al_resto_del_barrido(
    watch: Watch, make_user: MakeClient
) -> None:
    ana, (g1, i1, s1, ref), (g2, _i2, s2, _) = await _two(watch, make_user)
    assert (await launch(ana, g1, ref, i1)).status_code == 202  # activa en el grafo 1
    due = max(datetime.fromisoformat(s1["next_run_at"]), datetime.fromisoformat(s2["next_run_at"]))
    ctx = ctx_for(watch, Clock(due))
    watch.set("192.0.2.1")
    await schedule_tick.run(ctx)
    assert await runs_of(s1["id"]) == []  # esperando
    assert len(await runs_of(s2["id"])) == 1  # esta sí, en el mismo barrido
    row = await sched_row(s1["id"])
    assert row.retry_until is not None and row.enabled


async def test_reintenta_y_lanza_cuando_la_manual_acaba(
    watch: Watch, make_user: MakeClient
) -> None:
    ana, (g1, i1, s1, ref), _ = await _two(watch, make_user)
    manual = await launch(ana, g1, ref, i1)
    due = datetime.fromisoformat(s1["next_run_at"])
    clock = Clock(due)
    ctx = ctx_for(watch, clock)
    await schedule_tick.run(ctx)
    assert await runs_of(s1["id"]) == []
    watch.set("192.0.2.1")
    await drain(ctx)  # la manual termina
    assert (await ana.get(f"/api/machine-runs/{manual.json()['id']}")).json()["status"] == "done"
    clock.advance(minutes=20)
    await cycle(ctx)
    assert len(await runs_of(s1["id"])) == 1
    assert (await sched_row(s1["id"])).retry_until is None


async def test_dos_barridos_a_la_vez_lanzan_una_sola_ejecucion(
    watch: Watch, make_user: MakeClient
) -> None:
    ana, (g1, _, s1, _), (g2, _, s2, _) = await _two(watch, make_user)
    clock = Clock(max(datetime.fromisoformat(s["next_run_at"]) for s in (s1, s2)))
    ctx = ctx_for(watch, clock)
    watch.set("192.0.2.1")
    await asyncio.gather(*[schedule_tick.run(ctx) for _ in range(5)])
    await schedule_tick.run(ctx)
    assert len(await runs_of(s1["id"])) == 1 and len(await runs_of(s2["id"])) == 1


async def test_las_ejecuciones_perdidas_se_juntan_en_una(
    watch: Watch, make_user: MakeClient
) -> None:
    ana, (_, _, s1, _), _ = await _two(watch, make_user)
    clock = Clock(datetime.fromisoformat(s1["next_run_at"]) + timedelta(hours=30))
    ctx = ctx_for(watch, clock)
    watch.set("192.0.2.1")
    for _ in range(3):
        await cycle(ctx)
    assert len(await runs_of(s1["id"])) == 1
    nxt = (await sched_row(s1["id"])).next_run_at
    assert nxt is not None and clock() < nxt <= clock() + timedelta(hours=1)


async def test_desactivada_no_dispara_y_al_activar_no_recupera(
    watch: Watch, make_user: MakeClient
) -> None:
    ana, (g1, _, s1, _), _ = await _two(watch, make_user)
    assert (
        await ana.patch(f"/api/schedules/{s1['id']}", json={"enabled": False})
    ).status_code == 200
    ctx = ctx_for(watch, Clock(datetime.fromisoformat(s1["next_run_at"]) + timedelta(days=2)))
    await cycle(ctx)
    assert await runs_of(s1["id"]) == []
    r = await ana.patch(f"/api/schedules/{s1['id']}", json={"enabled": True})
    assert r.status_code == 200
    assert datetime.fromisoformat(r.json()["next_run_at"]) > datetime.now(UTC)


async def test_filas_corruptas_no_paran_el_barrido(watch: Watch, make_user: MakeClient) -> None:
    ana, (_, _, s1, _), (_, _, s2, _) = await _two(watch, make_user)
    await set_sched(s1["id"], cron="esto no es un cron")
    third = await mk_sched(ana, (await ana.get(f"/api/schedules/{s2['id']}")).json()["graph_id"],
                           s2["machine_ref"], s2["entity_ids"], cron="5 * * * *")  # fmt: skip
    await set_sched(third["id"], tz="Marte/Olimpo")
    due = max(datetime.fromisoformat(x["next_run_at"]) for x in (s1, s2, third))
    ctx = ctx_for(watch, Clock(due + timedelta(hours=1)))
    watch.set("192.0.2.1")
    await cycle(ctx)  # no debe lanzar excepción
    assert len(await runs_of(s2["id"])) == 1
    bad = await sched_row(s1["id"])
    assert bad.stopped_reason == "cron_invalid" and not bad.enabled
    assert await runs_of(s1["id"]) == []
    assert len([n for n in await notices(ana) if n["kind"] == "schedule_stopped"]) >= 1


async def test_borrar_el_grafo_borra_las_programaciones_y_el_barrido_sigue(
    watch: Watch, make_user: MakeClient
) -> None:
    ana, (g1, _, s1, _), (_, _, s2, _) = await _two(watch, make_user)
    assert (await ana.delete(f"/api/graphs/{g1}")).status_code in (200, 204, 409)
    ctx = ctx_for(watch, Clock(datetime.fromisoformat(s1["next_run_at"]) + timedelta(hours=1)))
    watch.set("192.0.2.1")
    await cycle(ctx)
    assert len(await runs_of(s2["id"])) == 1
    if (await ana.get(f"/api/graphs/{g1}/schedules")).status_code == 404:
        assert (await ana.get(f"/api/schedules/{s1['id']}")).status_code == 404
