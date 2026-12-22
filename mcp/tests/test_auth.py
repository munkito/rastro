"""Frontera de autenticación de `/mcp` (F7 · E4; docs/api/F7-mcp.md §1; F7-PLAN §1.1 y §5.1)."""

from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from mcp_support import (
    BASE,
    MakeUser,
    audit_rows,
    http,
    mcp_http,
    new_token,
)
from sqlalchemy import text

from rastro_api.core.agents import tokens
from rastro_api.db.base import get_engine

RPC = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
ACCEPT = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


async def _post(app: FastAPI, headers: dict[str, str] | None = None, **kw: Any) -> httpx.Response:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE) as c:
        return await c.post("/mcp", json=RPC, headers={**ACCEPT, **(headers or {})}, **kw)


def _is_invalid_token(r: httpx.Response) -> None:
    assert r.status_code == 401, r.text
    assert r.json() == {"error": "invalid_token"}
    assert r.headers["www-authenticate"] == "Bearer"


async def test_valid_token_lists_the_read_tools(mcp_app: FastAPI) -> None:
    raw = await new_token("root", "read")
    async with mcp_http(mcp_app, raw) as client:
        names = {t.name for t in (await client.list_tools()).tools}
    assert {
        "list_cases",
        "get_graph_summary",
        "search_entities",
        "get_entity",
        "list_transforms",
    } <= names


async def test_every_auth_failure_is_the_same_401(mcp_app: FastAPI) -> None:
    revoked = await new_token("root")
    expired = await new_token("root")
    async with get_engine().begin() as conn:
        await conn.execute(
            text("UPDATE agent_tokens SET revoked_at = now() WHERE token_sha256 = :h"),
            {"h": tokens.hash_token(revoked)},
        )
        await conn.execute(
            text(
                "UPDATE agent_tokens SET expires_at = now() - interval '1 day'"
                " WHERE token_sha256 = :h"
            ),
            {"h": tokens.hash_token(expired)},
        )
    cases = [
        {},
        {"Authorization": "Basic cm9vdDpyb290"},
        {"Authorization": "Bearer"},
        {"Authorization": "Bearer "},  # vacío: por la red h11 ni lo deja salir (adversarial)
        {"Authorization": "Bearer rst_pat_corto"},
        {"Authorization": "Bearer " + tokens.generate()},  # bien formado, no existe
        {"Authorization": f"Bearer {revoked}"},
        {"Authorization": f"Bearer {expired}"},
    ]
    bodies = set()
    for headers in cases:
        r = await _post(mcp_app, headers)
        _is_invalid_token(r)
        bodies.add(r.content)
    assert len(bodies) == 1


async def test_web_session_cookie_without_token_is_401(
    mcp_app: FastAPI, make_user: MakeUser
) -> None:
    web = await make_user("ana")
    r = await web.post("/mcp", json=RPC, headers=ACCEPT)
    _is_invalid_token(r)
    await web.aclose()


async def test_token_is_not_accepted_on_the_rest_api(mcp_app: FastAPI) -> None:
    raw = await new_token("root")
    async with http(mcp_app, Authorization=f"Bearer {raw}") as c:
        r = await c.get("/api/cases")
    assert r.status_code == 401
    assert r.json()["detail"] == "not_authenticated"


async def test_foreign_origin_is_403_even_with_a_valid_token(mcp_app: FastAPI) -> None:
    raw = await new_token("root")
    r = await _post(mcp_app, {"Authorization": f"Bearer {raw}", "Origin": "https://evil.example"})
    assert r.status_code == 403


async def test_foreign_host_is_rejected(mcp_app: FastAPI) -> None:
    raw = await new_token("root")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=mcp_app), base_url="https://evil.example"
    ) as c:
        r = await c.post("/mcp", json=RPC, headers={**ACCEPT, "Authorization": f"Bearer {raw}"})
    assert r.status_code in (403, 421)


async def test_mcp_path_is_exact_without_redirect(mcp_app: FastAPI) -> None:
    raw = await new_token("root")
    r = await _post(mcp_app, {"Authorization": f"Bearer {raw}"})
    assert r.status_code == 200, r.text
    assert "mcp-session-id" not in r.headers  # sin estado


async def test_ip_blocked_after_ten_failures_and_audited_once(mcp_app: FastAPI) -> None:
    for _ in range(10):
        _is_invalid_token(await _post(mcp_app, {"Authorization": "Bearer rst_pat_x"}))
    raw = await new_token("root")
    r = await _post(mcp_app, {"Authorization": f"Bearer {raw}"})  # ni un token bueno pasa
    assert r.status_code == 429
    assert r.json() == {"error": "rate_limited"}
    assert int(r.headers["retry-after"]) > 0
    rows = await audit_rows("agent.auth_failed")
    assert len(rows) == 1
    assert rows[0]["details"]["reason"] == "malformed"
    assert "rst_pat" not in str(rows[0]["details"])


@pytest.mark.parametrize(
    ("headers", "reason"),
    [({}, "missing"), ({"Authorization": "Bearer rst_pat_x"}, "malformed")],
)
async def test_auth_failure_reason(mcp_app: FastAPI, headers: dict[str, str], reason: str) -> None:
    await _post(mcp_app, headers)
    rows = await audit_rows("agent.auth_failed")
    assert [r["details"]["reason"] for r in rows] == [reason]
    assert rows[0]["details"]["ip"]


async def test_last_used_is_recorded(mcp_app: FastAPI) -> None:
    raw = await new_token("root")
    r = await _post(mcp_app, {"Authorization": f"Bearer {raw}"})
    assert r.status_code == 200
    async with get_engine().connect() as conn:
        row = (
            await conn.execute(
                text("SELECT last_used_at, last_used_ip FROM agent_tokens WHERE token_sha256 = :h"),
                {"h": tokens.hash_token(raw)},
            )
        ).one()
    assert row.last_used_at is not None and row.last_used_ip
