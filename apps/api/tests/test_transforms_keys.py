"""Claves de API de las fuentes cifradas con la clave maestra (F2-08)."""

import base64
import uuid

import pytest
from cryptography.exceptions import InvalidTag
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.secrets import keys
from rastro_api.db.base import get_engine
from rastro_api.db.models import User
from rastro_api.db.transform_models import ApiKey

OLD = b"o" * 32
NEW = b"n" * 32
SECRET = "TESTKEY-f2-08-abcdef"


async def admin_id(db: AsyncSession) -> uuid.UUID:
    uid = await db.scalar(select(User.id).where(User.username == "root"))
    assert uid is not None
    return uid


async def test_en_bd_solo_hay_texto_cifrado(started_app: None) -> None:
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        uid = await admin_id(db)
        row = await keys.store_key(db, OLD, source_id="demo", secret=SECRET, created_by=uid)
        await db.commit()
        raw = (
            await db.execute(text("SELECT ciphertext FROM api_keys WHERE id = :i"), {"i": row.id})
        ).scalar_one()
        assert SECRET not in raw
        assert SECRET.encode() not in base64.b64decode(raw)
        assert await keys.resolve_key(db, OLD, "demo", uid) == (row.id, SECRET)


async def test_sin_la_clave_maestra_no_se_descifra(started_app: None) -> None:
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        uid = await admin_id(db)
        await keys.store_key(db, OLD, source_id="demo", secret=SECRET, created_by=uid)
        await db.commit()
        with pytest.raises(InvalidTag):
            await keys.resolve_key(db, NEW, "demo", uid)


async def test_el_texto_cifrado_esta_atado_a_su_fila(started_app: None) -> None:
    """Copiar el cifrado de una clave a otra fila no sirve: el id va como dato asociado."""
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        uid = await admin_id(db)
        a = await keys.store_key(db, OLD, source_id="a", secret=SECRET, created_by=uid)
        b = await keys.store_key(db, OLD, source_id="b", secret="otra", created_by=uid)
        b.ciphertext = a.ciphertext
        await db.commit()
        with pytest.raises(InvalidTag):
            await keys.resolve_key(db, OLD, "b", uid)


async def test_la_del_usuario_gana_a_la_de_la_organizacion(started_app: None) -> None:
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        uid = await admin_id(db)
        await keys.store_key(db, OLD, source_id="demo", secret="org", created_by=uid)
        mine = await keys.store_key(
            db, OLD, source_id="demo", secret="mia", owner_user_id=uid, created_by=uid
        )
        await db.commit()
        assert await keys.resolve_key(db, OLD, "demo", uid) == (mine.id, "mia")
        other = uuid.uuid4()
        found = await keys.resolve_key(db, OLD, "demo", other)
        assert found is not None and found[1] == "org"
        assert await keys.resolve_key(db, OLD, "nada", uid) is None


async def test_guardar_otra_vez_sustituye(started_app: None) -> None:
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        uid = await admin_id(db)
        await keys.store_key(db, OLD, source_id="demo", secret="v1", created_by=uid)
        await keys.store_key(db, OLD, source_id="demo", secret="v2", created_by=uid)
        await db.commit()
        assert len((await db.scalars(select(ApiKey))).all()) == 1
        found = await keys.resolve_key(db, OLD, "demo", uid)
        assert found is not None and found[1] == "v2"


async def test_rotar_la_clave_maestra(started_app: None) -> None:
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        uid = await admin_id(db)
        await keys.store_key(db, OLD, source_id="a", secret="sa", created_by=uid)
        await keys.store_key(db, OLD, source_id="b", secret="sb", owner_user_id=uid, created_by=uid)
        await db.commit()
        assert await keys.rotate_master(db, OLD, NEW) == 2
        await db.commit()
        found = await keys.resolve_key(db, NEW, "b", uid)
        assert found is not None and found[1] == "sb"
        with pytest.raises(InvalidTag):
            await keys.resolve_key(db, OLD, "a", uid)


async def test_rotar_con_clave_vieja_erronea_no_toca_nada(started_app: None) -> None:
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        uid = await admin_id(db)
        await keys.store_key(db, OLD, source_id="a", secret="sa", created_by=uid)
        await db.commit()
        with pytest.raises(InvalidTag):
            await keys.rotate_master(db, NEW, OLD)
        await db.rollback()
        found = await keys.resolve_key(db, OLD, "a", uid)
        assert found is not None and found[1] == "sa"


async def test_el_listado_no_lleva_secretos(started_app: None) -> None:
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        uid = await admin_id(db)
        await keys.store_key(
            db, OLD, source_id="demo", secret=SECRET, created_by=uid, daily_quota=5
        )
        await db.commit()
        listed = await keys.list_keys(db)
        assert listed == [
            {
                "id": listed[0]["id"],
                "source_id": "demo",
                "owner_user_id": None,
                "daily_quota": 5,
                "monthly_quota": None,
                "created_at": listed[0]["created_at"],
                "updated_at": listed[0]["updated_at"],
            }
        ]
        assert SECRET not in repr(listed)


async def test_delete_key_borra_solo_la_del_ambito(started_app: None) -> None:
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        uid = await admin_id(db)
        await keys.store_key(db, OLD, source_id="dk", secret="org", created_by=uid)
        await keys.store_key(
            db, OLD, source_id="dk", secret="mine", created_by=uid, owner_user_id=uid
        )
        assert await keys.delete_key(db, source_id="dk", owner_user_id=uid) is True
        assert await keys.delete_key(db, source_id="dk", owner_user_id=uid) is False
        found = await keys.resolve_key(db, OLD, "dk", uid)
        assert found is not None and found[1] == "org"
        assert await keys.delete_key(db, source_id="dk") is True
        assert await keys.resolve_key(db, OLD, "dk", uid) is None
        await db.rollback()
