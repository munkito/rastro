"""Purga por retención (F8-03): a los 7 días de vencido sin prórroga, el barrido diario del worker
borra las entidades de categoría `personal` (y sus enlaces), las evidencias, las respuestas en bruto
y la caché del caso; lo archiva y lo marca; `case.retention_purged` lleva recuentos sin valores. No
toca casos sin vencer, prorrogados, ya purgados ni de otros."""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.cases.purge import PurgeRefused, purge_case
from rastro_api.db.base import get_engine
from rastro_api.db.graph_models import GraphOp
from rastro_api.main import app
from rastro_worker import retention_tick
from tests.conftest import AuditReader, MakeClient
from tests.retention_support import (
    TODAY,
    add_raw,
    counts,
    days,
    make_case,
    mark_purged,
    populate,
    set_retention,
)

KEPT = ["rastro.Domain", "rastro.Domain"]
FULL = sorted(["rastro.Person", "rastro.EmailAddress", *KEPT])


def _ctx() -> dict[str, Any]:
    return {"catalog": app.state.catalog}


async def _setup(client: Any, name: str, until_offset: int) -> tuple[str, str, dict[str, str]]:
    case_id, gid = await make_case(client, name)
    ids = await populate(client, gid)
    await add_raw(case_id, gid, ids)
    await set_retention(case_id, TODAY + days(until_offset))
    return case_id, gid, ids


async def test_purge_after_grace(make_user: MakeClient, audit_log: AuditReader) -> None:
    ana = await make_user("ana")
    case_id, gid, _ = await _setup(ana, "vencido", -7)

    out = await retention_tick.run(_ctx(), today=TODAY)
    assert out["purged"] == 1

    after = await counts(case_id, gid)
    assert after["types"] == KEPT
    assert after["links"] == 1  # solo dominio-dominio
    assert after["evidence"] == 0
    assert after["cache"] == 0
    assert after["provenance"] == 1  # la del dominio sigue
    assert after["history"] == 0
    assert after["status"] == "archived"
    assert after["purged_at"] is not None

    rows = await audit_log(action="case.retention_purged")
    assert len(rows) == 1
    assert rows[0]["actor_kind"] == "system"
    assert rows[0]["details"] == {
        "trigger": "auto", "graphs": 1, "entities": 2, "links": 2, "evidence": 1,
        "cache": 1, "provenance": 1, "history": 1, "ops_redacted": 4, "imports": 0,
        "reports": 0, "prefs": 0, "agent_requests": 0, "job_errors": 0,
    }  # fmt: skip
    text = str(rows[0])
    assert "Ana Prueba" not in text and "ana@ejemplo.com" not in text


async def test_purge_goes_through_the_op_log(make_user: MakeClient) -> None:
    """Los clientes conectados ven el borrado como una operación más, de autor sistema."""
    ana = await make_user("ana")
    _, gid, ids = await _setup(ana, "vencido", -10)
    await retention_tick.run(_ctx(), today=TODAY)
    async with AsyncSession(get_engine()) as db:
        last = await db.scalar(
            select(GraphOp)
            .where(GraphOp.graph_id == uuid.UUID(gid))
            .order_by(GraphOp.seq.desc())
            .limit(1)
        )
    assert last is not None
    assert (last.type, last.author, last.author_kind) == ("delete", "system:retention", "system")
    deleted = {f["id"] for f in last.effects if f["kind"] == "entity_delete"}
    assert deleted == {ids["person"], ids["email"]}
    st = (await ana.get(f"/api/graphs/{gid}/state")).json()
    assert st["version"] == last.seq


async def test_untouched_cases(make_user: MakeClient) -> None:
    ana = await make_user("ana")
    bea = await make_user("bea")
    grace, ggid, _ = await _setup(ana, "en gracia", -6)  # vencido hace 6 días: aún no
    future, fgid, _ = await _setup(ana, "sin vencer", 20)
    other, ogid, _ = await _setup(bea, "de otra", 30)
    purged, pgid, _ = await _setup(bea, "ya purgado", -40)
    await mark_purged(purged)
    due, dgid, _ = await _setup(bea, "toca", -8)

    out = await retention_tick.run(_ctx(), today=TODAY)
    assert out["purged"] == 1
    for cid, gid in ((grace, ggid), (future, fgid), (other, ogid), (purged, pgid)):
        c = await counts(cid, gid)
        assert c["types"] == FULL, cid
        assert (c["links"], c["evidence"], c["cache"]) == (3, 1, 1)
    assert (await counts(due, dgid))["types"] == KEPT


async def test_extended_case_is_not_purged(make_user: MakeClient) -> None:
    ana = await make_user("ana")
    case_id, gid, _ = await _setup(ana, "prorrogado", -3)
    r = await ana.patch(f"/api/cases/{case_id}", json={"retention_until": "2099-06-01"})
    assert r.status_code == 200, r.text
    out = await retention_tick.run(_ctx(), today=TODAY + days(30))
    assert out["purged"] == 0
    c = await counts(case_id, gid)
    assert c["types"] == FULL and c["purged_at"] is None


async def test_rerun_is_idempotent(make_user: MakeClient, audit_log: AuditReader) -> None:
    ana = await make_user("ana")
    case_id, gid, _ = await _setup(ana, "vencido", -9)
    assert (await retention_tick.run(_ctx(), today=TODAY))["purged"] == 1
    first = await counts(case_id, gid)
    assert (await retention_tick.run(_ctx(), today=TODAY))["purged"] == 0
    assert (await retention_tick.run(_ctx(), today=TODAY + days(1)))["purged"] == 0
    assert await counts(case_id, gid) == first
    assert len(await audit_log(action="case.retention_purged")) == 1


async def test_case_without_personal_data(make_user: MakeClient, audit_log: AuditReader) -> None:
    """Sin datos personales, el caso se archiva y se marca igual (recuentos a cero)."""
    ana = await make_user("ana")
    case_id, gid = await make_case(ana, "sin personas")
    await set_retention(case_id, TODAY - days(7))
    assert (await retention_tick.run(_ctx(), today=TODAY))["purged"] == 1
    c = await counts(case_id, gid)
    assert c["status"] == "archived" and c["purged_at"] is not None
    rows = await audit_log(action="case.retention_purged")
    assert rows[0]["details"]["entities"] == 0


async def test_tick_also_sends_warnings(make_user: MakeClient) -> None:
    ana = await make_user("ana")
    case_id, _ = await make_case(ana)
    await set_retention(case_id, TODAY + days(7))
    out = await retention_tick.run(_ctx(), today=TODAY)
    assert out == {"warned": 1, "purged": 0, "failed": 0}


async def test_lock_recheck_refuses_case_not_due(make_user: MakeClient) -> None:
    """La comprobación se repite bajo el bloqueo: si una prórroga llega entre la consulta del
    barrido y la purga, el caso no se toca."""
    ana = await make_user("ana")
    case_id, gid, _ = await _setup(ana, "en gracia", -3)
    for grace, code in ((7, "not_due"), (None, None)):
        async with AsyncSession(get_engine()) as db:
            try:
                await purge_case(
                    db, uuid.UUID(case_id), catalog=app.state.catalog, today=TODAY,
                    grace_days=grace,
                )  # fmt: skip
                await db.rollback()  # sin gracia (a mano) sí purga: se deshace
                assert code is None
            except PurgeRefused as exc:
                assert exc.code == code
    assert (await counts(case_id, gid))["types"] == FULL
