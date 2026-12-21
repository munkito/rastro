"""Avisos en la aplicación (F5-20; docs/api/F5.md §6.1): solo los propios, paginación por `before`,
marcar uno y todos."""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.db.base import get_engine
from rastro_api.db.models import User
from rastro_api.db.notification_models import Notification
from tests.conftest import Client, MakeClient


async def _seed(username: str, n: int) -> None:
    async with AsyncSession(get_engine()) as db:
        uid = await db.scalar(select(User.id).where(User.username == username))
        for i in range(n):
            db.add(Notification(user_id=uid, kind="schedule_diff", payload={"counts": {"new": i}}))
            await db.flush()
        await db.commit()


async def test_listar_paginar_y_marcar(make_user: MakeClient, admin: Client) -> None:
    ana = await make_user("ana")
    await _seed("ana", 5)
    await _seed("root", 1)
    body = (await ana.get("/api/notifications", params={"limit": 2})).json()
    assert body["unread"] == 5 and len(body["items"]) == 2
    first, second = body["items"]
    assert first["created_at"] >= second["created_at"] and first["read_at"] is None
    rest = (await ana.get("/api/notifications", params={"before": second["id"]})).json()["items"]
    seen = {first["id"], second["id"]} | {i["id"] for i in rest}
    assert len(rest) == 3 and len(seen) == 5

    assert (await ana.post(f"/api/notifications/{first['id']}/read")).status_code == 204
    assert (await ana.post(f"/api/notifications/{first['id']}/read")).status_code == 204
    body = (await ana.get("/api/notifications", params={"unread": "true"})).json()
    assert body["unread"] == 4 and first["id"] not in {i["id"] for i in body["items"]}

    # los de otro usuario: 404, como si no existieran; tampoco sirven de cursor
    other = (await admin.get("/api/notifications")).json()["items"][0]["id"]
    assert (await ana.post(f"/api/notifications/{other}/read")).status_code == 404
    assert (await ana.post(f"/api/notifications/{uuid.uuid4()}/read")).status_code == 404
    assert (await ana.post("/api/notifications/no-es-uuid/read")).status_code == 404
    r = await ana.get("/api/notifications", params={"before": other})
    assert r.status_code == 422

    assert (await ana.post("/api/notifications/read-all")).status_code == 204
    assert (await ana.get("/api/notifications")).json()["unread"] == 0
    assert (await admin.get("/api/notifications")).json()["unread"] == 1


async def test_sin_sesion_401(anon: Client) -> None:
    assert (await anon.get("/api/notifications")).status_code == 401
    assert (await anon.post("/api/notifications/read-all")).status_code == 401
