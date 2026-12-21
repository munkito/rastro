"""Cursor opaco de paginación (F7-PLAN §1.3; docs/api/F7-mcp.md §2).

`base64url(json).base64url(hmac)`: el desplazamiento y los filtros de la consulta, firmados con
HMAC-SHA256 de una clave derivada de la clave maestra y ligados al token y a la herramienta. Un
cursor manipulado, de otra herramienta o de otro token no vale (`InvalidCursor`).
"""

import base64
import binascii
import hashlib
import hmac
import json
import uuid
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from rastro_api.core.secrets.crypto import load_master_key
from rastro_api.settings import get_settings

MAX_CURSOR_CHARS = 2048


class InvalidCursor(Exception):
    code = "invalid_cursor"


@dataclass(frozen=True, slots=True)
class Cursor:
    offset: int
    filters: dict[str, Any]


@lru_cache(maxsize=4)
def _key(master_b64: str) -> bytes:
    return hmac.new(load_master_key(master_b64), b"rastro-mcp-cursor-v1", hashlib.sha256).digest()


def _mac(body: bytes) -> bytes:
    return hmac.new(
        _key(get_settings().master_key.get_secret_value()), body, hashlib.sha256
    ).digest()


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def sign(token_id: uuid.UUID, tool: str, offset: int, filters: dict[str, Any]) -> str:
    payload = {"k": str(token_id), "t": tool, "o": offset, "f": filters}
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
    return f"{_b64(body)}.{_b64(_mac(body))}"


def read(raw: str, token_id: uuid.UUID, tool: str) -> Cursor:
    """El cursor si es auténtico y de este token y herramienta; si no, `InvalidCursor`."""
    if not raw or len(raw) > MAX_CURSOR_CHARS or raw.count(".") != 1 or not raw.isascii():
        raise InvalidCursor(InvalidCursor.code)
    body_b64, sig_b64 = raw.split(".")
    try:
        body = _unb64(body_b64)
    except (binascii.Error, ValueError) as exc:
        raise InvalidCursor(InvalidCursor.code) from exc
    # se compara la forma canónica: otra codificación de los mismos bytes no vale
    if _b64(body) != body_b64 or not hmac.compare_digest(sig_b64, _b64(_mac(body))):
        raise InvalidCursor(InvalidCursor.code)
    try:
        payload = json.loads(body)
    except ValueError as exc:
        raise InvalidCursor(InvalidCursor.code) from exc
    if not isinstance(payload, dict):
        raise InvalidCursor(InvalidCursor.code)
    offset, filters = payload.get("o"), payload.get("f")
    if (
        payload.get("k") != str(token_id)
        or payload.get("t") != tool
        or not isinstance(offset, int)
        or offset < 0
        or not isinstance(filters, dict)
    ):
        raise InvalidCursor(InvalidCursor.code)
    return Cursor(offset, filters)
