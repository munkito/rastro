"""Caché de la salida de los transforms (F2-06), en PostgreSQL.

Clave: SHA-256 de (transform, versión, valor normalizado de la entrada, settings canónicos). Guarda
la salida del transform y la huella (SHA-256 y URL) de cada respuesta, para que lo que sale de la
caché conserve su procedencia; nunca la respuesta en bruto: las evidencias son cosa del caso.

Formato: `{"results": [...], "raws": [{"sha256", "url"}]}`. Se sigue leyendo el anterior (una lista
de resultados sin huellas) hasta que caduque.
"""

import dataclasses
import hashlib
import json
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.db.transform_models import TransformCache
from rastro_sdk import OutEntity


def cache_key(
    transform_id: str,
    version: str,
    value: str,
    settings: dict[str, Any],
    case_id: str,
    *,
    type_id: str = "",
    properties: dict[str, Any] | None = None,
) -> str:
    """Clave de la caché: la entidad exacta que recibe la fuente, dentro de un caso.

    Entran el tipo y todas las propiedades (hash canónico): varios transforms consultan por
    `properties` (LEI, CIK, coordenadas) y dos entidades con el mismo valor y distintas
    propiedades no pueden compartir resultado (F5).

    El caso entra en la clave para que ninguna investigación pueda sembrar resultados en otra ni
    saber, por un acierto de caché, que otra consultó el mismo valor (F17, F19).
    """
    canon = json.dumps(
        [transform_id, version, value, settings, case_id, type_id, properties or {}],
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canon.encode()).hexdigest()


def dumps(results: Sequence[OutEntity]) -> list[dict[str, Any]]:
    return [dataclasses.asdict(r) for r in results]


def loads(data: list[dict[str, Any]]) -> list[OutEntity]:
    fields = {f.name for f in dataclasses.fields(OutEntity)}
    return [OutEntity(**{k: v for k, v in d.items() if k in fields}) for d in data]


Raw = dict[str, str]


async def get_entry(
    db: AsyncSession, key: str, *, now: datetime | None = None, not_before: datetime | None = None
) -> tuple[list[OutEntity], list[Raw]] | None:
    """Resultados y huellas de las respuestas, o `None` si no hay, caducó o es anterior a
    `not_before` (ejecuciones programadas, F5-19: solo lo posterior a la ejecución anterior)."""
    now = now or datetime.now(UTC)
    stmt = select(TransformCache.results).where(
        TransformCache.key == key, TransformCache.expires_at > now
    )
    if not_before is not None:
        stmt = stmt.where(TransformCache.created_at >= not_before)
    row = await db.scalar(stmt)
    if row is None:
        return None
    if isinstance(row, list):
        return loads(row), []
    raws = [
        {"sha256": str(r["sha256"]), "url": str(r["url"])}
        for r in row.get("raws", [])
        if isinstance(r, dict) and "sha256" in r and "url" in r
    ]
    return loads(row.get("results", [])), raws


async def get(db: AsyncSession, key: str, *, now: datetime | None = None) -> list[OutEntity] | None:
    entry = await get_entry(db, key, now=now)
    return None if entry is None else entry[0]


async def put(
    db: AsyncSession,
    key: str,
    transform_id: str,
    results: Sequence[OutEntity],
    *,
    ttl: int,
    now: datetime | None = None,
    raws: Sequence[Raw] = (),
    case_id: uuid.UUID | None = None,
) -> None:
    """Guarda o sustituye. Con `ttl` 0 no guarda nada. `case_id` permite purgar la caché del caso
    al vencer su retención (F8-03)."""
    if ttl <= 0:
        return
    now = now or datetime.now(UTC)
    values = {
        "key": key,
        "transform_id": transform_id,
        "case_id": case_id,
        "results": {"results": dumps(results), "raws": [dict(r) for r in raws]},
        "created_at": now,
        "expires_at": now + timedelta(seconds=ttl),
    }
    stmt = insert(TransformCache).values(**values)
    await db.execute(
        stmt.on_conflict_do_update(
            index_elements=[TransformCache.key],
            set_={k: stmt.excluded[k] for k in ("results", "case_id", "created_at", "expires_at")},
        )
    )


async def purge_expired(db: AsyncSession, *, now: datetime | None = None) -> int:
    res = await db.execute(
        delete(TransformCache).where(TransformCache.expires_at <= (now or datetime.now(UTC)))
    )
    return int(getattr(res, "rowcount", 0) or 0)
