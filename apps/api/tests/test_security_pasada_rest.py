"""Pasada dirigida sobre las pistas que dejó el escaneo de F8 (24/12/2026): salud que no agota
el pool, caso purgado de solo lectura también en sus campos, caché caducada que se borra, huecos
de importación que se sueltan al arrancar el worker y límite por IP agrupado por /64."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import HTTPConnection

from rastro_api import health as health_mod
from rastro_api import ratelimit
from rastro_api.db.base import get_engine
from rastro_api.db.transform_models import TransformCache
from rastro_api.main import app
from rastro_api.settings import get_settings
from rastro_worker import imports as wi
from rastro_worker import retention_tick
from rastro_worker.main import release_import_slots
from tests.conftest import Client
from tests.retention_support import TODAY, make_case, mark_purged


async def test_health_flood_uses_at_most_one_db_connection(
    anon: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pista 5: `/api/health` no cuenta en el límite; un aluvión no debe tomar una conexión del
    pool por petición. Las comprobaciones se agrupan: una a la vez y una por segundo como mucho."""
    calls = 0
    real = health_mod.get_engine

    def spy() -> Any:
        nonlocal calls
        calls += 1
        return real()

    monkeypatch.setattr(health_mod, "get_engine", spy)
    await asyncio.sleep(health_mod.TTL_S)  # lo que dejara en caché otra prueba ya caducó
    rs = await asyncio.gather(*(anon.get("/api/health") for _ in range(30)))
    assert {r.status_code for r in rs} == {200}
    assert all(r.json() == {"status": "ok", "db": "ok", "redis": "ok"} for r in rs)
    assert calls == 1


async def test_patch_of_a_purged_case_is_rejected(admin: Client) -> None:
    """Pistas 19 y 29: un caso purgado es de solo lectura, también su descripción y su estado."""
    case_id, _ = await make_case(admin, "purgado")
    await mark_purged(case_id)
    for patch in ({"description": "datos nuevos"}, {"status": "open"}):
        r = await admin.patch(f"/api/cases/{case_id}", json=patch)
        assert (r.status_code, r.json()["detail"]) == (409, "case_purged"), r.text
    case = (await admin.get(f"/api/cases/{case_id}")).json()
    assert case["status"] == "archived" and case["description"] != "datos nuevos"


async def test_retention_sweep_deletes_expired_cache_rows(admin: Client) -> None:
    """Pista 23: la caché caducada (también la anterior a 0019, sin caso) no se servía, pero
    nadie la borraba: sus resultados se quedaban en la BD para siempre."""
    case_id, _ = await make_case(admin, "cache")
    past = datetime.now(UTC) - timedelta(days=3)
    future = datetime.now(UTC) + timedelta(hours=1)
    async with AsyncSession(get_engine()) as db:
        for key, cid, exp in (("a" * 64, None, past), ("b" * 64, uuid.UUID(case_id), past),
                              ("c" * 64, uuid.UUID(case_id), future)):  # fmt: skip
            db.add(TransformCache(key=key, transform_id="core.dns.a", case_id=cid,
                                  results={"results": [], "raws": []}, created_at=past,
                                  expires_at=exp))  # fmt: skip
        await db.commit()
    await retention_tick.run({"catalog": app.state.catalog}, today=TODAY)
    async with AsyncSession(get_engine()) as db:
        keys = (await db.scalars(select(TransformCache.key))).all()
    assert sorted(keys) == ["c" * 64]


async def test_worker_startup_releases_import_slots() -> None:
    """Pista 14: con un único worker, los huecos que quedan en Redis al arrancar son de un
    proceso muerto; sin soltarlos, bloqueaban todas las importaciones hasta 20 minutos."""
    r = app.state.redis
    a, b = str(uuid.uuid4()), str(uuid.uuid4())
    assert await wi._slot(r, a, "ana") and await wi._slot(r, b, "beto")
    assert not await wi._slot(r, str(uuid.uuid4()), "carla")
    await release_import_slots(r)
    assert await r.zcard(wi.SLOT_KEY) == 0
    assert await r.zcard(wi.USER_SLOT_KEY + "ana") == 0
    assert await wi._slot(r, str(uuid.uuid4()), "carla")
    await release_import_slots(r)
    wi._SLOT_USERS.clear()


def _conn(ip: str) -> HTTPConnection:
    scope = {"type": "http", "path": "/api/x", "headers": [], "client": (ip, 1234)}
    return HTTPConnection(scope)


def test_ip_limit_groups_ipv6_by_64(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pista 35: el límite general por IP agrupa IPv6 por /64, como el de inicio de sesión."""
    monkeypatch.setenv("RASTRO_API_RATE_PER_IP_MIN", "10")
    get_settings.cache_clear()
    try:
        k1 = ratelimit._keys(_conn("2001:db8:1:2::1"), 7)
        k2 = ratelimit._keys(_conn("2001:db8:1:2:ffff::9"), 7)
        k3 = ratelimit._keys(_conn("2001:db8:1:3::1"), 7)
        k4 = ratelimit._keys(_conn("192.0.2.7"), 7)
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
    assert k1 == k2 != k3
    assert k4 == [("rl:ip:192.0.2.7:7", 10)]
