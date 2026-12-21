"""Webhooks de aviso del admin (F5 · E6; docs/api/F5.md §6.2).

- El secreto lo genera el servidor (32 bytes en base64url), va cifrado con la clave maestra
  (AES-256-GCM, el id como dato asociado) y solo sale al crearlo o rotarlo. Nada de este módulo
  lo registra.
- La firma es `sha256=<hex>`: HMAC-SHA256 con el secreto (sus bytes UTF-8) de
  `"<timestamp>.<cuerpo>"`, en `X-Rastro-Signature`, con `X-Rastro-Timestamp` en segundos Unix.
- El envío va por `SafeClient` (reglas SSRF; las redes internas solo con `RASTRO_EGRESS_ALLOW`),
  sin seguir redirecciones, 10 s por lectura y 15 s en total por intento, y sin reintentos
  propios: los reintentos los hace el job `deliver_webhook` del worker, con espera creciente.
"""

import asyncio
import hashlib
import hmac
import re
import secrets
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.secrets.crypto import decrypt, encrypt
from rastro_api.core.transforms.http import BlockedAddress, ResponseTooLarge, SafeClient
from rastro_api.db.notification_models import NotificationWebhook

SECRET_BYTES = 32
TIMEOUT = 10.0
DEADLINE = 15.0  # plazo total de un intento, cuerpo incluido (frena el goteo lento)
MAX_URL = 2048
MAX_ERROR = 300
MAX_RESPONSE_BYTES = 64 * 1024
USER_AGENT = "Rastro-Webhook/1"
_CONTROL = re.compile(r"[\x00-\x20\x7f]")


def new_secret() -> str:
    return secrets.token_urlsafe(SECRET_BYTES)


def _aad(webhook_id: uuid.UUID) -> bytes:
    return f"notification_webhook:{webhook_id}".encode()


def set_secret(master: bytes, row: NotificationWebhook, secret: str) -> None:
    """Cifra y guarda el secreto en la fila (que ya debe tener id)."""
    row.secret_enc = encrypt(master, secret, _aad(row.id))


def get_secret(master: bytes, row: NotificationWebhook) -> str:
    return decrypt(master, row.secret_enc, _aad(row.id))


async def rotate_master(db: AsyncSession, old: bytes, new: bytes) -> int:
    """Vuelve a cifrar los secretos con `new`. Todo o nada, como `keys.rotate_master`."""
    rows = (await db.scalars(select(NotificationWebhook).with_for_update())).all()
    plain = [(r, get_secret(old, r)) for r in rows]
    for r, secret in plain:
        set_secret(new, r, secret)
    await db.flush()
    return len(plain)


def check_url(url: str) -> str:
    """http(s), con host, sin usuario ni contraseña, sin fragmento ni caracteres de control y
    como mucho 2048 caracteres. ValueError si no."""
    if not url or len(url) > MAX_URL or _CONTROL.search(url):
        raise ValueError("invalid_url")
    try:
        parsed = httpx.URL(url)
    except (httpx.InvalidURL, TypeError):
        raise ValueError("invalid_url") from None
    if parsed.scheme not in ("http", "https") or not parsed.host:
        raise ValueError("invalid_url")
    if parsed.userinfo or parsed.fragment or "#" in url:
        raise ValueError("invalid_url")
    return url


def signature(secret: str, timestamp: int, body: bytes) -> str:
    mac = hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256)
    return f"sha256={mac.hexdigest()}"


def headers(secret: str, event: str, body: bytes, timestamp: int) -> dict[str, str]:
    return {
        "Content-Type": "application/json",
        "X-Rastro-Event": event,
        "X-Rastro-Timestamp": str(timestamp),
        "X-Rastro-Signature": signature(secret, timestamp, body),
    }


@dataclass(frozen=True)
class Result:
    ok: bool
    status: int | None
    error: str | None


def _error_text(exc: Exception) -> str:
    """Un motivo corto y sin nada de la URL, ni siquiera el host (docs/api/F5.md §6.2)."""
    if isinstance(exc, BlockedAddress):
        return "destino bloqueado (dirección interna o reservada)"
    if isinstance(exc, ResponseTooLarge):
        return "respuesta demasiado grande"
    if isinstance(exc, httpx.TooManyRedirects):
        return "redirección no admitida"
    if isinstance(exc, httpx.TimeoutException | TimeoutError):
        return "tiempo agotado"
    if isinstance(exc, ValueError):
        return "URL no válida"
    return f"error de red: {type(exc).__name__}"[:MAX_ERROR]


async def post(
    url: str,
    secret: str,
    event: str,
    body: bytes,
    *,
    allow: Sequence[str],
    timestamp: int,
    client: SafeClient | None = None,
) -> Result:
    """Un intento de entrega. Nunca lanza: devuelve si fue bien (2xx), el estado y el motivo."""
    own = client is None
    http = client or SafeClient(
        timeout=TIMEOUT,
        retries=0,
        allow=allow,
        max_redirects=0,
        max_bytes=MAX_RESPONSE_BYTES,
        user_agent=USER_AGENT,
    )
    try:
        async with asyncio.timeout(DEADLINE):
            response = await http.post(
                url, content=body, headers=headers(secret, event, body, timestamp)
            )
    except Exception as exc:  # cualquier fallo queda en la fila, no rompe el job
        return Result(False, None, _error_text(exc))
    finally:
        if own:
            await http.aclose()
    if 200 <= response.status_code < 300:
        return Result(True, response.status_code, None)
    return Result(False, response.status_code, f"HTTP {response.status_code}")


def record_result(row: NotificationWebhook, result: Result, at: datetime) -> None:
    """La última entrega queda en la fila (no se audita)."""
    row.last_status = result.status
    row.last_error = result.error
    row.last_at = at
