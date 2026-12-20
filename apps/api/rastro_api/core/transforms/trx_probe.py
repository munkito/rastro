"""Prueba de conexión con un servidor TRX (F6 · E4).

TRX no tiene un listado ni una ruta de salud estándar, y lanzar un transform de prueba tendría
efectos (consultas a terceros) que el admin no ha pedido. La prueba es solo de alcance: un `GET`
de la URL base por el cliente común con protección SSRF. Cualquier respuesta por debajo de 500
cuenta como alcanzable (un 404 en la raíz es normal en TRX), salvo 401/403: token rechazado.
"""

from collections.abc import Sequence
from typing import Any

import httpx

from rastro_api.core.transforms.http import BlockedAddress, ResponseTooLarge, SafeClient
from rastro_api.core.transforms.remote_run import TOKEN_REJECTED, redact_token

PROBE_TIMEOUT = 15.0
PROBE_MAX_BYTES = 64 * 1024


async def probe_trx(url: str, token: str | None, allow: Sequence[str]) -> dict[str, Any]:
    """`{"ok", "status", "error"}`; no guarda nada ni ejecuta ningún transform."""
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        async with SafeClient(
            timeout=PROBE_TIMEOUT, retries=0, allow=allow, max_bytes=PROBE_MAX_BYTES
        ) as http:
            r = await http.get(url, headers=headers, read_at_most=PROBE_MAX_BYTES)
    except BlockedAddress as exc:
        return {"ok": False, "status": None, "error": f"destino bloqueado: {exc.host}"}
    except ResponseTooLarge:
        return {"ok": True, "status": 200, "error": None}
    except (httpx.HTTPError, ValueError) as exc:
        msg = f"no se pudo contactar con el servidor TRX ({type(exc).__name__})"
        return {"ok": False, "status": None, "error": redact_token(msg, token)}
    if r.status_code in (401, 403):
        return {"ok": False, "status": r.status_code, "error": TOKEN_REJECTED}
    if r.status_code >= 500:
        error = f"el servidor TRX respondió {r.status_code}"
        return {"ok": False, "status": r.status_code, "error": error}
    return {"ok": True, "status": r.status_code, "error": None}
