"""Pruebas unitarias del núcleo: contraseñas, cifrado y TOTP."""

import base64

import pyotp
import pytest

from rastro_api.core.auth import totp
from rastro_api.core.auth.passwords import hash_password, password_problem, verify_password
from rastro_api.core.secrets.crypto import MasterKeyError, decrypt, encrypt, load_master_key

KEY = b"k" * 32


def test_hash_is_argon2id() -> None:
    """F0-04."""
    assert hash_password("una-clave-larga-1").startswith("$argon2id$")


def test_verify_password() -> None:
    h = hash_password("una-clave-larga-1")
    assert verify_password(h, "una-clave-larga-1")
    assert not verify_password(h, "otra")
    assert not verify_password(None, "una-clave-larga-1")
    assert not verify_password("no-es-un-hash", "x")


@pytest.mark.parametrize(
    ("pw", "bad"), [("corta", True), ("x" * 12, False), ("a\x00" * 10, True), ("x" * 2000, True)]
)
def test_password_policy(pw: str, bad: bool) -> None:
    assert (password_problem(pw) is not None) is bad


def test_encrypt_roundtrip_and_tamper() -> None:
    token = encrypt(KEY, "secreto", aad=b"user1")
    assert "secreto" not in token
    assert decrypt(KEY, token, aad=b"user1") == "secreto"
    with pytest.raises(Exception):  # noqa: B017  (InvalidTag)
        decrypt(KEY, token, aad=b"user2")
    with pytest.raises(Exception):  # noqa: B017
        decrypt(b"j" * 32, token, aad=b"user1")


def test_nonce_is_random() -> None:
    assert encrypt(KEY, "a") != encrypt(KEY, "a")


@pytest.mark.parametrize("raw", ["no-base64!", base64.b64encode(b"short").decode()])
def test_bad_master_key(raw: str) -> None:
    with pytest.raises(MasterKeyError):
        load_master_key(raw)


def test_totp_window() -> None:
    secret = totp.new_secret()
    now = 1_700_000_000.0
    code = pyotp.TOTP(secret).at(now)
    assert totp.matching_step(secret, code, now) == int(now // 30)
    assert totp.matching_step(secret, code, now + 30) is not None  # desfase de un paso
    assert totp.matching_step(secret, code, now + 300) is None
    assert totp.matching_step(secret, "abcdef", now) is None
    assert totp.matching_step(secret, "1234567", now) is None
