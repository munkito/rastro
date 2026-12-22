"""Rutas de los tokens personales (F7 · E3; docs/api/F7.md §1)."""

import asyncio
import uuid
from typing import Any

import pytest

from tests import agent_request_support
from tests.agent_request_support import graph_with, propose, row
from tests.conftest import ADMIN, PASSWORD, AuditReader, Client, MakeClient

reg = agent_request_support.reg  # fixture


def body(**over: Any) -> dict[str, Any]:
    return {"name": "Claude Code portátil", "scope": "read_write", "expires_in_days": 30,
            "current_password": PASSWORD} | over  # fmt: skip


async def test_create_list_and_revoke(make_user: MakeClient, audit_log: AuditReader) -> None:
    ana = await make_user("ana")
    r = await ana.post("/api/me/agent-tokens", json=body())
    assert r.status_code == 201, r.text
    assert r.headers["cache-control"] == "no-store"
    created = r.json()
    raw = created["token"]
    assert raw.startswith("rst_pat_") and created["prefix"] == raw[:12]
    assert created["status"] == "active" and created["scope"] == "read_write"
    page = (await ana.get("/api/me/agent-tokens")).json()
    assert page["mcp_enabled"] is False  # apagado por defecto (RASTRO_MCP_ENABLED)
    listed = page["items"]
    assert [t["id"] for t in listed] == [created["id"]]
    assert "token" not in listed[0] and raw not in str(listed)
    assert set(listed[0]) == {"id", "name", "prefix", "scope", "status", "expires_at",
                              "created_at", "last_used_at", "last_used_ip", "revoked_at",
                              "revoked_reason"}  # fmt: skip
    r = await ana.delete(f"/api/me/agent-tokens/{created['id']}")
    assert r.status_code == 204
    again = await ana.delete(f"/api/me/agent-tokens/{created['id']}")
    assert again.status_code == 204
    [tok] = (await ana.get("/api/me/agent-tokens")).json()["items"]
    assert (tok["status"], tok["revoked_reason"]) == ("revoked", "user")
    revoked = await audit_log(action="agent_token.revoked")
    assert len(revoked) == 1 and revoked[0]["details"]["reason"] == "user"


async def test_bad_password_is_403_and_counts(
    make_user: MakeClient, audit_log: AuditReader
) -> None:
    ana = await make_user("ana")
    r = await ana.post("/api/me/agent-tokens", json=body(current_password="mala-clave-123"))
    assert (r.status_code, r.json()["detail"]) == (403, "invalid_credentials")
    assert "mala-clave" not in r.text
    assert len(await audit_log(action="auth.reauth_failed")) == 1
    for _ in range(4):
        await ana.post("/api/me/agent-tokens", json=body(current_password="mala-clave-123"))
    r = await ana.post("/api/me/agent-tokens", json=body())
    assert r.status_code in (401, 429)  # la sesión que lo intenta se cerró, o ya está topada
    assert (await ana.get("/api/me/agent-tokens")).status_code == 401
    missing = body()
    del missing["current_password"]
    other = await make_user("bea")
    r = await other.post("/api/me/agent-tokens", json=missing)
    assert r.status_code == 422


async def test_concurrent_good_passwords_are_not_throttled(make_user: MakeClient) -> None:
    """Contraseñas correctas a la vez no son fallos: nunca 429 (adversarial F7-01)."""
    ana = await make_user("ana")
    codes = await asyncio.gather(*(ana.post("/api/me/agent-tokens", json=body(name=f"t{i}"))
                                   for i in range(12)))  # fmt: skip
    statuses = sorted(r.status_code for r in codes)
    assert statuses == [201] * 10 + [409] * 2, statuses


