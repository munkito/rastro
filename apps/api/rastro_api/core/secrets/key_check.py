"""Comprobar si una clave de API vale con el `key_check` del manifiesto (F6b-2, ADR 0016).

La petición sale del API por `SafeClient` (anti-SSRF, IP fijada, solo https), sin reintentos,
sin seguir redirecciones, con 10 s de tiempo y 64 KiB de cuerpo como mucho. El resultado es uno de:

- `valid`: código de `ok` y sin `json_error`;
- `rejected`: código de `rejected`, o `json_error` presente con 2xx;
- `quota`: 429 (la clave puede valer, pero no hay cuota para comprobarlo);
- `unreachable`: red caída, tiempo agotado, IP bloqueada o 5xx;
- `unknown`: cualquier otra cosa (incluidas las 3xx).

La clave nunca aparece en el resultado ni en los mensajes de error.
"""

import asyncio
import base64
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx

from rastro_api.core.transforms.http import SafeClient
from rastro_api.core.transforms.http_ssrf import Resolver
from rastro_sdk.verify_keys import url_problem

Result = Literal["valid", "rejected", "quota", "unreachable", "unknown"]
RESULTS: tuple[Result, ...] = ("valid", "rejected", "quota", "unreachable", "unknown")
TIMEOUT_S = 10.0
# Plazo total de la comprobación (escaneo F6b-3, F2): TIMEOUT_S es por operación de socket, y una
# fuente que gotea un byte cada 9 s retendría la petición y su conexión a la BD días.
TOTAL_S = 20.0
MAX_BODY = 64 * 1024
MAX_KEY = 4096  # el mismo tope que al guardar una clave (MAX_SECRET)


class KeyCheckError(ValueError):
    """El `key_check` o la clave no valen: no se hace ninguna petición."""


@dataclass(frozen=True)
class KeyCheck:
    url: str
    auth_in: str
    auth_name: str | None = None
    prefix: str = ""
    username: str | None = None
    method: str = "GET"
    params: Mapping[str, str] = field(default_factory=dict)
    headers: Mapping[str, str] = field(default_factory=dict)
    form: Mapping[str, str] | None = None
    json_body: Mapping[str, Any] | None = None
    ok: tuple[int, ...] = (200,)
    rejected: tuple[int, ...] = (401, 403)
    json_error: tuple[str, Any] | None = None
    cost: str = "none"


def parse_key_check(raw: Mapping[str, Any]) -> KeyCheck:
    """El `key_check` del manifiesto, ya validado por el esquema; se repiten las reglas de URL."""
    url = str(raw.get("url", ""))
    if (why := url_problem(url)) is not None:
        raise KeyCheckError(f"key_check.url: {why}")
    auth = raw.get("auth") or {}
    where = str(auth.get("in", ""))
    if where not in {"header", "query", "basic", "basic_pair", "bearer"}:
        raise KeyCheckError("key_check.auth.in no válido")
    if where in {"header", "query"} and not auth.get("name"):
        raise KeyCheckError("key_check.auth.name obligatorio")
    err = raw.get("json_error")
    return KeyCheck(
        url=url,
        auth_in=where,
        auth_name=auth.get("name"),
        prefix=str(auth.get("prefix", "")),
        username=auth.get("username"),
        method=str(raw.get("method", "GET")),
        params={str(k): str(v) for k, v in (raw.get("params") or {}).items()},
        headers={str(k): str(v) for k, v in (raw.get("headers") or {}).items()},
        form=raw.get("form"),
        json_body=raw.get("json"),
        ok=tuple(raw.get("ok") or (200,)),
        rejected=tuple(raw.get("rejected") or (401, 403)),
        json_error=(str(err["path"]), err["value"]) if err else None,
        cost=str(raw.get("cost", "none")),
    )


def _valid_secret(secret: str) -> None:
    if not secret or len(secret) > MAX_KEY or not secret.isascii() or not secret.isprintable():
        raise KeyCheckError("la clave está vacía o tiene caracteres no válidos")
    if any(c.isspace() for c in secret):
        raise KeyCheckError("la clave no puede llevar espacios")


def _request_parts(check: KeyCheck, secret: str) -> tuple[dict[str, str], dict[str, str]]:
    headers = dict(check.headers)
    params = dict(check.params)
    if check.auth_in == "header":
        headers[str(check.auth_name)] = f"{check.prefix}{secret}"
    elif check.auth_in == "query":
        params[str(check.auth_name)] = secret
    elif check.auth_in == "bearer":
        headers["Authorization"] = f"Bearer {secret}"
    elif check.auth_in == "basic_pair":  # la clave ya es «usuario:contraseña» (F6b-3)
        user, sep, pw = secret.partition(":")
        if not sep or not user or not pw:
            raise KeyCheckError("la clave debe tener la forma id_de_cuenta:clave")
        token = base64.b64encode(f"{user}:{pw}".encode()).decode()
        headers["Authorization"] = f"Basic {token}"
    else:
        user, pw = (check.username, secret) if check.username else (secret, "")
        token = base64.b64encode(f"{user}:{pw}".encode()).decode()
        headers["Authorization"] = f"Basic {token}"
    return headers, params


def _json_path(body: bytes, path: str) -> Any:
    try:
        node: Any = json.loads(body)
    except (ValueError, RecursionError):
        return None
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def classify(check: KeyCheck, status: int, body: bytes) -> Result:
    if status in check.rejected:
        return "rejected"
    if status == 429:
        return "quota"
    if status in check.ok:
        if check.json_error is not None:
            path, value = check.json_error
            if _json_path(body, path) == value:
                return "rejected"
        return "valid"
    if status >= 500:
        return "unreachable"
    return "unknown"


async def check_key(check: KeyCheck, secret: str, *, resolver: Resolver | None = None) -> Result:
    """Hace la petición de `check` con `secret` y la clasifica. Nunca lanza por la red."""
    _valid_secret(secret)
    headers, params = _request_parts(check, secret)
    client = SafeClient(
        timeout=TIMEOUT_S,
        retries=0,
        max_redirects=0,
        max_bytes=MAX_BODY,
        https_only=True,
        resolver=resolver,
    )
    try:
        async with asyncio.timeout(TOTAL_S), client:
            url = str(httpx.URL(check.url).copy_merge_params(params))  # conserva la query de la URL
            if check.method == "POST":
                resp = await client.post(
                    url, data=check.form, json=check.json_body, headers=headers
                )
            elif check.method == "HEAD":  # GeoLite2 (F6b-3): válida = 302 a su almacén
                resp = await client.head(url, headers=headers, follow_redirects=False)
            else:
                resp = await client.get(
                    url, headers=headers, follow_redirects=False, read_at_most=MAX_BODY
                )
    except (
        Exception
    ):  # sin respuesta de la fuente (red, SSRF, plazo o fallo del cliente): nunca el mensaje
        return "unreachable"
    return classify(check, resp.status_code, resp.content[:MAX_BODY])
