"""Pruebas adversariales del cifrado de API keys (F2-08): AES-256-GCM con clave maestra.

Solo usa las funciones públicas (`crypto.encrypt/decrypt/load_master_key`, `keys.store_key/
resolve_key/rotate_master/list_keys`), sin ver su cuerpo.
"""

import base64
import binascii
import json
import uuid

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.secrets import keys
from rastro_api.core.secrets.crypto import decrypt, encrypt, load_master_key
from rastro_api.db.base import get_engine
from rastro_api.db.models import User

M1 = b"\x01" * 32
M2 = b"\x02" * 32
CORE = uuid.uuid4().hex
SECRET = f"TESTKEY-{CORE}"


def variants(secret: str) -> list[str]:
    """Formas en que el texto plano podría colarse en la BD."""
    raw = secret.encode()
    return [
        secret,
        CORE,
        raw.hex(),
        base64.b64encode(raw).decode(),
        base64.urlsafe_b64encode(raw).decode().rstrip("="),
        base64.b64encode(raw[8:]).decode()[:20],
    ]


def flip(token: str, pos: int) -> str:
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
    c = token[pos]
    repl = "B" if c == "A" else "A"
    if c not in alphabet:
        repl = c  # separadores o relleno: se deja igual y se cambia el siguiente
        return flip(token, pos + 1)
    return token[:pos] + repl + token[pos + 1 :]


# --------------------------------------------------------------------------- crypto puro


def test_same_plaintext_encrypts_differently_each_time() -> None:
    tokens = {encrypt(M1, SECRET) for _ in range(50)}
    assert len(tokens) == 50, "nonce repetido: GCM pierde la confidencialidad y la integridad"


def test_token_carries_no_recognisable_plaintext() -> None:
    token = encrypt(M1, SECRET)
    for v in variants(SECRET):
        assert v not in token


@pytest.mark.parametrize("other", [M2, b"\x01" * 31 + b"\x00", b"\x00" * 32])
def test_other_master_key_never_decrypts(other: bytes) -> None:
    token = encrypt(M1, SECRET)
    with pytest.raises(Exception):  # noqa: B017 - cualquier fallo vale, nunca el texto
        out = decrypt(other, token)
        assert SECRET not in out


@pytest.mark.parametrize("aad", [b"", b"otra-fila", uuid.uuid4().bytes])
def test_wrong_associated_data_never_decrypts(aad: bytes) -> None:
    token = encrypt(M1, SECRET, aad=b"fila-1")
    with pytest.raises(Exception):  # noqa: B017
        decrypt(M1, token, aad=aad)


def test_every_single_char_tamper_is_detected() -> None:
    token = encrypt(M1, SECRET)
    for pos in range(0, len(token) - 2):
        bad = flip(token, pos)
        if bad == token:
            continue
        try:
            out = decrypt(M1, bad)
        except Exception:  # noqa: S112 - rechazar es lo esperado
            continue
        # Solo es aceptable si la base64 decodifica a los mismos bytes (bits de relleno)
        assert out == SECRET, f"cambio en la posición {pos} aceptado con otro texto"


@pytest.mark.parametrize("cut", [0, 1, 8, 12, 16, 28])
def test_truncated_token_is_rejected(cut: int) -> None:
    token = encrypt(M1, SECRET)
    with pytest.raises(Exception):  # noqa: B017
        decrypt(M1, token[:cut])


@pytest.mark.parametrize("junk", ["", "====", "no-es-base64!!", "A" * 40, json.dumps({"a": 1})])
def test_garbage_token_is_rejected(junk: str) -> None:
    with pytest.raises(Exception):  # noqa: B017
        decrypt(M1, junk)


@pytest.mark.parametrize("size", [0, 16, 24, 31, 33, 64])
def test_master_key_must_be_exactly_256_bits(size: int) -> None:
    """AES-256: una clave de 16 o 24 bytes daría AES-128/192 sin avisar."""
    with pytest.raises(ValueError):
        load_master_key(base64.b64encode(b"k" * size).decode())


@pytest.mark.parametrize("raw", ["", " ", "no base64 !!", "a" * 43, "%%%"])
def test_master_key_garbage_is_rejected(raw: str) -> None:
    with pytest.raises((ValueError, binascii.Error)):
        load_master_key(raw)


