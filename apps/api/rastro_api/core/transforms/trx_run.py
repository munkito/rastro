"""Ejecución de un transform TRX: `POST <url>/run/<trx_name>` con XML (F6 · E4).

La función que se construye aquí hace de `spec.func`, como la de `remote_run.make_runner`: usa el
cliente del worker (protección SSRF, tope de 5 MiB), traduce los tipos con `trx_types` y valida
los resultados igual que los de un servidor `rastro-remote/1` (tipos entre los `outputs`,
valores y propiedades válidos, límite). Los `UIMessage` van al registro del job; un `FatalError`
o un mensaje de excepción TRX hace fallar el job. El token (opcional en TRX) solo va en la
cabecera `Authorization` y se tacha de todo lo que sale de aquí.
"""

import asyncio
from typing import Any
from urllib.parse import quote

import httpx

from rastro_api.core.transforms.http import BlockedAddress, ResponseTooLarge
from rastro_api.core.transforms.remote_run import (
    MAX_ERROR_CHARS,
    TOKEN_REJECTED,
    RemoteError,
    redact_token,
    validate_entity,
)
from rastro_api.core.transforms.trx_types import to_rastro, to_trx
from rastro_api.core.transforms.trx_xml import (
    FATAL,
    MAX_RESPONSE_BYTES,
    MESSAGE_LEVELS,
    TrxError,
    TrxServerError,
    parse_response,
)
from rastro_api.core.transforms.trx_xml import build_request as build_xml
from rastro_sdk import InEntity, OutEntity
from rastro_sdk.transform import TransformFunc

CONTENT_TYPE = "text/xml; charset=utf-8"
TOO_LARGE = "la respuesta del servidor TRX pasa de 5 MiB"


def trx_run_url(base_url: str, trx_name: str) -> str:
    return f"{base_url.rstrip('/')}/run/{quote(trx_name, safe='')}"


def request_body(entity: InEntity, settings: dict[str, Any], limit: int) -> bytes:
    """La petición TRX de una entidad de Rastro (tipo traducido; propiedades como campos)."""
    trx_type, extra = to_trx(entity.type_id)
    fields = {**{k: v for k, v in entity.properties.items() if v is not None}, **extra}
    return build_xml(
        trx_type=trx_type, value=entity.value, fields=fields, settings=settings, limit=limit
    )


async def _status_error(response: httpx.Response) -> str:
    if response.status_code in (401, 403):
        return TOKEN_REJECTED
    try:
        await asyncio.to_thread(parse_response, response.content)
    except TrxServerError as exc:
        return str(exc)
    except TrxError:
        pass
    return f"el servidor TRX respondió {response.status_code}"


def make_trx_runner(
    *,
    base_url: str,
    trx_name: str,
    token: str | None,
    ready: bool,
    outputs: tuple[str, ...],
    catalog: Any,
    token_error: str | None = None,
) -> TransformFunc:
    """`spec.func` de un transform TRX. `ready` es falso en la API (allí no se ejecuta)."""
    url = trx_run_url(base_url, trx_name)
    allowed = frozenset(outputs)

    async def run(entity: InEntity, ctx: Any) -> list[OutEntity]:
        if not ready or token_error:
            raise RemoteError(token_error or "el transform remoto solo se ejecuta en el worker")
        headers = {"Content-Type": CONTENT_TYPE, "Accept": "text/xml, application/xml"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        body = request_body(entity, dict(ctx.settings), ctx.limit)
        try:
            response = await ctx.http.post(url, content=body, headers=headers)
        except ResponseTooLarge:
            raise RemoteError(TOO_LARGE) from None
        except BlockedAddress:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            msg = f"no se pudo contactar con el servidor TRX ({type(exc).__name__})"
            raise RemoteError(redact_token(msg, token)) from None
        if len(response.content) > MAX_RESPONSE_BYTES:
            raise RemoteError(TOO_LARGE)
        if response.status_code >= 400:
            raise RemoteError(redact_token(await _status_error(response), token)[:MAX_ERROR_CHARS])
        if response.status_code != 200:
            raise RemoteError(f"respuesta inesperada del servidor TRX ({response.status_code})")
        try:
            # fuera del bucle de eventos: un XML grande no para a los demás jobs (F44)
            parsed = await asyncio.to_thread(parse_response, response.content)
        except TrxError as exc:
            raise RemoteError(redact_token(str(exc), token)[:MAX_ERROR_CHARS]) from None
        ctx.raw(response.content, url)
        for kind, text in parsed.messages:
            if kind == FATAL:
                raise RemoteError(redact_token(text, token)[:MAX_ERROR_CHARS])
        for kind, text in parsed.messages:
            ctx.log(MESSAGE_LEVELS.get(kind, "info"), redact_token(text, token))
        out: list[OutEntity] = []
        dropped: dict[str, int] = {}
        if parsed.dropped:
            dropped["entidad mal formada"] = parsed.dropped
        for e in parsed.entities:
            kind, extra = to_rastro(e.type, catalog)
            raw = {
                "type": kind,
                "value": e.value,
                "properties": {**e.fields, **extra},
                "link_label": e.link_label,
            }
            result, why = validate_entity(raw, allowed)
            if result is None:
                assert why is not None
                dropped[why] = dropped.get(why, 0) + 1
                continue
            out.append(result)
        for why, n in dropped.items():
            ctx.log("warning", redact_token(f"{n} resultado(s) descartado(s): {why}", token))
        if len(out) > ctx.limit:
            ctx.log("info", f"límite de {ctx.limit} resultados alcanzado ({len(out)} recibidos)")
        return out[: ctx.limit]

    return run
