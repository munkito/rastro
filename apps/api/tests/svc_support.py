"""Ayudas para probar servicios del núcleo sin pasar por HTTP: sesión de BD y usuarios."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.db import base
from rastro_api.db.models import User
from tests.conftest import Client, case_body
from tests.graph_api_helpers import op, post_ok


@asynccontextmanager
async def session() -> AsyncIterator[AsyncSession]:
    assert base._sessionmaker is not None
    async with base._sessionmaker() as s:
        yield s


async def user_named(db: AsyncSession, username: str) -> User:
    return (await db.execute(select(User).where(User.username == username))).scalar_one()


async def seed_case(
    c: Client, name: str, values: list[str], type_id: str = "rastro.Location", **extra: Any
) -> tuple[str, str]:
    """Caso con un grafo y las entidades dadas; devuelve (case_id, graph_id)."""
    r = await c.post("/api/cases", json=case_body(name=name))
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    gid = (await c.get(f"/api/cases/{cid}/graphs")).json()[0]["id"]
    ents = [
        {"tmp_id": f"t{i}", "type_id": type_id, "value": v, **extra} for i, v in enumerate(values)
    ]
    await post_ok(c, gid, 0, op("add_entities", {"entities": ents}))
    return cid, gid
