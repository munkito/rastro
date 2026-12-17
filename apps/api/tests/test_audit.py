"""Auditoría append-only (F0-10) y observabilidad (F0-12)."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from rastro_api.db.base import get_engine
from tests.conftest import ADMIN, Client, MakeClient, case_body


async def test_actions_are_audited_without_secrets(admin: Client, make_user: MakeClient) -> None:
    c = await make_user("ana")
    cid = (await c.post("/api/cases", json=case_body())).json()["id"]
    await c.delete(f"/api/cases/{cid}", params={"confirm": "Caso de prueba"})
    await c.post("/api/auth/login", json={"username": "ana", "password": "secreto-incorrecto"})
    entries = (await admin.get("/api/audit", params={"limit": 500})).json()
    actions = {(e["actor"], e["action"]) for e in entries}
    for expected in [
        (ADMIN[0], "auth.login"),
        (ADMIN[0], "user.created"),
        ("ana", "case.created"),
        ("ana", "case.deleted"),
        ("ana", "auth.login_failed"),
    ]:
        assert expected in actions
    dump = str(entries)
    assert "secreto-incorrecto" not in dump and "una-clave-larga" not in dump


async def test_audit_filters_and_paging(admin: Client) -> None:
    page = (await admin.get("/api/audit", params={"limit": 1})).json()
    assert len(page) == 1
    older = (await admin.get("/api/audit", params={"before_id": page[0]["id"]})).json()
    assert all(e["id"] < page[0]["id"] for e in older)
    only = (await admin.get("/api/audit", params={"action": "auth.login"})).json()
    assert only and all(e["action"] == "auth.login" for e in only)
    assert (await admin.get("/api/audit", params={"limit": 501})).status_code == 422


@pytest.mark.parametrize("method", ["put", "patch", "delete", "post"])
async def test_no_write_routes(admin: Client, method: str) -> None:
    r = await admin.request(method.upper(), "/api/audit")
    assert r.status_code == 405


@pytest.mark.parametrize(
    "sql", ["UPDATE audit_log SET actor = 'x'", "DELETE FROM audit_log", "TRUNCATE audit_log"]
)
async def test_db_rejects_changes(admin: Client, sql: str) -> None:
    with pytest.raises(DBAPIError, match="append-only"):
        async with get_engine().begin() as conn:
            await conn.execute(text(sql))


async def test_health_and_metrics(anon: Client) -> None:
    assert (await anon.get("/api/health")).json() == {"status": "ok", "db": "ok", "redis": "ok"}
    m = await anon.get("/metrics")
    assert m.status_code == 200 and "rastro_http_requests_total" in m.text


async def test_security_headers(anon: Client) -> None:
    r = await anon.get("/api/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"


async def test_body_too_large(anon: Client) -> None:
    r = await anon.post(
        "/api/auth/login", content=b"x" * 2_000_000, headers={"content-type": "application/json"}
    )
    assert r.status_code == 413


async def test_huge_before_id_is_422_not_500(admin: Client) -> None:
    """Hallazgo adversarial: un entero mayor que bigint daba 500."""
    r = await admin.get("/api/audit", params={"before_id": 10**30})
    assert r.status_code == 422
