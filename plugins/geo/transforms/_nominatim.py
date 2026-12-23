"""Cliente de Nominatim: contacto obligatorio, 1 petición/s para todo el proceso y errores claros.

La política de uso de Nominatim pide un User-Agent identificable con contacto, como mucho 1
petición por segundo y nada masivo ni periódico. El núcleo construye el User-Agent y aplica el
límite de la fuente; aquí se repite la comprobación del contacto y el espaciado de 1 s dentro del
propio transform, de modo que ni una ejecución suelta ni dos a la vez lo incumplen aunque el
núcleo no lo hiciera.
"""

import asyncio
import json
import math
import time
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from rastro_sdk.errors import QuotaExhausted

BASE = "https://nominatim.openstreetmap.org"
SOURCE = "geo.nominatim"
MIN_INTERVAL = 1.0
MAX_WAIT = 20.0  # espera máxima por hueco: más allá se rechaza en vez de acumular cola
MAX_RETRY_AFTER = 86_400.0
MAX_JSON_BYTES = 2 * 1024 * 1024
MISSING_CONTACT = (
    "falta RASTRO_CONTACT_EMAIL: la fuente geo.nominatim exige un User-Agent con contacto"
)

# sustituibles en las pruebas (reloj falso)
clock: Callable[[], float] = time.monotonic
sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
_next_slot = 0.0


class SourceError(Exception):
    """Error de la fuente que se muestra tal cual en el panel de salida."""


def require_contact(ctx: Any) -> None:
    """Falla antes de la petición si el contexto sabe que no hay correo de contacto.

    El contexto del núcleo expone `contact_email`; uno que no lo exponga delega la comprobación
    en el núcleo (que ya falla antes de arrancar el transform).
    """
    if hasattr(ctx, "contact_email") and not str(ctx.contact_email or "").strip():
        raise SourceError(MISSING_CONTACT)


async def _wait_turn() -> None:
    """Reserva el siguiente hueco de 1 s sin await entre leer y escribir (atómico)."""
    global _next_slot
    now = clock()
    slot = max(now, _next_slot)
    if slot - now > MAX_WAIT:
        raise SourceError(
            f"Nominatim está saturado (cola de más de {MAX_WAIT:.0f} s); inténtalo más tarde"
        )
    _next_slot = slot + MIN_INTERVAL
    if slot > now:
        try:
            await sleep(slot - now)
        except BaseException:
            # espera cancelada (p. ej. por el tiempo del transform): se devuelve el hueco
            # si sigue siendo la última reserva
            if _next_slot == slot + MIN_INTERVAL:
                _next_slot = slot
            raise


async def get(ctx: Any, path: str, params: dict[str, str]) -> Any:
    """GET a Nominatim con límite de 1/s. 429 → cuota agotada; el JSON se registra con `raw`."""
    require_contact(ctx)
    await _wait_turn()
    try:
        resp = await ctx.http.get(f"{BASE}/{path}", params=params)
    except httpx.HTTPError as exc:
        raise SourceError(f"Nominatim no responde ({type(exc).__name__})") from None
    ctx.raw(resp.content, str(resp.url))
    if resp.status_code == 429:
        try:
            seconds = float(resp.headers.get("retry-after", ""))
        except ValueError:
            seconds = math.nan
        wait = min(max(0.0, seconds), MAX_RETRY_AFTER) if math.isfinite(seconds) else None
        raise QuotaExhausted(SOURCE, wait)
    if resp.status_code == 403:
        raise SourceError("Nominatim bloqueó la petición (403): revisa el contacto y el volumen")
    if resp.status_code != 200 or len(resp.content) > MAX_JSON_BYTES:
        raise SourceError(f"Nominatim respondió {resp.status_code}")
    try:
        return json.loads(resp.content)
    except (ValueError, RecursionError):
        raise SourceError("Nominatim no devolvió JSON válido") from None
