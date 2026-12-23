"""Tecnologías de un dominio según la Domain API de BuiltWith (clave del usuario, de pago).

Pasivo: pregunta a BuiltWith, no al sitio. Una petición (`/v27/api.json`, 1 crédito por
búsqueda) con la clave en la cabecera `Authorization: API <clave>` (nunca en la URL), y con
`NOPII`, `NOMETA` y `NOATTR` para no traer nombres, correos ni metadatos de la empresa. La Free
API (`free1`) solo da recuentos por grupo, sin nombres de tecnologías: no sirve para esto.

Sin verificar en real (no hay clave): los códigos de error de una clave mala o sin créditos.
"""

import json
import re
from typing import Any

from rastro_sdk import transform
from rastro_sdk.errors import QuotaExhausted

from ._common import PACKAGE, SourceError

URL = "https://api.builtwith.com/v27/api.json"
SRC = "BuiltWith"
SOURCE_ID = "builtwith"
MAX_RESULTS = 50
MAX_PATHS = 100
MAX_TECHS_SEEN = 5_000
MAX_NAME = 128
MAX_CATEGORIES = 10
HOST_RE = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
DISCLAIMER = (
    "BuiltWith es un servicio de pago: cada consulta gasta un crédito de tu cuenta (la Free API "
    "no da nombres de tecnologías). El dominio consultado sale hacia BuiltWith (Australia). Sus "
    "términos prohíben revender los datos o rehacer su base de datos. Se pide sin datos "
    "personales (NOPII) ni metadatos de la empresa."
)
ERRORS = {
    401: "clave de BuiltWith rechazada",
    403: "clave de BuiltWith rechazada o sin permiso para la Domain API",
}
QUOTA = (402, 429)


def _domain(value: str) -> str:
    domain = value.strip().rstrip(".").lower().removeprefix("www.")
    if not HOST_RE.match(domain):
        raise SourceError(f"{value[:100]!r} no es un dominio")
    return domain


def _retry_after(resp: Any) -> float | None:
    try:
        seconds = float(str(resp.headers.get("retry-after", "")).strip())
    except ValueError:
        return None
    return min(seconds, 86400.0) if seconds > 0 else None


def _decode(resp: Any) -> dict[str, Any]:
    try:
        data = json.loads(resp.content)
    except (ValueError, RecursionError):
        raise SourceError("BuiltWith no devolvió JSON válido") from None
    if not isinstance(data, dict):
        raise SourceError("BuiltWith devolvió una respuesta inesperada")
    return data


def _api_error(data: dict[str, Any]) -> None:
    """`Errors` de BuiltWith: no se repite su texto (podría llevar la clave), solo el código."""
    errors = data.get("Errors")
    if not isinstance(errors, list) or not errors:
        return
    first = errors[0] if isinstance(errors[0], dict) else {}
    code = first.get("Code")
    shown = code if isinstance(code, int) and not isinstance(code, bool) else "desconocido"
    raise SourceError(f"BuiltWith devolvió un error (código {shown})")


def _text(value: Any, limit: int = MAX_NAME) -> str:
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def _confidence(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if not 0 <= value <= 1:
        return None
    return round(value * 100)


def _categories(tech: dict[str, Any]) -> list[str]:
    out: list[str] = []
    raw = tech.get("Categories")
    for item in [tech.get("Tag"), *(raw if isinstance(raw, list) else [])]:
        name = _text(item, 80)
        if name and name not in out and len(out) < MAX_CATEGORIES:
            out.append(name)
    return out


def _technologies(data: dict[str, Any]) -> list[dict[str, Any]]:
    results = data.get("Results")
    first = results[0] if isinstance(results, list) and results else None
    result = first.get("Result") if isinstance(first, dict) else None
    paths = result.get("Paths") if isinstance(result, dict) else None
    out: dict[str, dict[str, Any]] = {}
    seen = 0
    for path in paths[:MAX_PATHS] if isinstance(paths, list) else []:
        techs = path.get("Technologies") if isinstance(path, dict) else None
        for tech in techs if isinstance(techs, list) else []:
            seen += 1
            if seen > MAX_TECHS_SEEN:
                return list(out.values())
            name = _text(tech.get("Name")) if isinstance(tech, dict) else ""
            if not name or name.casefold() in out:
                continue
            props: dict[str, Any] = {"name": name}
            if cats := _categories(tech):
                props["categories"] = cats
            if (conf := _confidence(tech.get("confidence"))) is not None:
                props["confidence"] = conf
            out[name.casefold()] = props
    return list(out.values())


@transform(
    id="webtech.builtwith.domain",
    active=False,
    input=["rastro.Domain", "rastro.Website"],
    outputs=["rastro.Technology"],
    version="1.0.0",
    display_name="Tecnologías del dominio (BuiltWith)",
    description=(
        "Tecnologías que BuiltWith ha visto en el dominio raíz (Domain API v27; 1 crédito por "
        "consulta), sin datos personales. Como mucho 50. Respuestas de error sin verificar en "
        "real."
    ),
    source=SRC,
    source_id=SOURCE_ID,
    requires_api_key=SOURCE_ID,
    disclaimer=DISCLAIMER,
    rate_limit="1/s",
    cache_ttl=7 * 86400,
    personal_data=False,
    transform_set="webtech.builtwith",
)
async def domain(entity: Any, ctx: Any) -> list[Any]:
    key = str(ctx.api_key or "").strip()  # una clave en blanco es como no tenerla
    if not key:
        raise SourceError("falta la clave de BuiltWith: añádela en los ajustes de credenciales")
    lookup = _domain(str(entity.value))
    params = {"LOOKUP": lookup, "NOPII": "yes", "NOMETA": "yes", "NOATTR": "yes", "HIDEDL": "yes"}
    resp = await ctx.http.get(
        URL,
        params=params,
        headers={"Authorization": f"API {key}", "Accept": "application/json"},
    )
    raw_url = f"{URL}?LOOKUP={lookup}&NOPII=yes&NOMETA=yes&NOATTR=yes&HIDEDL=yes"
    ctx.raw(resp.content, raw_url)
    code = resp.status_code
    if code in QUOTA:
        raise QuotaExhausted(f"{PACKAGE}.{SOURCE_ID}", _retry_after(resp))
    if code in ERRORS:
        raise SourceError(ERRORS[code])
    if code == 404:
        ctx.log("info", f"BuiltWith no tiene datos de {lookup}")
        return []
    if code != 200:
        raise SourceError(f"BuiltWith respondió {code}")
    data = _decode(resp)
    _api_error(data)
    techs = _technologies(data)
    if not techs:
        ctx.log("info", f"BuiltWith no tiene tecnologías de {lookup}")
    limit = min(MAX_RESULTS, ctx.limit)
    return [
        ctx.entity("rastro.Technology", t["name"], link_label="usa (BuiltWith)", properties=t)
        for t in techs[:limit]
    ]
