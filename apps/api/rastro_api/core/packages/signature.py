"""Firma de un paquete contra las claves de `RASTRO_PACKAGE_TRUSTED_KEYS` (F6 · E5).

Formato (el del SDK, `rastro_sdk.package_sign`): Ed25519 sobre el SHA-256 de los bytes exactos
del zip; la firma en base64 (o los 64 bytes en bruto) y las claves públicas en base64.
"""

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from rastro_api.logging_setup import log
from rastro_api.settings import get_settings
from rastro_sdk import package_sign
from rastro_sdk.package_sign import SignatureFormatError

UNSIGNED = "sin firma"


class SignatureRejected(Exception):
    """Hay firma pero no vale: nunca se instala, ni marcando «Instalar sin firma»."""


def parse_keys(raw: str) -> list[Ed25519PublicKey]:
    """Las claves válidas de la lista; una mal escrita se salta y se registra (sin el valor)."""
    out = []
    for n, item in enumerate(p.strip() for p in raw.split(",")):
        if not item:
            continue
        try:
            out.append(package_sign.parse_public_key(item))
        except (SignatureFormatError, ValueError):
            log.warning("packages.trusted_key_invalid", position=n + 1)
    return out


def trusted_keys() -> list[Ed25519PublicKey]:
    return parse_keys(get_settings().package_trusted_keys_raw)


def verify(data: bytes, signature: bytes) -> str:
    """La huella de la clave de confianza que firma `data`. `SignatureRejected` si la firma está
    mal formada o ninguna clave de confianza la valida."""
    keys = trusted_keys()
    try:
        signer = package_sign.verify(data, signature, keys)
    except SignatureFormatError as exc:
        raise SignatureRejected(f"firma mal formada: {exc}") from None
    if signer is None:
        why = (
            "ninguna clave de confianza valida la firma"
            if keys
            else ("no hay claves de confianza (RASTRO_PACKAGE_TRUSTED_KEYS)")
        )
        raise SignatureRejected(why)
    return signer
