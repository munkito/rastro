"""WebSocket de ejecuciones: Origin, autenticación con la sesión, permisos y retransmisión."""

import asyncio
import json
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.auth import sessions
from rastro_api.core.transforms.queue import channel
from rastro_api.db.base import get_engine
from rastro_api.main import app
from rastro_api.routers.ws import authorize, origin_ok, relay
from tests.conftest import Client, MakeClient
from tests.test_transforms_runs_api import graph_with, start
from tests.transform_fixtures import demo_registry


@pytest.mark.parametrize(
    ("origin", "ok"),
    [
        (None, False),
        ("https://localhost", True),
        ("HTTPS://LOCALHOST", True),
        ("https://localhost:8443", False),
        ("http://localhost", False),
        ("https://evil.example", False),
        ("null", False),
    ],
)
def test_origin(origin: str | None, ok: bool) -> None:
    assert origin_ok(origin, "https://localhost") is ok


async def test_autoriza_por_sesion_y_caso(
    admin: Client, make_user: MakeClient, tmp_path: Path
) -> None:
    old, app.state.transforms = app.state.transforms, demo_registry(tmp_path)
    try:
        _, gid, ids = await graph_with(admin, ("rastro.Domain", "a.com"))
        run = (await start(admin, gid, "demo.x.any", ids)).json()
    finally:
        app.state.transforms = old
    stranger = await make_user("sam")
    redis = app.state.redis
    async with AsyncSession(get_engine()) as db:
        got, jobs = await authorize(db, redis, admin.cookies[sessions.COOKIE_NAME], run["id"])
        assert str(got.id) == run["id"] and len(jobs) == 1
        for token, code in [
            (None, 401),
            ("falso", 401),
            (stranger.cookies[sessions.COOKIE_NAME], 404),
        ]:
            with pytest.raises(HTTPException) as exc:
                await authorize(db, redis, token, run["id"])
            assert exc.value.status_code == code
        with pytest.raises(HTTPException):
            await authorize(db, redis, admin.cookies[sessions.COOKIE_NAME], "no-uuid")


async def test_retransmite_hasta_el_fin() -> None:
    redis = app.state.redis
    sent: list[str] = []

    async def send(text: str) -> None:
        sent.append(text)

    task = asyncio.create_task(relay(redis, "r1", send, already_final=False))
    await asyncio.sleep(0.1)
    for ev in (
        {"type": "log", "message": "hola"},
        {"type": "done", "status": "done"},
        {"type": "log", "message": "tarde"},
    ):
        await redis.publish(channel("r1"), json.dumps(ev))
    await asyncio.wait_for(task, 2)
    assert [json.loads(s)["type"] for s in sent] == ["log", "done"]
    sent.clear()
    await relay(redis, "r1", send, already_final=True)
    assert sent == []
