"""Descarga de la portada para comparar con las huellas (activo: contacta con el sitio analizado).

Mismas reglas que `core.web` (copia adaptada de `core/transforms/_web.py`: un paquete no importa a
otro): `robots.txt` primero y en cada salto, como mucho 5 redirecciones, solo http/https, sin
ejecutar nada. Una sola página (más su `robots.txt`). Los datos de entrada al motor de
expresiones tienen tope: 256 KiB de HTML, 8 KiB por cabecera, cookie o `meta`, y un número máximo
de cada cosa; lo que pasa se recorta.
"""

import asyncio
import codecs
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlsplit

from ._common import SourceError, host_of, origin
from ._robots import MAX_ROBOTS_CHARS, allowed

MAX_HTML_BYTES = 256 * 1024
MAX_VALUE = 8 * 1024  # cabecera, cookie o contenido de un `meta`
MAX_HEADERS = 100
MAX_COOKIES = 50
MAX_METAS = 200
MAX_SCRIPTS = 200
MAX_SRC = 2048
MAX_URL = 2048
MAX_REDIRECTS = 5
ROBOTS_AGENT = "Rastro"
TEXT_TYPES = ("html", "xml", "text/")
_LONE_LT = re.compile(r"<(?![A-Za-z/!?])")
_CHARSET_NAMES = (
    "utf-8 ascii utf-16 latin-1 cp1250 cp1251 cp1252 iso-8859-2 iso-8859-15 koi8-r gbk "
    "gb18030 big5 euc-jp shift_jis euc-kr"
)
_CHARSETS = frozenset(codecs.lookup(a).name for a in _CHARSET_NAMES.split())


@dataclass
class Page:
    url: str
    status_code: int
    headers: dict[str, str] = field(default_factory=dict)
    cookies: dict[str, str] = field(default_factory=dict)
    html: str = ""
    meta: dict[str, list[str]] = field(default_factory=dict)
    scripts: list[str] = field(default_factory=list)


def start_url(entity: Any) -> str:
    """`https://<host>/` para un dominio o sitio; la URL tal cual (http/https) para una URL."""
    value = str(entity.value).strip()
    if "://" not in value:
        if entity.type_id == "rastro.URL" or "/" in value or not value or len(value) > 253:
            raise SourceError("solo se admiten URL http o https")
        return f"https://{value.rstrip('.').lower()}/"
    parts = urlsplit(value)
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        raise SourceError("solo se admiten URL http o https")
    if len(value) > MAX_URL:
        raise SourceError("la URL es demasiado larga")
    return value if parts.path else value + "/"


def _cap(ctx: Any, limit: int) -> dict[str, int]:
    """`read_at_most` si el cliente lo admite (el de Rastro sí; los de las pruebas, no)."""
    return {"read_at_most": limit} if getattr(ctx.http, "supports_read_cap", False) else {}


async def _robots_ok(ctx: Any, url: str, cache: dict[str, str]) -> bool:
    base = origin(url)
    if base not in cache:
        text = ""
        try:
            resp = await ctx.http.get(base + "/robots.txt", **_cap(ctx, MAX_ROBOTS_CHARS))
            if resp.status_code == 200:
                ctx.raw(resp.content, base + "/robots.txt")
                text = resp.content[:MAX_ROBOTS_CHARS].decode("utf-8", "replace")
        except Exception as exc:
            ctx.log(
                "warning", f"no se pudo leer robots.txt de {host_of(url)} ({type(exc).__name__})"
            )
        cache[base] = text
    return bool(allowed(cache[base], ROBOTS_AGENT, url))


async def _get(ctx: Any, url: str) -> Any:
    try:
        return await ctx.http.get(url, follow_redirects=False, **_cap(ctx, MAX_HTML_BYTES))
    except Exception as exc:
        if type(exc).__name__ == "ResponseTooLarge":
            raise SourceError(f"la página de {host_of(url)} es demasiado grande") from None
        if type(exc).__module__.startswith("httpx"):
            raise SourceError(
                f"no se pudo contactar con {host_of(url)} ({type(exc).__name__})"
            ) from None
        raise


class _Extractor(HTMLParser):
    """`meta` (name/property/http-equiv → content) y `script src`; tolera HTML roto."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, list[str]] = {}
        self.scripts: list[str] = []
        self._metas = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "meta" and self._metas < MAX_METAS and "content" in a:
            name = (a.get("name") or a.get("property") or a.get("http-equiv") or "").lower()
            if name and len(name) <= 100:
                self._metas += 1
                self.meta.setdefault(name, []).append(a["content"][:MAX_VALUE])
        elif tag == "script" and a.get("src") and len(self.scripts) < MAX_SCRIPTS:
            self.scripts.append(a["src"].strip()[:MAX_SRC])


def _decode(resp: Any, body: bytes) -> str:
    try:
        name = codecs.lookup(resp.charset_encoding or "utf-8").name
    except (LookupError, ValueError):
        name = "utf-8"
    return body.decode(name if name in _CHARSETS else "utf-8", "replace")


def _cookies(resp: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    get_list = getattr(resp.headers, "get_list", None)
    raw = get_list("set-cookie") if get_list else [resp.headers.get("set-cookie", "")]
    for line in raw:
        name, _, rest = str(line).partition("=")
        name = name.strip().lower()
        if name and len(name) <= 100 and len(out) < MAX_COOKIES:
            out[name] = rest.split(";", 1)[0].strip()[:MAX_VALUE]
    return out


def _headers(resp: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in list(resp.headers.items())[:MAX_HEADERS]:
        if key.lower() != "set-cookie":
            out[key.lower()] = str(value)[:MAX_VALUE]
    return out


def _parse(ex: Any, html: str) -> None:
    ex.feed(_LONE_LT.sub("&lt;", html))
    ex.close()


def _absolute(base: str, src: str) -> str:
    try:
        return urljoin(base, src)[:MAX_SRC]
    except ValueError:
        return src


async def fetch_page(entity: Any, ctx: Any) -> Page:
    """Pide la portada respetando `robots.txt` en cada salto y devuelve lo comparable."""
    current = start_url(entity)
    cache: dict[str, str] = {}
    for _ in range(MAX_REDIRECTS + 1):
        if not await _robots_ok(ctx, current, cache):
            raise SourceError(f"robots.txt de {host_of(current)} prohíbe la página")
        resp = await _get(ctx, current)
        location = resp.headers.get("location") if resp.is_redirect else None
        if not location:
            break
        current = urljoin(current, location)
        if urlsplit(current).scheme not in ("http", "https"):
            raise SourceError("la página redirige a una URL que no es http(s)")
    else:
        raise SourceError(f"demasiadas redirecciones desde {host_of(start_url(entity))}")
    body = resp.content[:MAX_HTML_BYTES]
    if len(resp.content) > MAX_HTML_BYTES:
        ctx.log("info", "solo se comparan los primeros 256 KiB de la página")
    ctx.raw(body, current)
    page = Page(current[:MAX_URL], resp.status_code, _headers(resp), _cookies(resp))
    kind = page.headers.get("content-type", "").lower()
    if not kind or any(t in kind for t in TEXT_TYPES):
        page.html = _decode(resp, body)
        ex = _Extractor()
        try:  # análisis del HTML fuera del bucle de eventos (escaneo de F6b-2, F2)
            await asyncio.to_thread(_parse, ex, page.html)
        except Exception:  # html.parser no debería fallar; si falla, sin meta ni scripts
            ctx.log("warning", "no se pudo analizar el HTML de la página")
        page.meta, page.scripts = ex.meta, [_absolute(current, s) for s in ex.scripts]
    return page