@pytest.mark.parametrize("size", [16, 24])
def test_encrypt_refuses_short_keys(size: int) -> None:
    with pytest.raises(ValueError):
        encrypt(b"k" * size, SECRET)


@pytest.mark.parametrize("plain", ["", "ñandú-ключ-🔑", "x" * 10_000, "a\x00b"])
def test_roundtrip_of_unusual_plaintexts(plain: str) -> None:
    assert decrypt(M1, encrypt(M1, plain, aad=b"r"), aad=b"r") == plain


# --------------------------------------------------------------------------- con la BD


async def admin_id(db: AsyncSession) -> uuid.UUID:
    uid = await db.scalar(select(User.id).where(User.username == "root"))
    assert uid is not None
    return uid


async def api_keys_dump() -> str:
    async with get_engine().connect() as conn:
        rows = (await conn.execute(text("SELECT t::text FROM api_keys t"))).scalars()
        return "\n".join(rows)


async def test_no_column_of_api_keys_holds_the_plaintext(started_app: None) -> None:
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        uid = await admin_id(db)
        await keys.store_key(db, M1, source_id="adv", secret=SECRET, created_by=uid)
        await keys.store_key(
            db, M1, source_id="adv", secret=SECRET, owner_user_id=uid, created_by=uid
        )
        await db.commit()
    dump = await api_keys_dump()
    assert dump.count("\n") >= 1
    for v in variants(SECRET):
        assert v not in dump, f"forma reconocible de la clave en api_keys: {v[:12]}…"


async def test_same_secret_twice_gives_different_ciphertexts(started_app: None) -> None:
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        uid = await admin_id(db)
        a = await keys.store_key(db, M1, source_id="a", secret=SECRET, created_by=uid)
        b = await keys.store_key(db, M1, source_id="b", secret=SECRET, created_by=uid)
        await db.commit()
        assert a.ciphertext != b.ciphertext


async def test_other_master_key_cannot_resolve_any_row(started_app: None) -> None:
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        uid = await admin_id(db)
        await keys.store_key(db, M1, source_id="adv", secret=SECRET, created_by=uid)
        await db.commit()
        try:
            found = await keys.resolve_key(db, M2, "adv", uid)
        except Exception:
            return
        assert found is None or SECRET not in str(found), "descifrada con otra clave maestra"


async def test_rotation_leaves_no_row_readable_with_old_master(started_app: None) -> None:
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        uid = await admin_id(db)
        for i in range(5):
            await keys.store_key(db, M1, source_id=f"s{i}", secret=f"{SECRET}-{i}", created_by=uid)
        await db.commit()
        before = await api_keys_dump()
        assert await keys.rotate_master(db, M1, M2) == 5
        await db.commit()
        after = await api_keys_dump()
        assert before != after
        for i in range(5):
            found = await keys.resolve_key(db, M2, f"s{i}", uid)
            assert found is not None and found[1] == f"{SECRET}-{i}"
            with pytest.raises(Exception):  # noqa: B017
                await keys.resolve_key(db, M1, f"s{i}", uid)


async def test_rotation_with_a_row_under_foreign_master_is_atomic(started_app: None) -> None:
    """Si una fila no se descifra con la clave vieja, no se rota a medias."""
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        uid = await admin_id(db)
        await keys.store_key(db, M1, source_id="ok", secret="uno", created_by=uid)
        await keys.store_key(db, M2, source_id="ajena", secret="dos", created_by=uid)
        await db.commit()
    before = await api_keys_dump()
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        with pytest.raises(Exception):  # noqa: B017
            await keys.rotate_master(db, M1, b"\x03" * 32)
            await db.commit()
        await db.rollback()
    assert await api_keys_dump() == before
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        uid = await admin_id(db)
        assert (await keys.resolve_key(db, M1, "ok", uid) or (None, None))[1] == "uno"


async def test_listing_shows_at_most_last_four_chars(started_app: None) -> None:
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        uid = await admin_id(db)
        await keys.store_key(db, M1, source_id="adv", secret=SECRET, created_by=uid)
        await db.commit()
        listed = json.dumps(await keys.list_keys(db), default=str)
    assert CORE not in listed
    assert CORE[:-4] not in listed and CORE[-8:] not in listed
