"""Administración de la retención (F8 · D1): ver los casos vencidos y purgar uno a mano, solo
`admin`, con confirmación por el nombre del caso, y auditado."""

import uuid

import httpx

from rastro_api.schemas import utc_today
from tests.conftest import AuditReader, MakeClient
from tests.retention_support import add_raw, counts, days, make_case, populate, set_retention

URL = "/api/admin/retention"


async def test_list_expired_cases(make_user: MakeClient, admin: httpx.AsyncClient) -> None:
    ana = await make_user("ana")
    today = utc_today()
    due, _ = await make_case(ana, "toca purgar")
    await set_retention(due, today - days(8))
    grace, _ = await make_case(ana, "en gracia")
    await set_retention(grace, today - days(2))
    await make_case(ana, "sin vencer")

    r = await admin.get(URL)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["grace_days"] == 7
    items = {i["case_id"]: i for i in body["items"]}
    assert set(items) == {due, grace}
    assert items[due]["due"] is True and items[grace]["due"] is False
    assert items[grace]["purge_on"] == (today - days(2) + days(7)).isoformat()
    assert items[due]["name"] == "toca purgar"
    assert [i["case_id"] for i in body["items"]] == [due, grace]  # el más antiguo primero


async def test_list_is_admin_only(make_user: MakeClient) -> None:
    for role in ("analyst", "viewer", "auditor"):
        c = await make_user(f"u{role}", role)
        assert (await c.get(URL)).status_code == 403


async def test_manual_purge(
    make_user: MakeClient, admin: httpx.AsyncClient, audit_log: AuditReader
) -> None:
    ana = await make_user("ana")
    case_id, gid = await make_case(ana, "vencido")
    ids = await populate(ana, gid)
    await add_raw(case_id, gid, ids)
    await set_retention(case_id, utc_today() - days(1))  # en gracia: a mano sí se puede

    r = await admin.post(f"{URL}/{case_id}/purge", params={"confirm": "vencido"})
    assert r.status_code == 200, r.text
    assert r.json()["entities"] == 2
    c = await counts(case_id, gid)
    assert c["types"] == ["rastro.Domain", "rastro.Domain"] and c["status"] == "archived"
    rows = await audit_log(action="case.retention_purged")
    assert len(rows) == 1
    assert rows[0]["actor"] == "root" and rows[0]["actor_kind"] == "user"
    assert rows[0]["details"]["trigger"] == "manual"
    assert (await admin.get(URL)).json()["items"] == []  # ya no está pendiente

    again = await admin.post(f"{URL}/{case_id}/purge", params={"confirm": "vencido"})
    assert again.status_code == 409 and again.json()["detail"] == "already_purged"


async def test_manual_purge_refusals(make_user: MakeClient, admin: httpx.AsyncClient) -> None:
    ana = await make_user("ana")
    case_id, gid = await make_case(ana, "vencido")
    await populate(ana, gid)
    await set_retention(case_id, utc_today() - days(10))
    path = f"{URL}/{case_id}/purge"

    assert (await ana.post(path, params={"confirm": "vencido"})).status_code == 403
    assert (await admin.post(path)).status_code == 422  # falta la confirmación
    wrong = await admin.post(path, params={"confirm": "otro"})
    assert wrong.status_code == 400 and wrong.json()["detail"] == "confirm_mismatch"
    missing = await admin.post(f"{URL}/{uuid.uuid4()}/purge", params={"confirm": "x"})
    assert missing.status_code == 404
    assert (await admin.post(f"{URL}/no-es-uuid/purge", params={"confirm": "x"})).status_code == 404
    assert (await counts(case_id, gid))["purged_at"] is None

    fresh, _ = await make_case(ana, "sin vencer")
    r = await admin.post(f"{URL}/{fresh}/purge", params={"confirm": "sin vencer"})
    assert r.status_code == 409 and r.json()["detail"] == "not_expired"


async def test_manual_purge_needs_csrf(make_user: MakeClient, admin: httpx.AsyncClient) -> None:
    ana = await make_user("ana")
    case_id, _ = await make_case(ana, "vencido")
    await set_retention(case_id, utc_today() - days(10))
    r = await admin.post(
        f"{URL}/{case_id}/purge", params={"confirm": "vencido"}, headers={"X-Rastro-CSRF": ""}
    )
    assert r.status_code == 403
