"""Claves de API de las fuentes (F2-08), cifradas con AES-256-GCM y la clave maestra.

El id de la fila va como dato asociado (`aad`): el texto cifrado de una clave no vale en otra fila.
Nada de este módulo registra ni devuelve el secreto salvo `resolve_key`, que lo usa el worker.
"""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.secrets.crypto import decrypt, encrypt
from rastro_api.db.transform_models import ApiKey


def _aad(key_id: uuid.UUID) -> bytes:
    return f"api_key:{key_id}".encode()


async def store_key(
    db: AsyncSession,
    master: bytes,
    *,
    source_id: str,
    secret: str,
    created_by: uuid.UUID,
    owner_user_id: uuid.UUID | None = None,
    daily_quota: int | None = None,
    monthly_quota: int | None = None,
) -> ApiKey:
    """Alta o sustitución de la clave de una fuente (de la organización si no hay usuario)."""
    if not secret:
        raise ValueError("la clave está vacía")
    owner = (
        ApiKey.owner_user_id.is_(None)
        if owner_user_id is None
        else (ApiKey.owner_user_id == owner_user_id)
    )
    # serializa altas concurrentes de la misma (fuente, dueño): sin esto, dos INSERT chocan con el
    # índice único y uno acaba en 500
    lock = f"api_key:{source_id}:{owner_user_id or 'org'}"
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": lock})
    row = await db.scalar(select(ApiKey).where(ApiKey.source_id == source_id, owner))
    if row is None:
        row = ApiKey(id=uuid.uuid4(), source_id=source_id, owner_user_id=owner_user_id)
        db.add(row)
    row.ciphertext = encrypt(master, secret, _aad(row.id))
    row.created_by = created_by
    row.daily_quota = daily_quota
    row.monthly_quota = monthly_quota
    row.updated_at = datetime.now(UTC)
    await db.flush()
    return row


async def delete_key(
    db: AsyncSession, *, source_id: str, owner_user_id: uuid.UUID | None = None
) -> bool:
    """Borra la clave de una fuente (de la organización si no hay usuario). False si no existe."""
    owner = (
        ApiKey.owner_user_id.is_(None)
        if owner_user_id is None
        else (ApiKey.owner_user_id == owner_user_id)
    )
    row = await db.scalar(select(ApiKey).where(ApiKey.source_id == source_id, owner))
    if row is None:
        return False
    await db.delete(row)
    await db.flush()
    return True


async def resolve_key(
    db: AsyncSession, master: bytes, source_id: str, user_id: uuid.UUID
) -> tuple[uuid.UUID, str] | None:
    """La clave del usuario o, si no tiene, la de la organización: (id, secreto)."""
    rows = (
        await db.scalars(
            select(ApiKey).where(
                ApiKey.source_id == source_id,
                (ApiKey.owner_user_id == user_id) | ApiKey.owner_user_id.is_(None),
            )
        )
    ).all()
    row = next((r for r in rows if r.owner_user_id == user_id), None) or next(iter(rows), None)
    if row is None:
        return None
    return row.id, decrypt(master, row.ciphertext, _aad(row.id))


async def org_secret(db: AsyncSession, master: bytes, source_id: str) -> str | None:
    """El secreto de la clave de la organización para `source_id`, o None (F6b-2, comprobar)."""
    row = await db.scalar(
        select(ApiKey).where(ApiKey.source_id == source_id, ApiKey.owner_user_id.is_(None))
    )
    return None if row is None else decrypt(master, row.ciphertext, _aad(row.id))


async def rotate_master(db: AsyncSession, old: bytes, new: bytes) -> int:
    """Vuelve a cifrar todas las claves con `new`. Todo o nada: si una no se descifra, excepción."""
    rows = (await db.scalars(select(ApiKey).with_for_update())).all()
    plain = [(r, decrypt(old, r.ciphertext, _aad(r.id))) for r in rows]
    for r, secret in plain:
        r.ciphertext = encrypt(new, secret, _aad(r.id))
    await db.flush()
    return len(plain)


async def list_keys(
    db: AsyncSession, owner_user_id: uuid.UUID | None = None
) -> list[dict[str, Any]]:
    """Metadatos de las claves (nunca el secreto ni un fragmento)."""
    stmt = select(ApiKey).order_by(ApiKey.source_id, ApiKey.owner_user_id)
    if owner_user_id is not None:
        stmt = stmt.where(ApiKey.owner_user_id == owner_user_id)
    return [
        {
            "id": str(r.id),
            "source_id": r.source_id,
            "owner_user_id": str(r.owner_user_id) if r.owner_user_id else None,
            "daily_quota": r.daily_quota,
            "monthly_quota": r.monthly_quota,
            "created_at": r.created_at.isoformat(),
            "updated_at": r.updated_at.isoformat(),
        }
        for r in (await db.scalars(stmt)).all()
    ]
