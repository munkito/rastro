"""urlscan.io: búsqueda de escaneos que ya existen (nunca se envía un escaneo).

Una única petición GET a `/api/v1/search/`. No hay ninguna llamada a `/api/v1/scan/`: un escaneo
público lo ve todo el mundo y delataría el interés de la investigación. La clave va en la
cabecera `API-Key`.
"""

import re
from typing import Any

from rastro_sdk import transform

from ._common import (
    IP_TYPES,
    SourceError,
    cap,
    classify,
    compact,
    dedupe,
    dict_rows,
    ip_text,
    ip_type,
    is_url,
    request,
    require_key,
    text,
)

SOURCE = "urlscan"
LABEL = "urlscan.io"
SEARCH = "https://urlscan.io/api/v1/search/"
RESULT = "https://urlscan.io/result/{}/"
DISCLAIMER = (
    "urlscan.io: la clave gratuita puede ser solo para uso no comercial, y los escaneos públicos "
    "los ve todo el mundo. Este transform solo BUSCA escaneos ya hechos; nunca envía uno. Cada "
    "búsqueda sale a urlscan.io con tu clave y puede quedar registrada. Eres responsable de "
    "cumplir sus términos."
)
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
MAX_IPS = 10


def _query(klass: str, value: str) -> str:
    # El valor ya está validado (dominio o IP); las comillas fijan la búsqueda exacta.
    return f'domain:"{value}"' if klass == "domain" else f'ip:"{value}"'


@transform(
    id="threatintel.urlscan.search",
    input=["rastro.Domain", *IP_TYPES],
    outputs=["rastro.URL", *IP_TYPES],
    display_name="Escaneos existentes (urlscan.io)",
    description=(
        "URL que urlscan.io ya escaneó en el dominio o la IP y las IP que las sirvieron (hasta "
        "50). "
        "Solo busca: nunca envía un escaneo. Una petición; necesita la clave de urlscan.io."
    ),
    version="1.0.0",
    active=False,
    source=LABEL,
    source_id=SOURCE,
    rate_limit="1/s",
    cache_ttl=86400,
    personal_data=False,
    requires_api_key=SOURCE,
    disclaimer=DISCLAIMER,
    transform_set="threatintel.urlscan",
)
async def urlscan_search(entity: Any, ctx: Any) -> list[Any]:
    klass, value = classify(entity)
    if klass not in ("domain", "ip"):
        raise SourceError("urlscan.io busca por dominio o por IP")
    data = await request(
        ctx,
        "GET",
        SEARCH,
        source=SOURCE,
        label=LABEL,
        headers={"API-Key": require_key(ctx, LABEL), "Accept": "application/json"},
        params={"q": _query(klass, value), "size": "50"},
        raw_url=f"{SEARCH}?q={_query(klass, value)}",
    )
    assert data is not None  # sin `missing_ok`, un 404 ya es un error
    urls: list[Any] = []
    ips: list[str] = []
    for r in dict_rows(data.get("results")):
        task = r.get("task") if isinstance(r.get("task"), dict) else {}
        page = r.get("page") if isinstance(r.get("page"), dict) else {}
        url = task.get("url")
        if is_url(url):
            uid = r.get("_id")
            props = compact(
                {
                    "urlscan_time": text(task.get("time"), 40),
                    "urlscan_country": text(page.get("country"), 8),
                    "urlscan_server": text(page.get("server"), 128),
                    "urlscan_result": RESULT.format(uid)
                    if isinstance(uid, str) and _UUID.match(uid)
                    else None,
                }
            )
            urls.append(
                ctx.entity("rastro.URL", url, link_label="escaneada (urlscan)", properties=props)
            )
        ip = _page_ip(page.get("ip"))
        if ip and ip != value:
            ips.append(ip)
    ips = dedupe(ips)[:MAX_IPS]
    room = max(cap(ctx) - len(ips), 0)
    urls = dedupe(urls, key=lambda e: e.value)
    if len(urls) > room:
        ctx.log("info", f"{len(urls)} URL; se muestran {room}")
    out = urls[:room] + [
        ctx.entity(ip_type(ip), ip, link_label="IP servidora (urlscan)") for ip in ips
    ]
    return out[: cap(ctx)]


def _page_ip(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        return ip_text(value)
    except SourceError:
        return None
