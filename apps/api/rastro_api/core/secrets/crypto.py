"""Cifrado AES-256-GCM con la clave maestra (RASTRO_MASTER_KEY, 32 bytes en base64)."""

import base64
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

NONCE_BYTES = 12


class MasterKeyError(ValueError):
    pass


def load_master_key(b64: str) -> bytes:
    try:
        key = base64.b64decode(b64, validate=True)
    except ValueError as exc:
        raise MasterKeyError("RASTRO_MASTER_KEY no es base64 válido") from exc
    if len(key) != 32:
        raise MasterKeyError("RASTRO_MASTER_KEY debe tener 32 bytes")
    return key


def _check(key: bytes) -> None:
    # AES-256-GCM: nunca AES-128/192 por error de configuración
    if len(key) != 32:
        raise ValueError("la clave debe tener 32 bytes (AES-256)")


def encrypt(key: bytes, plaintext: str, aad: bytes = b"") -> str:
    _check(key)
    nonce = os.urandom(NONCE_BYTES)
    ct = AESGCM(key).encrypt(nonce, plaintext.encode(), aad)
    return base64.b64encode(nonce + ct).decode()


def decrypt(key: bytes, token: str, aad: bytes = b"") -> str:
    _check(key)
    raw = base64.b64decode(token)
    nonce, ct = raw[:NONCE_BYTES], raw[NONCE_BYTES:]
    return AESGCM(key).decrypt(nonce, ct, aad).decode()
