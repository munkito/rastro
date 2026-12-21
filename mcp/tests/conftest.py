"""Fixtures del MCP: una app de la API con `/mcp` montado, Postgres y Redis reales.

La app de `rastro_api.main` se crea al importarla con el MCP apagado (por defecto); aquí se crea
otra con `create_app()` y el interruptor encendido, para no depender del orden de las pruebas.
"""

from collections.abc import AsyncIterator

import httpx
import mcp_support  # noqa: F401  (entorno de pruebas antes de importar la API)
import pytest
from asgi_lifespan import LifespanManager
from fastapi import FastAPI
from mcp_support import ADMIN, PASSWORD, MakeUser, login, mark_audit_start
from sqlalchemy import text

from rastro_api.bootstrap import ensure_bootstrap_admin
from rastro_api.db.base import get_engine
from rastro_api.main import create_app
from rastro_api.settings import get_settings


@pytest.fixture(scope="session")
async def mcp_app() -> AsyncIterator[FastAPI]:
    settings = get_settings()
    before = settings.mcp_enabled
    settings.mcp_enabled = True
    try:
        app = create_app()
    finally:
        settings.mcp_enabled = before
    async with LifespanManager(app, startup_timeout=60):
        yield app


@pytest.fixture(autouse=True)
async def clean(mcp_app: FastAPI) -> AsyncIterator[None]:
    async with get_engine().begin() as conn:
        await conn.execute(text("SET LOCAL session_replication_role = replica"))
        await conn.execute(
            text(
                "TRUNCATE users, cases, case_members, graphs, packages, transform_settings,"
                " transform_cache, remote_servers CASCADE"
            )
        )
    await mcp_app.state.redis.flushdb()
    await ensure_bootstrap_admin()
    await mark_audit_start()
    yield


@pytest.fixture
async def admin(mcp_app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    c = await login(mcp_app, *ADMIN)
    yield c
    await c.aclose()


@pytest.fixture
def make_user(mcp_app: FastAPI, admin: httpx.AsyncClient) -> MakeUser:
    """Crea un usuario con el rol dado y devuelve un cliente con su sesión web."""

    async def factory(username: str, role: str = "analyst") -> httpx.AsyncClient:
        r = await admin.post(
            "/api/users", json={"username": username, "password": PASSWORD, "role": role}
        )
        assert r.status_code == 201, r.text
        return await login(mcp_app, username)

    return factory
