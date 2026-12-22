"""Ayudas de las pruebas del MCP: entorno, clientes HTTP y MCP, casos, entidades y tokens."""

import base64
import os
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

os.environ.setdefault(
    "DATABASE_URL",
    os.environ.get("TEST_DATABASE_URL", "postgresql+asyncpg://rastro:test@localhost:55432/rastro"),
)
os.environ.setdefault("REDIS_URL", os.environ.get("TEST_REDIS_URL", "redis://localhost:56379/1"))
os.environ.setdefault("RASTRO_MASTER_KEY", base64.b64encode(b"k" * 32).decode())
os.environ.setdefault("RASTRO_BOOTSTRAP_ADMIN_USER", "root")
os.environ.setdefault("RASTRO_BOOTSTRAP_ADMIN_PASSWORD", "root-password-123")

import httpx
import httpx2
from fastapi import FastAPI
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from mcp import Client
from rastro_api.core.agents import tokens
from rastro_api.db.base import get_engine
from rastro_api.db.models import User

ADMIN = ("root", "root-password-123")
PASSWORD = "una-clave-larga-1"
CSRF = {"X-Rastro-CSRF": "1"}
BASE = "https://localhost"  # el host de RASTRO_PUBLIC_URL por defecto
MCP_URL = f"{BASE}/mcp"

MakeUser = Callable[..., Awaitable[httpx.AsyncClient]]


def http(app: FastAPI, **headers: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=BASE, headers={**CSRF, **headers}
    )


async def login(app: FastAPI, username: str, password: str = PASSWORD) -> httpx.AsyncClient:
    c = http(app)
    r = await c.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return c


def case_body(**over: object) -> dict[str, object]:
    body: dict[str, object] = {
        "name": "Caso de prueba",
        "purpose": "Investigar la infraestructura de ejemplo.com",
        "legal_basis": "internal_security",
        "retention_until": "2099-01-01",
        # desactivado por defecto (Q2); los casos de las pruebas lo abren al agente al crearlos
        "agent_access": True,
    }
    body.update(over)
    return body


async def new_case(
    c: httpx.AsyncClient, name: str = "Caso de prueba", *, agent_access: bool = True
) -> tuple[str, str]:
    """Crea un caso y devuelve (case_id, id de su primer grafo)."""
    r = await c.post("/api/cases", json=case_body(name=name, agent_access=agent_access))
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    gid = (await c.get(f"/api/cases/{cid}/graphs")).json()[0]["id"]
    return cid, gid


async def add_entities(c: httpx.AsyncClient, gid: str, entities: list[dict[str, Any]]) -> list[str]:
    """Añade entidades (por la API de operaciones) y devuelve sus ids definitivos, en orden."""
    state = (await c.get(f"/api/graphs/{gid}/state")).json()
    ents = [{"tmp_id": f"t{i}", **e} for i, e in enumerate(entities)]
    ops: list[dict[str, Any]] = [
        {"op_id": str(uuid.uuid4()), "type": "add_entities", "payload": {"entities": ents}}
    ]
    r = await c.post(f"/api/graphs/{gid}/ops", json={"base_version": state["version"], "ops": ops})
    assert r.status_code == 200, r.text
    ids = {f["tmp_id"]: f["id"] for f in r.json()["results"][0]["effects"] if f["kind"] == "id_map"}
    return [ids[f"t{i}"] for i in range(len(entities))]


async def ops(c: httpx.AsyncClient, gid: str, *items: tuple[str, dict[str, Any]]) -> dict[str, Any]:
    state = (await c.get(f"/api/graphs/{gid}/state")).json()
    body = {
        "base_version": state["version"],
        "ops": [{"op_id": str(uuid.uuid4()), "type": t, "payload": p} for t, p in items],
    }
    r = await c.post(f"/api/graphs/{gid}/ops", json=body)
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


async def new_token(username: str = "root", scope: str = "read", days: int = 30) -> str:
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        user = await db.scalar(select(User).where(User.username == username))
        assert user is not None
        created = await tokens.create(db, user, name="pruebas", scope=scope, days=days)
        await db.commit()
        return created.raw


@asynccontextmanager
async def mcp_http(app: FastAPI, raw: str, **headers: str) -> AsyncIterator[Client]:
    """Cliente MCP real del SDK por HTTP (Streamable HTTP sobre la app ASGI)."""
    async with (
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app),
            headers={"Authorization": f"Bearer {raw}", **headers},
            timeout=30,
        ) as hc,
        Client(streamable_http_client(MCP_URL, http_client=hc)) as client,
    ):
        yield client


AUDIT_START = [0]  # la auditoría es append-only: cada prueba lee solo lo suyo


async def mark_audit_start() -> None:
    async with get_engine().connect() as conn:
        AUDIT_START[0] = int(await conn.scalar(text("SELECT coalesce(max(id), 0) FROM audit_log")))


async def audit_rows(action: str) -> list[dict[str, Any]]:
    async with get_engine().connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT actor, actor_kind, action, case_id, details FROM audit_log"
                " WHERE action = :a AND id > :start ORDER BY id"
            ),
            {"a": action, "start": AUDIT_START[0]},
        )
        return [dict(r._mapping) for r in rows]


async def user_id(username: str) -> str:
    async with AsyncSession(get_engine()) as db:
        uid = await db.scalar(select(User.id).where(User.username == username))
        assert uid is not None
        return str(uid)


@asynccontextmanager
async def mcp_local(app: FastAPI, raw: str) -> AsyncIterator[Client]:
    """Cliente MCP real del SDK en el mismo proceso (sin HTTP), con todas las herramientas."""
    from rastro_mcp.auth import AuthInfo, acting_as
    from rastro_mcp.server import build_server

    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        p = await tokens.authenticate(db, app.state.redis, raw)
        assert p is not None
        info = AuthInfo.of(p)
    with acting_as(info):
        async with Client(build_server(app.state)) as client:
            yield client


async def call(app: FastAPI, raw: str, tool: str, args: dict[str, Any]) -> Any:
    async with mcp_http(app, raw) as c:
        return await c.call_tool(tool, args)


async def count(sql: str, **params: Any) -> int:
    async with get_engine().connect() as conn:
        return int(await conn.scalar(text(sql), params) or 0)
