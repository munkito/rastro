"""Barrido de programaciones con un reloj simulado (F5 · E6; F5-PLAN §3 «Hecho cuando»): dos
ejecuciones, diff marcado, avisos por los dos canales, parada por base jurídica y solapamiento."""

import hashlib
import hmac
import json
import uuid
from datetime import datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.db.base import get_engine
from rastro_api.db.graph_models import Entity
from rastro_api.db.machine_models import MachineRun, MachineSchedule, MachineSettings
from rastro_api.db.models import Case
from rastro_api.main import app
from rastro_worker import schedule_tick
from rastro_worker.webhook_job import deliver_webhook
from tests.conftest import AuditReader, Client, MakeClient
from tests.graph_api_helpers import add, post_ok, state
from tests.machine_run_fixtures import JOBS, case_of, create_machine, drain, graph_dns, launch, wctx
from tests.schedule_fixtures import (
    WATCH_MACHINE,
    Clock,
    Receiver,
    Watch,
    schedule_body,
    watch,
)

__all__ = ["watch"]
DNS = "centinela.ejemplo.com"


@pytest.fixture(autouse=True)
def _deliver_job() -> None:
    JOBS["deliver_webhook"] = deliver_webhook


def ctx_for(w: Watch, clock: Clock) -> dict[str, Any]:
    return {**wctx(w.reg), "clock": clock, "allow": ("127.0.0.1/32",),
            "machines": app.state.machines}  # fmt: skip


async def _webhook(admin: Client, url: str) -> tuple[str, str]:
    r = await admin.post("/api/admin/webhooks", json={"name": "SOC", "url": url})
    assert r.status_code == 201, r.text
    return r.json()["id"], r.json()["secret"]


async def _schedule(client: Client, gid: str, ref: str, ids: list[str], **over: Any) -> Any:
    r = await client.post(f"/api/graphs/{gid}/schedules", json=schedule_body(ref, ids, **over))
    assert r.status_code == 201, r.text
    return r.json()


async def _entity(gid: str, value: str) -> Entity | None:
    async with AsyncSession(get_engine()) as db:
        found: Entity | None = await db.scalar(
            select(Entity).where(Entity.graph_id == uuid.UUID(gid), Entity.value == value)
        )
        return found


async def _sched(sid: str) -> MachineSchedule:
    async with AsyncSession(get_engine()) as db:
        s = await db.get(MachineSchedule, uuid.UUID(sid))
        assert s is not None
        return s


async def _runs(sid: str) -> list[MachineRun]:
    async with AsyncSession(get_engine()) as db:
        rows = await db.scalars(
            select(MachineRun)
            .where(MachineRun.schedule_id == uuid.UUID(sid))
            .order_by(MachineRun.created_at)
        )
        return list(rows.all())


