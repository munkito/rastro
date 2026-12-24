"""Avisos de retención (F8-02): 30 y 7 días antes de `retention_until` y el día que vence, una
sola vez cada uno, al propietario del caso; prorrogar queda auditado."""

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.cases import retention
from rastro_api.db.base import get_engine
from tests.conftest import AuditReader, MakeClient
from tests.retention_support import (
    TODAY,
    days,
    make_case,
    mark_purged,
    notifications_of,
    set_retention,
    user_id,
)

WARN = (30, 7)


@pytest.mark.parametrize(
    ("left", "stage"),
    [(31, None), (30, 30), (8, 30), (7, 7), (1, 7), (0, 0), (-3, 0), (400, None)],
)
def test_stage(left: int, stage: int | None) -> None:
    assert retention.warn_stage(TODAY + days(left), TODAY, WARN) == stage


def test_stage_custom_days() -> None:
    assert retention.warn_stage(TODAY + days(14), TODAY, (60, 14, 3)) == 14
    assert retention.warn_stage(TODAY + days(2), TODAY, (60, 14, 3)) == 3
    assert retention.warn_stage(TODAY + days(61), TODAY, (60, 14, 3)) is None


async def _warn(today: date) -> int:
    async with AsyncSession(get_engine()) as db:
        n = await retention.send_warnings(db, today, warn_days=WARN)
        await db.commit()
    return n


async def test_warnings_30_7_0_each_once(make_user: MakeClient) -> None:
    ana = await make_user("ana")
    case_id, _ = await make_case(ana)
    await set_retention(case_id, TODAY + days(30))
    uid = await user_id(ana)

    assert await _warn(TODAY) == 1
    assert await _warn(TODAY) == 0  # el mismo día, otra vez: nada
    assert await _warn(TODAY + days(5)) == 0  # sigue en la etapa de 30
    assert await _warn(TODAY + days(23)) == 1  # quedan 7
    assert await _warn(TODAY + days(24)) == 0
    assert await _warn(TODAY + days(30)) == 1  # vence hoy
    assert await _warn(TODAY + days(31)) == 0

    notes = await notifications_of(uid)
    assert [n.kind for n in notes] == ["retention_warning"] * 3
    assert [n.payload["days_left"] for n in notes] == [30, 7, 0]
    p = notes[0].payload
    assert p["case_id"] == case_id
    assert p["retention_until"] == (TODAY + days(30)).isoformat()
    assert p["purge_on"] == (TODAY + days(37)).isoformat()
    assert "Caso de prueba" not in str(p)  # solo ids y fechas, nunca el nombre


async def test_only_owners_are_warned(make_user: MakeClient, admin: object) -> None:
    ana = await make_user("ana")
    bea = await make_user("bea")
    case_id, _ = await make_case(ana)
    bea_id = await user_id(bea)
    r = await ana.put(f"/api/cases/{case_id}/members/{bea_id}", json={"role": "editor"})
    assert r.status_code == 200, r.text
    await set_retention(case_id, TODAY + days(7))
    assert await _warn(TODAY) == 1
    assert await notifications_of(bea_id) == []
    assert len(await notifications_of(await user_id(ana))) == 1


async def test_late_start_sends_only_current_stage(make_user: MakeClient) -> None:
    """Un caso que entra a 5 días del vencimiento recibe el de 7, no también el de 30."""
    ana = await make_user("ana")
    case_id, _ = await make_case(ana)
    await set_retention(case_id, TODAY + days(5))
    assert await _warn(TODAY) == 1
    notes = await notifications_of(await user_id(ana))
    assert [n.payload["days_left"] for n in notes] == [5]
    assert notes[0].payload["stage"] == 7


async def test_far_and_purged_cases_not_warned(make_user: MakeClient) -> None:
    ana = await make_user("ana")
    far, _ = await make_case(ana, "lejos")
    await set_retention(far, TODAY + days(90))
    gone, _ = await make_case(ana, "purgado")
    await set_retention(gone, TODAY - days(1))
    await mark_purged(gone)
    assert await _warn(TODAY) == 0


async def test_extension_restarts_the_warnings(make_user: MakeClient) -> None:
    """Prorrogar cambia la fecha: los avisos de la fecha nueva se vuelven a enviar."""
    ana = await make_user("ana")
    case_id, _ = await make_case(ana)
    await set_retention(case_id, TODAY + days(7))
    assert await _warn(TODAY) == 1
    await set_retention(case_id, TODAY + days(30))
    assert await _warn(TODAY) == 1
    assert await _warn(TODAY) == 0


async def test_warnings_are_audited_without_values(
    make_user: MakeClient, audit_log: AuditReader
) -> None:
    ana = await make_user("ana")
    case_id, _ = await make_case(ana)
    await set_retention(case_id, TODAY)
    assert await _warn(TODAY) == 1
    rows = await audit_log(action="case.retention_warned")
    assert len(rows) == 1
    assert rows[0]["actor_kind"] == "system"
    assert rows[0]["details"] == {"stage": 0, "days_left": 0, "owners": 1}


async def test_extension_is_audited(make_user: MakeClient, audit_log: AuditReader) -> None:
    ana = await make_user("ana")
    case_id, _ = await make_case(ana)
    r = await ana.patch(f"/api/cases/{case_id}", json={"retention_until": "2099-06-01"})
    assert r.status_code == 200, r.text
    rows = await audit_log(action="case.retention_changed")
    assert len(rows) == 1
    assert rows[0]["details"] == {"from": "2099-01-01", "to": "2099-06-01"}
    upd = await audit_log(action="case.updated")
    assert upd[0]["details"]["fields"] == ["retention_until"]


async def test_extension_of_expired_case_is_allowed(make_user: MakeClient) -> None:
    """Un caso ya vencido se puede prorrogar (la validación pide solo una fecha futura)."""
    ana = await make_user("ana")
    case_id, _ = await make_case(ana)
    await set_retention(case_id, date(2020, 1, 1))
    r = await ana.patch(f"/api/cases/{case_id}", json={"retention_until": "2099-06-01"})
    assert r.status_code == 200, r.text
