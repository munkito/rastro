"""Límites de las ejecuciones y de su WebSocket (auditoría de seguridad, F7, F12 y F15).

- F7: cada usuario tiene un tope de jobs pendientes (en cola o en marcha): 429
  `too_many_pending_jobs`, sin gastar cuota.
- F12: tope de WebSocket de ejecuciones por usuario (en Redis, con caducidad) y por proceso.
- F15: el WebSocket vuelve a comprobar sesión, usuario y acceso al caso mientras está abierto.
"""

import asyncio
import json
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.auth import sessions
from rastro_api.core.transforms import runs as runs_mod
from rastro_api.core.transforms import socket_limits
from rastro_api.core.transforms.queue import channel
from rastro_api.db.base import get_engine
from rastro_api.db.transform_models import TransformJob
from rastro_api.main import app
from rastro_api.routers.ws import access_check, relay
from tests.conftest import Client, MakeClient
from tests.test_transforms_runs_api import graph_with, start
from tests.transform_fixtures import demo_registry


@pytest.fixture(autouse=True)
def demo(tmp_path: Path) -> Iterator[None]:
    old = app.state.transforms
    app.state.transforms = demo_registry(tmp_path)
    yield
    app.state.transforms = old


# --- F7: jobs pendientes por usuario ---------------------------------------------------------


async def test_pending_jobs_are_capped_per_user(
    admin: Client, make_user: MakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runs_mod, "MAX_PENDING_JOBS_PER_USER", 3)
    ana = await make_user("ana7")
    _, gid, ids = await graph_with(
        ana, *[("rastro.DNSName", f"w{i}.ejemplo.com") for i in range(4)]
    )
    first = await start(ana, gid, "demo.x.dns_to_ip", ids[:2])
    assert first.status_code == 202, first.text
    over = await start(ana, gid, "demo.x.dns_to_ip", ids[2:])  # 2 + 2 > 3
    assert over.status_code == 429, over.text
    assert over.json()["detail"] == "too_many_pending_jobs"
    assert over.json()["info"] == "2:3"
    assert (await start(ana, gid, "demo.x.dns_to_ip", ids[2:3])).status_code == 202  # 3 = 3
    # el tope es por usuario: otro sigue pudiendo
    _, gid2, ids2 = await graph_with(admin, ("rastro.DNSName", "otro.ejemplo.com"))
    assert (await start(admin, gid2, "demo.x.dns_to_ip", ids2)).status_code == 202
    # al terminar sus jobs, vuelve a tener sitio
    async with AsyncSession(get_engine()) as db:
        await db.execute(update(TransformJob).values(status="done"))
        await db.commit()
    assert (await start(ana, gid, "demo.x.dns_to_ip", ids[2:])).status_code == 202


async def test_pending_cap_does_not_consume_quota(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runs_mod, "MAX_PENDING_JOBS_PER_USER", 1)
    _, gid, ids = await graph_with(
        admin, ("rastro.DNSName", "a.ejemplo.com"), ("rastro.DNSName", "b.ejemplo.com")
    )
    assert (await start(admin, gid, "demo.x.dns_to_ip", ids)).status_code == 429
    listed = (await admin.get("/api/transforms")).json()
    used = next(t for t in listed if t["id"] == "demo.x.dns_to_ip")["quota"]["used"]
    assert used == {"day": 0, "month": 0}


# --- F12: WebSocket por usuario y por proceso ------------------------------------------------


async def test_socket_leases_per_user() -> None:
    redis = app.state.redis
    got = [await socket_limits.acquire(redis, "u1", f"c{i}", limit=3) for i in range(4)]
    assert got == [True, True, True, False]
    assert await socket_limits.acquire(redis, "u2", "x", limit=3)  # otro usuario, otra cuenta
    await socket_limits.release(redis, "u1", "c0")
    assert await socket_limits.acquire(redis, "u1", "c4", limit=3)


