"""Tecnologías de un sitio web con las huellas abiertas de Wappalyzer (F6b-2 D5).

Activo: pide la portada del propio sitio (con su `robots.txt`) y la compara en local con las
huellas de `enthec/webappanalyzer` (GPL-3.0), que se descargan como conjunto de datos
(`webtech.fingerprints`) y no están en el repositorio. Sin JavaScript: lo que Wappalyzer solo ve
ejecutando la página (`js`, `dom`) no se detecta.
"""

import asyncio
from typing import Any

from rastro_sdk import transform

from ._fetch import fetch_page
from ._fingerprints import DATASETS, load
from ._match import detect

MAX_RESULTS = 50


def _value(name: str, version: str) -> str:
    return f"{name} {version}" if version else name


@transform(
    id="webtech.wappalyzer.website",
    active=True,
    input=["rastro.Website", "rastro.Domain", "rastro.URL"],
    outputs=["rastro.Technology"],
    version="1.0.0",
    display_name="Tecnologías del sitio (huellas de Wappalyzer)",
    description=(
        "Pide la portada del sitio (respeta robots.txt; deja rastro en el objetivo) y la compara "
        "con las huellas abiertas de enthec/webappanalyzer (GPL-3.0): cabeceras, cookies, meta, "
        "HTML, script src y URL. Sin JavaScript. Como mucho 50 tecnologías."
    ),
    source="Wappalyzer (huellas abiertas de enthec/webappanalyzer)",
    source_id="wappalyzer",
    timeout=60,
    cache_ttl=86400,
    rate_limit="1/s",
    personal_data=False,
    transform_set="webtech.wappalyzer",
    datasets=list(DATASETS),
)
async def website(entity: Any, ctx: Any) -> list[Any]:
    fps = await load(ctx)  # antes de la red: sin huellas no se contacta con el sitio
    if fps.stale:
        when = fps.generation_at.isoformat()[:10]
        ctx.log("warning", f"las huellas están desactualizadas (datos del {when})")
    if fps.missing:
        ctx.log("warning", "faltan las huellas de las tecnologías de r a z (aún sin descargar)")
    page = await fetch_page(entity, ctx)
    if page.status_code >= 400:
        ctx.log("info", f"la página respondió {page.status_code}; se compara igualmente")
    # CPU sobre una página hostil: fuera del bucle de eventos del worker (escaneo de F6b-2, F2)
    result = await asyncio.to_thread(detect, fps.techs, page)
    if result.timed_out:
        ctx.log("warning", "se agotó el plazo de comparación; el resultado puede estar incompleto")
    ranked = sorted(result.found.values(), key=lambda d: (-d.confidence, d.name.casefold()))
    limit = min(MAX_RESULTS, ctx.limit)
    if len(ranked) > limit:
        ctx.log("info", f"{len(ranked)} tecnologías; se devuelven las {limit} más seguras")
    out = []
    for det in ranked[:limit]:
        props: dict[str, Any] = {"name": det.name, "confidence": det.confidence}
        if det.version:
            props["version"] = det.version
        cats = [fps.categories[c] for c in det.categories if c in fps.categories]
        if cats:
            props["categories"] = cats
        if det.website:
            props["website"] = det.website
        out.append(
            ctx.entity(
                "rastro.Technology",
                _value(det.name, det.version),
                link_label="usa",
                properties=props,
            )
        )
    return out
