"""Firma de paquetes instalables (F6 · E5, docs/desarrollo-transforms.md).

- Lo firmado es el SHA-256 (32 bytes en bruto) de los bytes exactos del `.zip`.
- La firma es Ed25519 (64 bytes) y viaja aparte del zip (`<paquete>.zip.sig`), en base64 con
  un salto de línea al final; también se aceptan los 64 bytes en bruto.
- Una clave pública es la clave Ed25519 en bruto (32 bytes) en base64. Su huella, la que se
  audita, es `ed25519:` más los 16 primeros caracteres hexadecimales de su SHA-256.

Necesita `cryptography` (extra `rastro-sdk[sign]`; la API ya la tiene).
"""

import base64
import binascii
import hashlib
from collections.abc import Iterable
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

SIG_BYTES = 64
KEY_BYTES = 32
MAX_SIG_FILE = 1024


class SignatureFormatError(ValueError):
    """La firma o la clave no tienen el formato esperado."""


def digest(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


def parse_signature(raw: bytes) -> bytes:
    """Los 64 bytes de la firma, en bruto o en base64."""
    if len(raw) == SIG_BYTES:
        return raw
    if len(raw) > MAX_SIG_FILE:
        raise SignatureFormatError("la firma es demasiado larga")
    try:
        out = base64.b64decode(raw.strip(), validate=True)
    except (binascii.Error, ValueError):
        raise SignatureFormatError("la firma no es base64 ni 64 bytes en bruto") from None
    if len(out) != SIG_BYTES:
        raise SignatureFormatError(f"la firma debe tener {SIG_BYTES} bytes")
    return out


def parse_public_key(text: str) -> Ed25519PublicKey:
    """Una clave pública: 32 bytes en bruto en base64."""
    try:
        raw = base64.b64decode(text.strip(), validate=True)
    except (binascii.Error, ValueError):
        raise SignatureFormatError("la clave pública no es base64") from None
    if len(raw) != KEY_BYTES:
        raise SignatureFormatError(f"la clave pública debe tener {KEY_BYTES} bytes")
    return Ed25519PublicKey.from_public_bytes(raw)


def public_raw(key: Ed25519PublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def public_text(key: Ed25519PublicKey) -> str:
    return base64.b64encode(public_raw(key)).decode()


def fingerprint(key: Ed25519PublicKey) -> str:
    return "ed25519:" + hashlib.sha256(public_raw(key)).hexdigest()[:16]


def verify(data: bytes, signature: bytes, keys: Iterable[Ed25519PublicKey]) -> str | None:
    """La huella de la clave de confianza que valida la firma, o None si ninguna lo hace."""
    sig = parse_signature(signature)
    message = digest(data)
    for key in keys:
        try:
            key.verify(sig, message)
        except InvalidSignature:
            continue
        return fingerprint(key)
    return None


def sign(data: bytes, key: Ed25519PrivateKey) -> bytes:
    """La firma de `data` en base64, con salto de línea final (el contenido del `.sig`)."""
    return base64.b64encode(key.sign(digest(data))) + b"\n"


def load_private_key(path: Path) -> Ed25519PrivateKey:
    """Clave privada Ed25519 en PEM (PKCS#8, la de `openssl genpkey -algorithm ed25519`) o la
    semilla de 32 bytes en base64."""
    raw = path.read_bytes()
    if raw.lstrip().startswith(b"-----BEGIN"):
        try:
            key = serialization.load_pem_private_key(raw, password=None)
        except (ValueError, TypeError):
            raise SignatureFormatError("la clave privada PEM no se puede leer") from None
        if not isinstance(key, Ed25519PrivateKey):
            raise SignatureFormatError("la clave privada no es Ed25519")
        return key
    try:
        seed = base64.b64decode(raw.strip(), validate=True)
    except (binascii.Error, ValueError):
        raise SignatureFormatError("la clave privada no es PEM ni base64") from None
    if len(seed) != KEY_BYTES:
        raise SignatureFormatError(f"la semilla de la clave debe tener {KEY_BYTES} bytes")
    return Ed25519PrivateKey.from_private_bytes(seed)