async def test_socket_leases_expire_if_not_renewed() -> None:
    """Un proceso que muere sin soltar sus conexiones no deja al usuario sin sitio."""
    redis = app.state.redis
    assert await socket_limits.acquire(redis, "u3", "a", limit=1, lease=0.2)
    assert not await socket_limits.acquire(redis, "u3", "b", limit=1, lease=0.2)
    await asyncio.sleep(0.3)
    assert await socket_limits.acquire(redis, "u3", "b", limit=1, lease=0.2)
    # renovar mantiene viva la conexión
    await asyncio.sleep(0.1)
    await socket_limits.renew(redis, "u3", "b", lease=0.5)
    await asyncio.sleep(0.15)
    assert not await socket_limits.acquire(redis, "u3", "c", limit=1, lease=0.2)


def test_process_wide_socket_slots(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(socket_limits, "MAX_RUN_SOCKETS_PER_PROCESS", 2)
    monkeypatch.setattr(socket_limits, "_active", 0)
    assert socket_limits.take_slot() and socket_limits.take_slot()
    assert not socket_limits.take_slot()
    socket_limits.free_slot()
    assert socket_limits.take_slot()


# --- F15: se vuelve a autorizar mientras el WebSocket está abierto ---------------------------


async def test_relay_stops_when_access_is_revoked() -> None:
    redis = app.state.redis
    sent: list[str] = []
    allowed = True

    async def send(text: str) -> None:
        sent.append(text)

    async def check() -> None:
        if not allowed:
            raise HTTPException(401, "not_authenticated")

    task = asyncio.create_task(
        relay(redis, "r15", send, already_final=False, check=check, check_every=0)
    )
    await asyncio.sleep(0.1)
    await redis.publish(channel("r15"), json.dumps({"type": "ops", "n": 1}))
    for _ in range(50):
        if sent:
            break
        await asyncio.sleep(0.02)
    allowed = False
    await redis.publish(channel("r15"), json.dumps({"type": "ops", "n": 2}))
    with pytest.raises(HTTPException) as exc:
        await asyncio.wait_for(task, 2)
    assert exc.value.status_code == 401
    assert [json.loads(s)["n"] for s in sent] == [1]


async def test_relay_checks_while_idle() -> None:
    redis = app.state.redis
    calls = 0

    async def send(text: str) -> None:
        raise AssertionError("no hay nada que enviar")

    async def check() -> None:
        nonlocal calls
        calls += 1
        if calls >= 2:
            raise HTTPException(404, "not_found")

    task = asyncio.create_task(
        relay(redis, "r15b", send, already_final=False, check=check, check_every=0.1)
    )
    with pytest.raises(HTTPException) as exc:
        await asyncio.wait_for(task, 2)
    assert exc.value.status_code == 404


async def test_access_check_follows_session_user_and_membership(
    admin: Client, make_user: MakeClient
) -> None:
    case_id, gid, _ = await graph_with(admin, ("rastro.Domain", "a.com"))
    redis = app.state.redis

    async def member(name: str) -> tuple[Client, str]:
        c = await make_user(name)
        uid = (await c.get("/api/auth/me")).json()["id"]
        r = await admin.put(f"/api/cases/{case_id}/members/{uid}", json={"role": "viewer"})
        assert r.status_code == 200, r.text
        return c, uid

    async def status(c: Client) -> int:
        try:
            await access_check(redis, c.cookies[sessions.COOKIE_NAME], gid)()
        except HTTPException as exc:
            return exc.status_code
        return 200

    bea, bea_id = await member("bea15")
    assert await status(bea) == 200
    await admin.delete(f"/api/cases/{case_id}/members/{bea_id}")
    assert await status(bea) == 404  # ya no es miembro

    cris, cris_id = await member("cris15")
    assert await status(cris) == 200
    await sessions.destroy_all(redis, uuid.UUID(cris_id))
    assert await status(cris) == 401  # sesión revocada (cambio de contraseña, MFA…)

    dani, dani_id = await member("dani15")
    assert (await admin.patch(f"/api/users/{dani_id}", json={"disabled": True})).status_code == 200
    assert await status(dani) == 401  # usuario desactivado
