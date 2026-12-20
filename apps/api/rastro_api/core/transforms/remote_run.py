"""Ejecución de un transform remoto: `POST /run/{id}` (docs/api/remotos.md).

La función que se construye aquí hace de `spec.func`: el worker la llama como a la de un
transform local, con su `ctx` (cliente con protección SSRF, límite, settings y registro). El
token va solo en la cabecera `Authorization` y se tacha de todo lo que sale de aquí (errores,
mensajes del registro). La respuesta se valida antes de convertirse en resultados.
"""

import asyncio
import hashlib
import hmac
import json
import uuid
from typing import Annotated, Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from rastro_api.core.graph.model import MAX_LABEL_CHARS, MAX_PROPERTIES, MAX_VALUE_CHARS
from rastro_api.core.transforms.http import BlockedAddress, ResponseTooLarge
from rastro_api.core.transforms.trx_xml import MAX_ENTITIES  # mismo tope que la vía TRX (F45)
from rastro_sdk import InEntity, OutEntity
from rastro_sdk.transform import TransformFunc

MAX_RESPONSE_BYTES = 5 * 1024 * 1024
MAX_ERROR_CHARS = 500
MAX_MESSAGES = 500
MAX_PROPERTIES_BYTES = 64 * 1024
TOKEN_REJECTED = "token del servidor remoto rechazado"  # noqa: S105 (mensaje, no secreto)
_CASE_KEY_LABEL = b"rastro-remote/1 case_id_hash"


class RemoteError(Exception):
    """Fallo del transform remoto. El texto (sin el token) es el error visible del job."""


def case_id_hash(master: bytes, case_id: uuid.UUID | str) -> str:
    """HMAC-SHA256 (hex) del id del caso con una clave derivada de la maestra: estable por caso,
    distinto del id y sin forma de volver a él sin la clave maestra."""
    key = hmac.new(master, _CASE_KEY_LABEL, hashlib.sha256).digest()
    return hmac.new(key, str(case_id).encode(), hashlib.sha256).hexdigest()


def run_url(base_url: str, transform_id: str) -> str:
    return f"{base_url.rstrip('/')}/run/{transform_id}"


def redact_token(text: str, token: str | None) -> str:
    return text.replace(token, "***") if token else text


class _Message(BaseModel):
    model_config = ConfigDict(extra="ignore")
    level: Literal["debug", "info", "warning", "error"] = "info"
    text: Annotated[str, Field(max_length=2000)]


class _Entity(BaseModel):
    model_config = ConfigDict(extra="ignore")
    type: Annotated[str, Field(min_length=1, max_length=200)]
    value: Annotated[str, Field(min_length=1, max_length=MAX_VALUE_CHARS)]
    properties: Annotated[dict[str, Any], Field(max_length=MAX_PROPERTIES)] = Field(
        default_factory=dict
    )
    link_label: Annotated[str, Field(max_length=MAX_LABEL_CHARS)] = ""


class _Response(BaseModel):
    model_config = ConfigDict(extra="ignore")
    entities: list[Any] = Field(default_factory=list)
    messages: list[Any] = Field(default_factory=list)


def _error_text(response: httpx.Response) -> str:
    if response.status_code == 401:
        return TOKEN_REJECTED
    try:
        data = json.loads(response.content)
    except (ValueError, RecursionError):
        data = None
    error = data.get("error") if isinstance(data, dict) else None
    if isinstance(error, str) and error.strip():
        return error.strip()
    return f"el servidor remoto respondió {response.status_code}"


def _validate_all(
    entities: list[Any], allowed: frozenset[str]
) -> tuple[list[OutEntity], dict[str, int]]:
    """Valida las entidades de la respuesta; cuenta las descartadas por motivo."""
    out: list[OutEntity] = []
    dropped: dict[str, int] = {}
    for raw in entities:
        result, why = validate_entity(raw, allowed)
        if result is None:
            assert why is not None
            dropped[why] = dropped.get(why, 0) + 1
            continue
        out.append(result)
    return out, dropped


def parse_response(body: bytes) -> _Response:
    if len(body) > MAX_RESPONSE_BYTES:
        raise RemoteError("la respuesta del servidor remoto pasa de 5 MiB")
    try:
        return _Response.model_validate(json.loads(body))
    except (ValueError, RecursionError, ValidationError):
        raise RemoteError("respuesta del servidor remoto no válida") from None


def validate_entity(raw: Any, outputs: frozenset[str]) -> tuple[OutEntity | None, str | None]:
    """(resultado, None) o (None, motivo por el que se descarta)."""
    try:
        e = _Entity.model_validate(raw)
    except ValidationError:
        return None, "entidad mal formada"
    if e.type not in outputs:
        return None, f"tipo {e.type[:80]!r} no declarado en outputs"
    size = len(json.dumps(e.properties, ensure_ascii=False, default=str).encode())
    if size > MAX_PROPERTIES_BYTES:
        return None, "propiedades demasiado grandes"
    return OutEntity(e.type, e.value, dict(e.properties), e.link_label), None


def make_runner(
    *,
    base_url: str,
    remote_id: str,
    token: str | None,
    case_hash: str | None,
    outputs: tuple[str, ...],
    token_error: str | None = None,
) -> TransformFunc:
    """`spec.func` de un transform remoto. Sin token (en la API) no se puede ejecutar."""
    url = run_url(base_url, remote_id)
    allowed = frozenset(outputs)

    async def run(entity: InEntity, ctx: Any) -> list[OutEntity]:
        if token is None or case_hash is None:
            raise RemoteError(token_error or "el transform remoto solo se ejecuta en el worker")
        body = {
            "entity": {
                "type": entity.type_id,
                "value": entity.value,
                "properties": entity.properties,
            },
            "settings": dict(ctx.settings),
            "limit": ctx.limit,
            "case_id_hash": case_hash,
        }
        try:
            response = await ctx.http.post(
                url, json=body, headers={"Authorization": f"Bearer {token}"}
            )
        except ResponseTooLarge:
            raise RemoteError("la respuesta del servidor remoto pasa de 5 MiB") from None
        except BlockedAddress:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            msg = f"no se pudo contactar con el servidor remoto ({type(exc).__name__})"
            raise RemoteError(redact_token(msg, token)) from None
        if len(response.content) > MAX_RESPONSE_BYTES:
            raise RemoteError("la respuesta del servidor remoto pasa de 5 MiB")
        if response.status_code >= 400:
            raise RemoteError(redact_token(_error_text(response), token)[:MAX_ERROR_CHARS])
        if response.status_code != 200:
            raise RemoteError(f"respuesta inesperada del servidor remoto ({response.status_code})")
        parsed = parse_response(response.content)
        ctx.raw(response.content, url)
        for raw in parsed.messages[:MAX_MESSAGES]:
            try:
                m = _Message.model_validate(raw)
            except ValidationError:
                continue
            ctx.log(m.level, redact_token(m.text, token))
        if len(parsed.entities) > MAX_ENTITIES:  # antes de validar una a una (F45)
            ctx.log(
                "warning", f"{len(parsed.entities) - MAX_ENTITIES} entidad(es) por encima del tope"
            )
        out, dropped = await asyncio.to_thread(
            _validate_all, parsed.entities[:MAX_ENTITIES], allowed
        )
        for why, n in dropped.items():
            ctx.log("warning", redact_token(f"{n} resultado(s) descartado(s): {why}", token))
        if len(out) > ctx.limit:
            ctx.log("info", f"límite de {ctx.limit} resultados alcanzado ({len(out)} recibidos)")
        return out[: ctx.limit]

    return run
