"""URLhaus (abuse.ch): URL maliciosas de un host y familias de malware de una URL.

Cada transform hace una única petición POST de consulta (`/v1/host/` o `/v1/url/`); nunca se
envía ninguna URL a URLhaus. Necesita la clave `Auth-Key` de auth.abuse.ch.
"""

from typing import Any

from rastro_sdk import transform

from ._abusech import COMMON, SOURCE, call, status_of
from ._common import (
    IP_TYPES,
    SourceError,
    cap,
    classify,
    compact,
    dedupe,
    dict_rows,
    is_url,
    number,
    text,
    text_list,
)

HOST_URL = "https://urlhaus-api.abuse.ch/v1/host/"
URL_URL = "https://urlhaus-api.abuse.ch/v1/url/"
SET = "threatintel.urlhaus"
BLACKLISTS = ("spamhaus_dbl", "surbl")


def _blacklists(data: dict[str, Any]) -> list[str]:
    """Listas negras (Spamhaus DBL, SURBL) en las que consta; «not listed» no se guarda."""
    lists = data.get("blacklists")
    if not isinstance(lists, dict):
        return []
    out = []
    for name in BLACKLISTS:
        state = text(lists.get(name), 64)
        if state and state != "not listed":
            out.append(f"{name}: {state}")
    return out


def _count(value: Any) -> int | None:
    """`url_count` llega como texto («12»); también se acepta un entero."""
    if isinstance(value, str) and value.isdigit() and len(value) <= 9:
        return int(value)
    return number(value)


def _reference(value: Any) -> str | None:
    ref = text(value, 300)
    return ref if ref and ref.startswith("https://urlhaus.abuse.ch/") else None


@transform(
    id="threatintel.urlhaus.host",
    input=["rastro.Domain", *IP_TYPES],
    outputs=["rastro.URL", "rastro.Domain", *IP_TYPES],
    display_name="URL maliciosas del host (URLhaus)",
    description=(
        "URL de distribución de malware que URLhaus conoce en el dominio o la IP, con estado, "
        "fecha y amenaza. Una petición; necesita la clave de abuse.ch (solo sin ánimo de lucro)."
    ),
    transform_set=SET,
    **COMMON,
)
async def urlhaus_host(entity: Any, ctx: Any) -> list[Any]:
    kind, host = classify(entity)
    if kind not in ("domain", "ip"):
        raise SourceError(
            "URLhaus consulta un dominio o una IP; para una URL usa el otro transform"
        )
    data = await call(ctx, HOST_URL, form={"host": host})
    status = status_of(data)
    if status != "ok":
        ctx.log("info", f"URLhaus no conoce {host}")
        return []
    props = compact(
        {
            "urlhaus_url_count": _count(data.get("url_count")),
            "urlhaus_blacklists": _blacklists(data),
        }
    )
    out: list[Any] = [ctx.entity(entity.type_id, entity.value, properties=props)] if props else []
    rows = []
    for r in dict_rows(data.get("urls")):
        if is_url(r.get("url")):
            rows.append(r)
    for r in dedupe(rows, key=lambda r: r["url"]):
        out.append(
            ctx.entity(
                "rastro.URL",
                r["url"],
                link_label="URL maliciosa (URLhaus)",
                properties=compact(
                    {
                        "urlhaus_status": text(r.get("url_status"), 32),
                        "urlhaus_date_added": text(r.get("date_added"), 32),
                        "urlhaus_threat": text(r.get("threat"), 64),
                        "urlhaus_tags": text_list(r.get("tags")),
                        "urlhaus_reference": _reference(r.get("urlhaus_reference")),
                    }
                ),
            )
        )
    if len(out) > cap(ctx):
        ctx.log("info", f"{len(out)} resultados; se muestran {cap(ctx)}")
    return out[: cap(ctx)]


@transform(
    id="threatintel.urlhaus.url",
    input="rastro.URL",
    outputs=["rastro.URL", "rastro.Malware"],
    display_name="Familias de malware de la URL (URLhaus)",
    description=(
        "Estado y amenaza de una URL en URLhaus y las familias de malware (firmas) de los ficheros "
        "que sirve. Una petición; necesita la clave de abuse.ch (solo sin ánimo de lucro)."
    ),
    transform_set=SET,
    **COMMON,
)
async def urlhaus_url(entity: Any, ctx: Any) -> list[Any]:
    kind, url = classify(entity)
    if kind != "url":
        raise SourceError("URLhaus necesita una URL")
    data = await call(ctx, URL_URL, form={"url": url})
    status = status_of(data)
    if status != "ok":
        ctx.log("info", "URLhaus no conoce la URL")
        return []
    props = compact(
        {
            "urlhaus_status": text(data.get("url_status"), 32),
            "urlhaus_date_added": text(data.get("date_added"), 32),
            "urlhaus_threat": text(data.get("threat"), 64),
            "urlhaus_tags": text_list(data.get("tags")),
            "urlhaus_blacklists": _blacklists(data),
            "urlhaus_reference": _reference(data.get("urlhaus_reference")),
        }
    )
    out: list[Any] = [ctx.entity(entity.type_id, entity.value, properties=props)]
    families = [text(p.get("signature"), 128) for p in dict_rows(data.get("payloads"))]
    for fam in dedupe([f for f in families if f], key=str.lower):
        out.append(
            ctx.entity(
                "rastro.Malware",
                fam,
                link_label="familia (URLhaus)",
                properties={"name": fam},
            )
        )
    if len(out) > cap(ctx):
        ctx.log("info", f"{len(out)} resultados; se muestran {cap(ctx)}")
    return out[: cap(ctx)]


__all__ = ["SOURCE", "urlhaus_host", "urlhaus_url"]
