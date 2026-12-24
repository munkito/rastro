"""Utilidades de las pruebas de retención y purga (F8 · E2, F8-02 y F8-03)."""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.transforms import cache
from rastro_api.db.base import get_engine
from rastro_api.db.graph_models import Entity, EntityHistory, Link, Provenance
from rastro_api.db.models import Case
from rastro_api.db.notification_models import Notification
from rastro_api.db.transform_models import Evidence, TransformCache
from tests.conftest import case_body
from tests.graph_api_helpers import add, id_map, op, post_ok

TODAY = date(2027, 3, 10)
NOW = datetime(2027, 3, 10, 4, tzinfo=UTC)


async def make_case(client: httpx.AsyncClient, name: str = "Caso de prueba") -> tuple[str, str]:
    """Caso con «Grafo 1»; devuelve (case_id, graph_id)."""
    r = await client.post("/api/cases", json=case_body(name=name))
    assert r.status_code == 201, r.text
    case_id = r.json()["id"]
    graphs = (await client.get(f"/api/cases/{case_id}/graphs")).json()
    return case_id, graphs[0]["id"]


async def set_retention(case_id: str, until: date) -> None:
    """La API no deja poner una fecha pasada: se escribe en la BD, como si el tiempo pasara."""
    async with AsyncSession(get_engine()) as db:
        await db.execute(
            update(Case).where(Case.id == uuid.UUID(case_id)).values(retention_until=until)
        )
        await db.commit()


async def mark_purged(case_id: str) -> None:
    async with AsyncSession(get_engine()) as db:
        await db.execute(
            update(Case)
            .where(Case.id == uuid.UUID(case_id))
            .values(purged_at=NOW, status="archived")
        )
        await db.commit()


async def populate(client: httpx.AsyncClient, gid: str) -> dict[str, str]:
    """Persona y correo (personales) enlazados a un dominio (no personal), más un enlace entre
    dos dominios. Devuelve los ids por nombre."""
    res = await post_ok(
        client,
        gid,
        0,
        add("Ana Prueba", type_id="rastro.Person"),
        add("ana@ejemplo.com", type_id="rastro.EmailAddress"),
        add("ejemplo.com", "otro.com", type_id="rastro.Domain"),
    )
    ids: dict[str, str] = {}
    for r in res["results"]:
        ids.update(id_map(r))
    person, email = ids["t0-Ana Prueba"], ids["t0-ana@ejemplo.com"]
    dom, other = ids["t0-ejemplo.com"], ids["t1-otro.com"]
    links = [
        {"tmp_id": "l1", "source_id": person, "target_id": email},
        {"tmp_id": "l2", "source_id": email, "target_id": dom},
        {"tmp_id": "l3", "source_id": dom, "target_id": other},
    ]
    res2 = await post_ok(client, gid, res["version"], op("add_links", {"links": links}))
    lmap = id_map(res2["results"][0])
    return {
        "person": person, "email": email, "domain": dom, "other": other,
        "l_person_email": lmap["l1"], "l_email_dom": lmap["l2"], "l_dom_dom": lmap["l3"],
    }  # fmt: skip


async def add_raw(case_id: str, gid: str, ids: dict[str, str]) -> None:
    """Evidencia, procedencia de la persona y del dominio, historia y caché del caso."""
    g = uuid.UUID(gid)
    async with AsyncSession(get_engine()) as db:
        db.add(Evidence(graph_id=g, sha256="a" * 64, url="https://x.test/a", body_gz=b"x"))
        for subject in ("person", "domain"):
            db.add(
                Provenance(
                    id=uuid.uuid4(), graph_id=g, subject_kind="entity",
                    subject_id=uuid.UUID(ids[subject]), transform_id="core.t.x",
                    transform_version="1", parameters={}, executed_by="ana",
                    executed_at=NOW, source_name="x",
                )
            )  # fmt: skip
        db.add(
            EntityHistory(
                graph_id=g, entity_id=uuid.UUID(ids["person"]), property="p",
                old_value="viejo", replaced_at=NOW, op_id=uuid.uuid4(),
            )
        )  # fmt: skip
        await cache.put(
            db, uuid.uuid4().hex + "0" * 32, "core.t.x", [], ttl=3600,
            case_id=uuid.UUID(case_id),
        )  # fmt: skip
        await db.commit()


async def counts(case_id: str, gid: str) -> dict[str, Any]:
    g, c = uuid.UUID(gid), uuid.UUID(case_id)
    async with AsyncSession(get_engine()) as db:

        async def n(model: Any, *where: Any) -> int:
            return int(await db.scalar(select(func.count()).select_from(model).where(*where)) or 0)

        types = list((await db.scalars(select(Entity.type_id).where(Entity.graph_id == g))).all())
        case = await db.get(Case, c)
        assert case is not None
        return {
            "types": sorted(types),
            "links": await n(Link, Link.graph_id == g),
            "evidence": await n(Evidence, Evidence.graph_id == g),
            "provenance": await n(Provenance, Provenance.graph_id == g),
            "history": await n(EntityHistory, EntityHistory.graph_id == g),
            "cache": await n(TransformCache, TransformCache.case_id == c),
            "status": case.status,
            "purged_at": case.purged_at,
        }


async def notifications_of(user_id: str) -> list[Notification]:
    async with AsyncSession(get_engine()) as db:
        rows = await db.scalars(
            select(Notification)
            .where(Notification.user_id == uuid.UUID(user_id))
            .order_by(Notification.created_at, Notification.id)
        )
        return list(rows.all())


async def user_id(client: httpx.AsyncClient) -> str:
    r = await client.get("/api/auth/me")
    assert r.status_code == 200, r.text
    return str(r.json()["id"])


def days(n: int) -> timedelta:
    return timedelta(days=n)
