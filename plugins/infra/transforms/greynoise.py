"""Reputación de una IP según GreyNoise Community, sin clave.

Sin clave solo sirve para probar: unas pocas consultas al día (la documentación dice 10). Un 404
no es un error: la IP no se ha observado escaneando Internet ni está en el conjunto RIOT.
"""

import ipaddress
from typing import Any

from rastro_sdk import transform

from ._common import SourceError, decode_json, fetch, optional_key, seconds_to_utc_midnight

URL = "https://api.greynoise.io/v3/community/{ip}"
DISCLAIMER = (
    "Sin clave, GreyNoise Community permite unas pocas consultas al día (se cuentan 10): solo "
    "sirve para probar. Con la clave (opcional, del asistente de credenciales) se usa su cupo; la "
    "consulta sale a GreyNoise en cualquier caso."
)
CLASSES = {"benign", "malicious", "unknown", "suspicious"}


def _text(value: Any, limit: int = 100) -> str | None:
    return value.strip()[:limit] if isinstance(value, str) and value.strip() else None


@transform(
    id="infra.greynoise.ip",
    active=False,
    input="rastro.IPv4Address",
    outputs=["rastro.IPv4Address"],
    version="1.0.0",
    display_name="Reputación de la IP (GreyNoise)",
    description=(
        "Si la IP escanea Internet (noise), si es un servicio conocido (riot), su clasificación, "
        "nombre y última vez vista. Sin clave: unas pocas consultas al día."
    ),
    source="GreyNoise Community",
    source_id="greynoise",
    optional_api_key="greynoise",
    rate_limit="1/s",
    cache_ttl=86400,
    disclaimer=DISCLAIMER,
    transform_set="infra.greynoise",
)
async def ip(entity: Any, ctx: Any) -> list[Any]:
    try:
        addr = ipaddress.IPv4Address(entity.value.strip())
    except ValueError:
        raise SourceError(f"{entity.value!r} no es una IPv4") from None
    key_headers = optional_key(ctx, "key")
    resp = await fetch(
        ctx,
        URL.format(ip=addr),
        source="greynoise",
        headers={"Accept": "application/json", **key_headers},
        key_name="GreyNoise" if key_headers else None,
        quota_codes=(402, 429),
        body_hint=lambda _resp: seconds_to_utc_midnight(),  # cuota diaria: hasta el fin del día UTC
    )
    if resp.status_code == 401:
        raise SourceError("GreyNoise rechazó la consulta anónima (401)")
    if resp.status_code not in (200, 404):
        raise SourceError(f"api.greynoise.io respondió {resp.status_code}")
    if resp.status_code == 404:
        try:
            data = decode_json(resp, URL)
        except SourceError:
            data = {}
    else:
        data = decode_json(resp, URL)
    if not isinstance(data, dict):
        raise SourceError("GreyNoise devolvió una respuesta inesperada")
    props: dict[str, Any] = {
        "noise": data.get("noise") is True,
        "riot": data.get("riot") is True,
    }
    classification = _text(data.get("classification"))
    if classification in CLASSES:
        props["classification"] = classification
    for key in ("name", "last_seen"):
        if value := _text(data.get(key)):
            props[key] = value
    return [ctx.entity("rastro.IPv4Address", str(addr), properties=props)]
