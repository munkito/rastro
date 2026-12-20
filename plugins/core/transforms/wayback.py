"""URL históricas de un dominio según el servidor CDX del Internet Archive (Wayback Machine).

Condiciones (docs/fuentes.md): sin clave ni límite publicado; uso respetuoso (20/min). Con
`output=json` la primera fila es la cabecera con los nombres de `fl`.
"""

import json
import re
from typing import Any

from rastro_sdk import transform

from ._common import SourceError, clean_name, dedupe

URL = "https://web.archive.org/cdx/search/cdx"
FIELDS = "original,timestamp,statuscode,mimetype"
DOMAIN_RE = re.compile(r"^[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?(\.[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?)+$")
MAX_URL = 2048  # el grafo rechaza valores más largos; una sola fila así no debe tumbar el lote
URL_RE = re.compile(r"^(?:https?|ftp)://[^\s/?#]+(?:[/?#]\S*)?$")


def _date(timestamp: str) -> str:
    """AAAAMMDDhhmmss (o prefijo) a AAAA-MM-DD; vacío si no es una fecha."""
    if len(timestamp) < 8 or not timestamp[:8].isdigit():
        return ""
    return f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"


async def _fetch(ctx: Any, params: dict[str, str]) -> Any:
    """El CDX responde con cuerpo vacío (no `[]`) cuando no hay capturas."""
    resp = await ctx.http.get(URL, params=params)
    ctx.raw(resp.content, str(resp.url))
    if resp.status_code != 200:
        raise SourceError(f"web.archive.org respondió {resp.status_code}")
    if not resp.content.strip():
        return []
    try:
        return json.loads(resp.content)
    except ValueError:
        raise SourceError("web.archive.org no devolvió JSON válido") from None


@transform(
    id="core.wayback.domain_to_urls",
    active=False,
    personal_data=False,
    input="rastro.Domain",
    outputs=["rastro.URL"],
    version="1.0.0",
    source="Wayback Machine (Internet Archive)",
    display_name="URL archivadas (Wayback Machine)",
    description="Direcciones del dominio que el Internet Archive guardó alguna vez.",
    rate_limit="20/m",
    cache_ttl=604800,
)
async def domain_to_urls(entity: Any, ctx: Any) -> list[Any]:
    domain = clean_name(entity.value)
    if not DOMAIN_RE.match(domain):
        raise SourceError(f"{entity.value!r} no es un dominio")
    rows = await _fetch(
        ctx,
        {
            "url": f"{domain}/*",
            "output": "json",
            "fl": FIELDS,
            "collapse": "urlkey",
            "limit": str(ctx.limit),
        },
    )
    if not isinstance(rows, list) or not rows:
        ctx.log("info", f"El Internet Archive no tiene URL de {domain}")
        return []
    found: list[list[str]] = []
    skipped = 0
    for row in rows:
        if not isinstance(row, list) or len(row) < 4 or row[0] == "original":
            continue  # cabecera o fila rota
        original = str(row[0]).strip()
        if len(original) > MAX_URL:
            skipped += 1
        elif URL_RE.match(original):
            found.append([original, *[str(c) for c in row[1:4]]])
    if skipped:
        ctx.log("warning", f"{skipped} URL archivadas demasiado largas (> {MAX_URL}); se omiten")
    out = []
    for original, ts, status, mime in dedupe(found, key=lambda r: r[0]):
        props = {
            "first_seen": _date(ts),
            "status_code": status if status.isdigit() else "",
            "mime_type": mime if mime not in ("", "-", "warc/revisit") else "",
        }
        out.append(
            ctx.entity(
                "rastro.URL",
                original,
                link_label="archivada",
                properties={k: v for k, v in props.items() if v},
            )
        )
    return out[: ctx.limit]
