"""Ficha de una página web (activo: contacta con el sitio del objetivo).

Pide la página principal respetando `robots.txt` y enriquece la entidad con cabeceras y metadatos;
los enlaces a otros sitios salen como dominios. Detalle de las reglas en `_web.py`.
"""

import hashlib
from typing import Any
from urllib.parse import urljoin, urlsplit

from rastro_sdk import transform

from ._common import dedupe
from ._web import (
    MAX_FAVICON_BYTES,
    Page,
    absolute_links,
    fetch_page,
    link_host,
    robots_allows,
    same_site,
)

PROPS = {"server": "server", "powered_by": "x-powered-by", "content_type": "content-type"}


async def favicon_sha256(ctx: Any, page: Page) -> str | None:
    """SHA-256 del icono (`<link rel=icon>` o /favicon.ico del mismo sitio), o None si falla."""
    host = urlsplit(page.final_url).netloc
    candidates = []
    if page.icon:
        candidates.append(urljoin(page.final_url, page.icon))
    candidates.append(urljoin(page.final_url, "/favicon.ico"))
    for url in dedupe(candidates):
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or parts.netloc != host:
            continue
        cap = (
            {"read_at_most": MAX_FAVICON_BYTES}
            if getattr(ctx.http, "supports_read_cap", False)
            else {}
        )
        try:
            if not await robots_allows(ctx, url, page.robots):
                continue
            resp = await ctx.http.get(url, follow_redirects=False, **cap)
        except Exception as exc:
            ctx.log("info", f"favicon omitido ({type(exc).__name__})")
            continue
        if resp.status_code == 200 and 0 < len(resp.content) <= MAX_FAVICON_BYTES:
            ctx.raw(resp.content, str(resp.url))
            return hashlib.sha256(resp.content).hexdigest()
    return None


@transform(
    id="core.web.page",
    input=["rastro.URL", "rastro.Website"],
    outputs=["rastro.URL", "rastro.Website", "rastro.Domain"],
    version="1.0.0",
    source="Web del objetivo",
    display_name="Ficha de la página web",
    description="Título, cabeceras, tecnología declarada, icono y enlaces a otros sitios.",
    timeout=60,
    cache_ttl=86400,
    rate_limit="1/s",
    personal_data=False,
    active=True,
)
async def page(entity: Any, ctx: Any) -> list[Any]:
    pg = await fetch_page(entity, ctx)
    props: dict[str, Any] = {"status_code": pg.status_code, "final_url": pg.final_url}
    for name, header in PROPS.items():
        if pg.headers.get(header):
            props[name] = pg.headers[header][:300]
    if pg.title:
        props["title"] = pg.title
    if pg.generator:
        props["generator"] = pg.generator
    icon = await favicon_sha256(ctx, pg)
    if icon:
        props["favicon_sha256"] = icon
    out = [ctx.entity(entity.type_id, entity.value, properties=props)]
    own = link_host(pg.final_url) or ""
    hosts = dedupe([h for h in map(link_host, absolute_links(pg)) if h and not same_site(h, own)])
    if len(hosts) > ctx.limit:
        ctx.log("info", f"{len(hosts)} sitios enlazados; se muestran {ctx.limit}")
    out += [ctx.entity("rastro.Domain", h, link_label="enlaza a") for h in hosts[: ctx.limit]]
    return out