async def test_dos_ejecuciones_diff_y_avisos(
    watch: Watch, make_user: MakeClient, admin: Client, audit_log: AuditReader,
    capfd: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    ana = await make_user("ana")
    ref = await create_machine(ana, WATCH_MACHINE)
    gid, ids = await graph_dns(ana, DNS)
    async with Receiver() as rx:
        wid, secret = await _webhook(admin, rx.url)
        s = await _schedule(ana, gid, ref, ids, webhook_id=wid)
        clock = Clock(datetime.fromisoformat(s["next_run_at"]))
        ctx = ctx_for(watch, clock)

        # 1.ª ejecución: la línea base, sin marcas ni avisos
        watch.set("192.0.2.1", "192.0.2.2", "192.0.2.3")
        await schedule_tick.run(ctx)
        await drain(ctx)
        await schedule_tick.run(ctx)
        await drain(ctx)
        [run1] = await _runs(s["id"])
        assert run1.status == "done" and run1.origin == "schedule"
        assert run1.diff is not None and run1.diff["baseline"] is True
        assert (run1.diff["new"], run1.diff["gone"], run1.diff["produced"]) == (0, 0, 3)
        e1 = await _entity(gid, "192.0.2.1")
        assert e1 is not None and "watch_status" not in e1.properties
        assert rx.requests == []
        # antes de la hora no se vuelve a lanzar
        clock.advance(minutes=30)
        await schedule_tick.run(ctx)
        assert len(await _runs(s["id"])) == 1

        # entre medias, alguien añade a mano la IP que saldrá: se fundirá con ella
        version = (await state(ana, gid))["version"]
        await post_ok(ana, gid, version, add("192.0.2.4", type_id="rastro.IPv4Address"))
        watch.set("192.0.2.2", "192.0.2.3", "192.0.2.4")
        clock.advance(minutes=30)
        await schedule_tick.run(ctx)
        await drain(ctx)
        await schedule_tick.run(ctx)
        await drain(ctx)

    run1b, run2 = await _runs(s["id"])
    assert run2.status == "done" and run2.cache_not_before == run1b.finished_at
    # la caché de 24 h de la 1.ª no vale para la 2.ª (F5-19): sin eso no vería ningún cambio
    detail = (await ana.get(f"/api/machine-runs/{run2.id}")).json()
    assert [st["cached"] for st in detail["steps"]] == [0]
    assert run2.diff is not None and run2.diff["baseline"] is False
    assert (run2.diff["new"], run2.diff["gone"], run2.diff["produced"]) == (1, 1, 3)
    gone, new, same = [await _entity(gid, f"192.0.2.{i}") for i in (1, 4, 2)]
    assert gone is not None and gone.properties["watch_status"] == "gone"  # no se borra
    assert new is not None and new.properties["watch_status"] == "new"
    assert new.properties["watch_seen_at"]
    assert same is not None and "watch_status" not in same.properties
    sched = await _sched(s["id"])
    assert sched.last_run_id == run2.id and sched.next_run_at is not None
    assert sched.next_run_at > clock()

    # aviso en la aplicación, solo para el autor
    body = (await ana.get("/api/notifications")).json()
    [n] = [i for i in body["items"] if i["kind"] == "schedule_diff"]
    assert n["payload"]["counts"] == {"new": 1, "gone": 1, "produced": 3}
    assert n["payload"]["machine_run_id"] == str(run2.id)
    assert "192.0.2" not in json.dumps(n) and DNS not in json.dumps(n)
    assert (await admin.get("/api/notifications")).json()["items"] == []

    # webhook firmado y sin datos personales
    [req] = rx.requests
    ts = req.head["x-rastro-timestamp"]
    mac = hmac.new(secret.encode(), f"{ts}.".encode() + req.body, hashlib.sha256).hexdigest()
    assert req.head["x-rastro-signature"] == f"sha256={mac}"
    assert req.head["x-rastro-event"] == "schedule.diff"
    payload = json.loads(req.body)
    assert payload["counts"] == {"new": 1, "gone": 1, "produced": 3}
    assert payload["machine_run_id"] == str(run2.id) and payload["links"]["run"]
    text = req.body.decode()
    for sentinel in ("192.0.2", DNS, "Caso de prueba", "Grafo 1", secret):
        assert sentinel not in text
    hook = (await admin.get("/api/admin/webhooks")).json()[0]
    assert hook["last_status"] == 200 and hook["last_error"] is None
    # el secreto no sale en auditoría ni en los registros
    assert secret not in json.dumps(await audit_log())
    assert secret not in "".join(capfd.readouterr())


async def _expire(gid: str, day: Any) -> None:
    async with AsyncSession(get_engine()) as db:
        await db.execute(
            update(Case).where(Case.id == uuid.UUID(await case_of(gid))).values(review_date=day)
        )
        await db.commit()


async def test_caso_vencido_detiene_y_avisa(
    watch: Watch, make_user: MakeClient, admin: Client, audit_log: AuditReader
) -> None:
    ana = await make_user("ana")
    ref = await create_machine(ana, WATCH_MACHINE)
    gid, ids = await graph_dns(ana, DNS)
    async with Receiver() as rx:
        wid, _ = await _webhook(admin, rx.url)
        s = await _schedule(ana, gid, ref, ids, webhook_id=wid)
        clock = Clock(datetime.fromisoformat(s["next_run_at"]) + timedelta(days=3))
        await _expire(gid, (clock() - timedelta(days=1)).date())
        ctx = ctx_for(watch, clock)
        await schedule_tick.run(ctx)
        await drain(ctx)
    assert await _runs(s["id"]) == []
    sched = await _sched(s["id"])
    assert (sched.enabled, sched.stopped_reason, sched.next_run_at) == (False, "legal_basis", None)
    [n] = (await ana.get("/api/notifications")).json()["items"]
    assert n["kind"] == "schedule_stopped" and n["payload"]["reason"] == "legal_basis"
    [entry] = await audit_log(action="schedule.stopped")
    assert entry["actor_kind"] == "machine" and entry["details"]["reason"] == "legal_basis"
    [req] = rx.requests
    assert req.head["x-rastro-event"] == "schedule.stopped"
    assert json.loads(req.body)["reason"] == "legal_basis"


async def test_solapamiento_con_una_manual_reintenta_y_salta(
    watch: Watch, make_user: MakeClient, audit_log: AuditReader
) -> None:
    ana = await make_user("ana")
    ref = await create_machine(ana, WATCH_MACHINE)
    gid, ids = await graph_dns(ana, DNS)
    s = await _schedule(ana, gid, ref, ids)
    manual = await launch(ana, gid, ref, ids)  # queda activa: nadie la avanza
    assert manual.status_code == 202, manual.text
    due = datetime.fromisoformat(s["next_run_at"])
    clock = Clock(due)
    ctx = ctx_for(watch, clock)
    await schedule_tick.run(ctx)
    sched = await _sched(s["id"])
    assert sched.retry_until == due + timedelta(hours=1) and sched.next_run_at == due
    clock.advance(minutes=59)
    await schedule_tick.run(ctx)
    assert (await _sched(s["id"])).next_run_at == due  # aún reintentando
    clock.advance(minutes=2)
    await schedule_tick.run(ctx)
    sched = await _sched(s["id"])
    assert sched.retry_until is None and sched.enabled and sched.next_run_at is not None
    assert sched.next_run_at > clock()
    assert await _runs(s["id"]) == []
    [n] = (await ana.get("/api/notifications")).json()["items"]
    assert n["kind"] == "schedule_skipped" and n["payload"]["reason"] == "run_active"
    assert len(await audit_log(action="schedule.skipped")) == 1


async def test_entrada_borrada_detiene(watch: Watch, make_user: MakeClient) -> None:
    ana = await make_user("ana")
    ref = await create_machine(ana, WATCH_MACHINE)
    gid, ids = await graph_dns(ana, DNS)
    s = await _schedule(ana, gid, ref, ids)
    await post_ok(ana, gid, 1, {"op_id": str(uuid.uuid4()), "type": "delete",
                               "payload": {"entity_ids": ids}})  # fmt: skip
    ctx = ctx_for(watch, Clock(datetime.fromisoformat(s["next_run_at"])))
    await schedule_tick.run(ctx)
    sched = await _sched(s["id"])
    assert (sched.enabled, sched.stopped_reason) == (False, "input_missing")


async def test_interruptor_apagado_no_dispara(watch: Watch, make_user: MakeClient) -> None:
    ana = await make_user("ana")
    ref = await create_machine(ana, WATCH_MACHINE)
    gid, ids = await graph_dns(ana, DNS)
    s = await _schedule(ana, gid, ref, ids)
    async with AsyncSession(get_engine()) as db:
        row = await db.get(MachineSettings, 1)
        before = None if row is None else row.schedules_enabled
        if row is None:
            db.add(MachineSettings(id=1, schedules_enabled=False))
        else:
            row.schedules_enabled = False
        await db.commit()
    try:
        ctx = ctx_for(watch, Clock(datetime.fromisoformat(s["next_run_at"])))
        await schedule_tick.run(ctx)
        assert await _runs(s["id"]) == []
        assert (await _sched(s["id"])).enabled
    finally:
        async with AsyncSession(get_engine()) as db:
            row = await db.get(MachineSettings, 1)
            assert row is not None
            if before is None:
                await db.delete(row)
            else:
                row.schedules_enabled = before
            await db.commit()


async def test_cambiar_las_entradas_vuelve_a_la_linea_base(
    watch: Watch, make_user: MakeClient
) -> None:
    ana = await make_user("ana")
    ref = await create_machine(ana, WATCH_MACHINE)
    gid, ids = await graph_dns(ana, DNS, "otro.ejemplo.com")
    s = await _schedule(ana, gid, ref, ids[:1])
    clock = Clock(datetime.fromisoformat(s["next_run_at"]))
    ctx = ctx_for(watch, clock)
    watch.set("192.0.2.1")
    for step in range(2):
        if step:
            r = await ana.patch(f"/api/schedules/{s['id']}", json={"entity_ids": ids[1:]})
            assert r.status_code == 200, r.text
            watch.set("192.0.2.7")
            clock.advance(hours=1)
        await schedule_tick.run(ctx)
        await drain(ctx)
        await schedule_tick.run(ctx)
    runs = await _runs(s["id"])
    assert [r.diff["baseline"] for r in runs if r.diff] == [True, True]
    gone = await _entity(gid, "192.0.2.1")
    assert gone is not None and "watch_status" not in gone.properties
