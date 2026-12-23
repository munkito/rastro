"""Utilidades de los transforms con clave de API del usuario (VirusTotal, AbuseIPDB).

La clave solo viaja en la cabecera de la petición: nunca en la URL, los mensajes de error, los
registros ni las propiedades de las entidades.
"""

import json
from datetime import UTC, datetime
from typing import Any

from ._common import SourceError


async def keyed_get(
    ctx: Any,
    url: str,
    *,
    source: str,
    headers: dict[str, str],
    params: dict[str, str] | None = None,
    errors: dict[int, str],
    missing_ok: bool = False,
) -> dict[str, Any] | None:
    """GET con clave; devuelve el objeto JSON, o `None` si hay 404 y `missing_ok`.

    `errors` traduce los códigos HTTP conocidos a un mensaje claro para el usuario.
    """
    resp = await ctx.http.get(url, params=params, headers=headers)
    ctx.raw(resp.content, str(resp.url))
    code = resp.status_code
    if missing_ok and code == 404:
        return None
    if code in errors:
        raise SourceError(errors[code])
    if code != 200:
        raise SourceError(f"{source} respondió {code}")
    try:
        data = json.loads(resp.content)
    except (ValueError, RecursionError):
        raise SourceError(f"{source} no devolvió JSON válido") from None
    if not isinstance(data, dict):
        raise SourceError(f"{source} devolvió una respuesta inesperada")
    return data


def require_key(ctx: Any, source: str) -> str:
    key = str(ctx.api_key or "").strip()  # una clave en blanco es como no tenerla
    if not key:
        raise SourceError(f"falta la clave de {source}: añádela en los ajustes de credenciales")
    return key


def iso(ts: Any) -> str | None:
    """Fecha ISO 8601 (UTC) de una marca Unix; `None` si no es un número razonable."""
    if isinstance(ts, bool) or not isinstance(ts, int | float):
        return None
    try:
        return datetime.fromtimestamp(ts, UTC).isoformat()
    except (OverflowError, OSError, ValueError):
        return None


def compact(props: dict[str, Any]) -> dict[str, Any]:
    """Quita los valores ausentes para no pisar propiedades existentes con vacíos."""
    return {k: v for k, v in props.items() if v is not None and v != ""}