@pytest.mark.parametrize(
    ("over", "status", "code"),
    [
        ({"expires_in_days": 14}, 422, "invalid_expiry"),
        ({"name": ""}, 422, None),
        ({"name": "x" * 65}, 422, None),
        ({"name": "a\x07b"}, 422, "invalid_name"),
        ({"scope": "admin"}, 422, None),
    ],
)
async def test_validation(
    make_user: MakeClient, over: dict[str, Any], status: int, code: str | None
) -> None:
    ana = await make_user("ana")
    r = await ana.post("/api/me/agent-tokens", json=body(**over))
    assert r.status_code == status, r.text
    if code:
        assert r.json()["detail"] == code
    assert PASSWORD not in r.text


@pytest.mark.parametrize("role", ["viewer", "auditor"])
async def test_read_only_roles_only_get_read(make_user: MakeClient, role: str) -> None:
    c = await make_user("vera", role)
    r = await c.post("/api/me/agent-tokens", json=body())
    assert (r.status_code, r.json()["detail"]) == (422, "scope_not_allowed")
    assert (await c.post("/api/me/agent-tokens", json=body(scope="read"))).status_code == 201


async def test_cap_of_ten(make_user: MakeClient) -> None:
    ana = await make_user("ana")
    for _ in range(10):
        assert (await ana.post("/api/me/agent-tokens", json=body())).status_code == 201
    r = await ana.post("/api/me/agent-tokens", json=body())
    assert (r.status_code, r.json()["detail"]) == (409, "too_many_tokens")


async def test_cannot_revoke_someone_elses(make_user: MakeClient) -> None:
    ana, bea = await make_user("ana"), await make_user("bea")
    tid = (await ana.post("/api/me/agent-tokens", json=body())).json()["id"]
    assert (await bea.delete(f"/api/me/agent-tokens/{tid}")).status_code == 404
    assert (await bea.delete("/api/me/agent-tokens/nope")).status_code == 404
    assert (await ana.get("/api/me/agent-tokens")).json()["items"][0]["status"] == "active"


async def test_admin_routes(admin: Client, make_user: MakeClient, audit_log: AuditReader) -> None:
    ana = await make_user("ana")
    tid = (await ana.post("/api/me/agent-tokens", json=body())).json()["id"]
    assert (await ana.get("/api/admin/agent-tokens")).status_code == 403
    assert (await ana.delete(f"/api/admin/agent-tokens/{tid}")).status_code == 403
    listed = (await admin.get("/api/admin/agent-tokens")).json()
    assert [t["id"] for t in listed] == [tid] and listed[0]["user"]["username"] == "ana"
    uid = listed[0]["user"]["id"]
    assert len((await admin.get("/api/admin/agent-tokens", params={"user_id": uid})).json()) == 1
    other = str(uuid.uuid4())
    assert (await admin.get("/api/admin/agent-tokens", params={"user_id": other})).json() == []
    bad = await admin.get("/api/admin/agent-tokens", params={"status": "nope"})
    assert bad.status_code == 422
    assert (await admin.delete(f"/api/admin/agent-tokens/{tid}")).status_code == 204
    assert (await admin.delete(f"/api/admin/agent-tokens/{uuid.uuid4()}")).status_code == 404
    revoked = (await admin.get("/api/admin/agent-tokens", params={"status": "revoked"})).json()
    assert revoked[0]["revoked_reason"] == "admin"
    [entry] = await audit_log(action="agent_token.revoked")
    assert entry["details"]["reason"] == "admin" and entry["actor"] == ADMIN[0]


@pytest.mark.usefixtures("reg")
async def test_revoking_by_route_cancels_pending(admin: Client) -> None:
    raw = (await admin.post("/api/me/agent-tokens", json=body(current_password=ADMIN[1]))).json()
    _, gid, ids = await graph_with(admin, "rastro.Domain", "ejemplo.com")
    rid = (await propose(raw["token"], gid, "demo.x.personal", ids)).request.id
    assert (await admin.delete(f"/api/me/agent-tokens/{raw['id']}")).status_code == 204
    assert (await row(rid)).status == "cancelled"
