"""Fixtures: Postgres y Redis reales (TEST_DATABASE_URL, TEST_REDIS_URL)."""

import base64
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

os.environ.setdefault(
    "DATABASE_URL",
    os.environ.get("TEST_DATABASE_URL", "postgresql+asyncpg://rastro:test@localhost:55432/rastro"),
)
os.environ.setdefault("REDIS_URL", os.environ.get("TEST_REDIS_URL", "redis://localhost:56379/1"))
os.environ.setdefault("RASTRO_MASTER_KEY", base64.b64encode(b"k" * 32).decode())
os.environ.setdefault("RASTRO_BOOTSTRAP_ADMIN_USER", "root")
os.environ.setdefault("RASTRO_BOOTSTRAP_ADMIN_PASSWORD", "root-password-123")
# sin límite general de peticiones (F8-05): la suite hace miles desde la misma IP;
# lo prueba test_api_rate_limit
os.environ.setdefault("RASTRO_API_RATE_PER_MIN", "0")
os.environ.setdefault("RASTRO_API_RATE_PER_IP_MIN", "0")

import httpx
import pytest
from asgi_lifespan import LifespanManager
from sqlalchemy import text

from rastro_api.bootstrap import ensure_bootstrap_admin
from rastro_api.core.packages.runtime import refresh_state
from rastro_api.db.base import get_engine
from rastro_api.main import app

ADMIN = ("root", "root-password-123")
PASSWORD = "una-clave-larga-1"
CSRF = {"X-Rastro-CSRF": "1"}

Client = httpx.AsyncClient
MakeClient = Callable[..., Awaitable[httpx.AsyncClient]]


@pytest.fixture(scope="session")
async def started_app() -> AsyncIterator[None]:
    # con la máquina cargada, cargar plugins y transforms pasa de los 5 s por defecto
    async with LifespanManager(app, startup_timeout=60):
        yield


@pytest.fixture(autouse=True)
async def clean(started_app: None) -> AsyncIterator[None]:
    async with get_engine().begin() as conn:
        # paquetes instalados por la prueba anterior (F6 · E5): fuera, y el catálogo se recarga
        installed = await conn.scalar(text("SELECT count(*) FROM installed_packages"))
        if installed:
            await conn.execute(text("TRUNCATE installed_packages CASCADE"))
            await conn.execute(text("UPDATE catalog_state SET generation = generation + 1"))
        # graph_ops es append-only (también ante TRUNCATE): solo en las pruebas se desactivan
        # los triggers durante el vaciado (necesita superusuario, como el Postgres de pruebas).
        await conn.execute(text("SET LOCAL session_replication_role = replica"))
        await conn.execute(
            text(
                "TRUNCATE users, cases, case_members, graphs, packages, transform_settings,"
                " transform_cache, remote_servers CASCADE"
            )
        )
    await app.state.redis.flushdb()
    await ensure_bootstrap_admin()
    if installed:
        await refresh_state(app.state, force=True)
    yield


def new_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://test", headers=CSRF
    )


@pytest.fixture
async def anon() -> AsyncIterator[httpx.AsyncClient]:
    async with new_client() as c:
        yield c


async def login(username: str, password: str = PASSWORD, **extra: str) -> httpx.AsyncClient:
    c = new_client()
    r = await c.post("/api/auth/login", json={"username": username, "password": password, **extra})
    assert r.status_code == 200, r.text
    return c


@pytest.fixture
async def admin() -> AsyncIterator[httpx.AsyncClient]:
    c = await login(*ADMIN)
    yield c
    await c.aclose()


@pytest.fixture
def make_user(admin: httpx.AsyncClient) -> MakeClient:
    """Crea un usuario con el rol dado y devuelve un cliente con su sesión."""

    async def factory(username: str, role: str = "analyst") -> httpx.AsyncClient:
        r = await admin.post(
            "/api/users", json={"username": username, "password": PASSWORD, "role": role}
        )
        assert r.status_code == 201, r.text
        return await login(username)

    return factory


AuditReader = Callable[..., Awaitable[list[dict[str, Any]]]]


@pytest.fixture
async def audit_log(admin: httpx.AsyncClient) -> AuditReader:
    """Lee la auditoría escrita durante la prueba (es append-only: no se vacía entre pruebas)."""
    first = (await admin.get("/api/audit", params={"limit": 1})).json()
    start = int(first[0]["id"]) if first else 0

    async def read(**params: str) -> list[dict[str, Any]]:
        r = await admin.get("/api/audit", params={"limit": 500, **params})
        assert r.status_code == 200, r.text
        return [e for e in r.json() if int(e["id"]) > start]

    return read


def case_body(**over: object) -> dict[str, object]:
    body: dict[str, object] = {
        "name": "Caso de prueba",
        "purpose": "Investigar la infraestructura de ejemplo.com",
        "legal_basis": "internal_security",
        "retention_until": "2099-01-01",
    }
    body.update(over)
    return body
