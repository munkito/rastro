"""Descarga y análisis seguro de una página web para `core.web.page` y `core.web.contacts`.

Reglas (docs/F6-PLAN.md §1.3): user-agent identificable (el del cliente común), `robots.txt`
primero, 2 MiB de página como máximo, solo http/https y HTML leído con el `html.parser` de la
biblioteca estándar: nunca se ejecuta nada y el contenido de `<script>`/`<style>` se ignora.
"""

import codecs
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlsplit

from ._common import SourceError
from ._robots import MAX_ROBOTS_CHARS, allowed

MAX_PAGE_BYTES = 2 * 1024 * 1024
MAX_REDIRECTS = 5
# Un `<` que no abre etiqueta es texto (HTML5); escaparlo evita el caso lento de html.parser.
_LONE_LT = re.compile(r"<(?![A-Za-z/!?])")
MAX_FAVICON_BYTES = 256 * 1024
MAX_LINKS = 5000
MAX_HREF = 2048
MAX_TITLE = 300
ROBOTS_AGENT = "Rastro"
SKIP_TAGS = frozenset({"script", "style", "noscript", "template"})
HOST_RE = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
TEXT_TYPES = ("html", "xml", "text/")
# Límites del nombre de dominio (RFC 1035): más largo no puede ser un host real, y no se
# codifica a IDNA (el códec de la biblioteca estándar es lento con etiquetas largas; F6 seg. F25).
MAX_HOST = 253
MAX_LABEL = 63
# Juegos de caracteres con los que se decodifica una página (F6 seg. F22). Lo que ponga el sitio
# en `charset=` y no esté aquí (punycode, idna, utf-7, unicode-escape, …: códecs lentos o que
# fabrican sustitutos sueltos) se lee como UTF-8. Decidido por Claude; revisable.
_CHARSET_NAMES = """
utf-8 ascii utf-16 utf-16le utf-16be latin-1 koi8-r koi8-u mac-roman gbk gb2312 gb18030 big5
big5hkscs euc-jp shift_jis iso2022-jp euc-kr cp874 cp866 cp1250 cp1251 cp1252 cp1253 cp1254
cp1255 cp1256 cp1257 cp1258 iso-8859-2 iso-8859-3 iso-8859-4 iso-8859-5 iso-8859-6 iso-8859-7
iso-8859-8 iso-8859-9 iso-8859-10 iso-8859-13 iso-8859-14 iso-8859-15 iso-8859-16
"""
TEXT_CHARSETS = frozenset(codecs.lookup(a).name for a in _CHARSET_NAMES.split())


def start_url(entity: Any) -> str:
    """URL inicial del objetivo: URL tal cual (http/https) o `https://<host>/` para un sitio."""
    value = str(entity.value).strip()
    if "://" not in value:
        if entity.type_id == "rastro.URL" or "/" in value or not value:
            raise SourceError("solo se admiten URL http o https")
        return f"https://{value}/"
    parts = urlsplit(value)
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        raise SourceError("solo se admiten URL http o https")
    return value if parts.path else value + "/"


def _origin(url: str) -> str:
    p = urlsplit(url)
    return f"{p.scheme}://{p.netloc}"


async def _robots_text(ctx: Any, origin: str) -> str:
    """Contenido de `robots.txt`; vacío (todo permitido) si no hay fichero o falla."""
    robots_url = origin + "/robots.txt"
    try:
        resp = await ctx.http.get(robots_url, **_read_cap(ctx, MAX_ROBOTS_CHARS))
    except Exception as exc:
        ctx.log("warning", f"no se pudo leer {robots_url} ({type(exc).__name__}); se continúa")
        return ""
    if resp.status_code != 200:
        if resp.status_code >= 500:
            ctx.log("warning", f"{robots_url} respondió {resp.status_code}; se continúa")
        return ""
    ctx.raw(resp.content, str(resp.url))
    return resp.content[:MAX_ROBOTS_CHARS].decode("utf-8", "replace")


async def robots_allows(ctx: Any, url: str, cache: dict[str, str] | None = None) -> bool:
    """True si `robots.txt` deja pedir `url` (RFC 9309). 4xx y fallos de la fuente: permitido."""
    cache = {} if cache is None else cache
    origin = _origin(url)
    if origin not in cache:
        cache[origin] = await _robots_text(ctx, origin)
    return allowed(cache[origin], ROBOTS_AGENT, url)


class _Extractor(HTMLParser):
    """Recoge título, `generator`, icono, enlaces y texto visible; tolera HTML roto."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.generator = ""
        self.icon = ""
        self.hrefs: list[str] = []
        self.text: list[str] = []
        self._skip = 0
        self._in_title = False
        self._title_done = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._in_title = False  # <title> es solo texto: cualquier etiqueta lo cierra
        a = {k: (v or "") for k, v in attrs}
        if tag in SKIP_TAGS:
            self._skip += 1
        elif tag == "title" and not self._title_done and not self._skip:
            self._in_title = True
        elif tag == "meta" and a.get("name", "").lower() == "generator" and not self.generator:
            self.generator = " ".join(a.get("content", "").split())[:MAX_TITLE]
        elif tag == "link" and not self.icon and "icon" in a.get("rel", "").lower().split():
            self.icon = a.get("href", "").strip()[:MAX_HREF]
        elif tag == "a" and len(self.hrefs) < MAX_LINKS and a.get("href"):
            self.hrefs.append(a["href"].strip()[:MAX_HREF])

    def handle_endtag(self, tag: str) -> None:
        if tag in SKIP_TAGS and self._skip:
            self._skip -= 1
        elif tag == "title":
            self._in_title = False
            self._title_done = True

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        if self._in_title:
            self.title = " ".join((self.title + data).split())[:MAX_TITLE]
        else:
            self.text.append(data)


@dataclass
class Page:
    url: str
    final_url: str
    status_code: int
    headers: dict[str, str]
    title: str = ""
    generator: str = ""
    icon: str = ""
    hrefs: list[str] = field(default_factory=list)
    text: str = ""
    robots: dict[str, str] = field(default_factory=dict)  # robots.txt ya leídos, por origen

    @property
    def ok(self) -> bool:
        return self.status_code < 400


def _decode(resp: Any, body: bytes) -> str:
    """Decodifica con el juego de caracteres declarado solo si está en la lista permitida."""
    try:
        name = codecs.lookup(resp.charset_encoding or "utf-8").name
    except (LookupError, ValueError):
        name = "utf-8"
    return body.decode(name if name in TEXT_CHARSETS else "utf-8", "replace")


async def fetch_page(entity: Any, ctx: Any) -> Page:
    """Pide la página respetando `robots.txt` en cada salto y devuelve lo extraído."""
    url = start_url(entity)
    cache: dict[str, str] = {}
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        if not await robots_allows(ctx, current, cache):
            raise SourceError(
                f"robots.txt de {urlsplit(current).netloc} prohíbe la página {current}"
            )
        resp = await _get(ctx, current)
        location = resp.headers.get("location") if resp.is_redirect else None
        if not location:
            break
        current = urljoin(str(resp.url), location)
        if urlsplit(current).scheme not in ("http", "https"):
            raise SourceError(f"la página redirige a una URL que no es http(s): {current[:200]}")
    else:
        raise SourceError(f"demasiadas redirecciones desde {url}")
    final = str(resp.url)
    body = resp.content
    if len(body) > MAX_PAGE_BYTES:
        ctx.log("warning", "la página pasa de 2 MiB; se procesan solo los primeros 2 MiB")
        body = body[:MAX_PAGE_BYTES]
    ctx.raw(body, final)
    page = Page(url, final, resp.status_code, {k.lower(): v for k, v in resp.headers.items()})
    page.robots = cache
    kind = page.headers.get("content-type", "").lower()
    if page.ok and (not kind or any(t in kind for t in TEXT_TYPES)):
        ex = _Extractor()
        ex.feed(_LONE_LT.sub("&lt;", _decode(resp, body)))
        ex.close()
        page.title, page.generator, page.icon = ex.title, ex.generator, ex.icon
        page.hrefs, page.text = ex.hrefs, " ".join(ex.text)
    return page


def _read_cap(ctx: Any, limit: int) -> dict[str, int]:
    """`read_at_most` si el cliente lo admite (el de Rastro sí; los de las pruebas, no)."""
    return {"read_at_most": limit} if getattr(ctx.http, "supports_read_cap", False) else {}


async def _get(ctx: Any, url: str) -> Any:
    """Un salto, sin seguir redirecciones; con el cliente de Rastro, lee como mucho 2 MiB."""
    try:
        return await ctx.http.get(url, follow_redirects=False, **_read_cap(ctx, MAX_PAGE_BYTES))
    except Exception as exc:
        host = urlsplit(url).netloc
        if type(exc).__name__ == "ResponseTooLarge":
            raise SourceError(f"la página de {host} es demasiado grande") from None
        if type(exc).__module__.startswith("httpx"):
            raise SourceError(f"no se pudo contactar con {host} ({type(exc).__name__})") from None
        raise


def absolute_links(page: Page) -> list[str]:
    out = []
    for href in page.hrefs:
        try:
            out.append(urljoin(page.final_url, href))
        except ValueError:
            continue
    return out


def link_host(url: str) -> str | None:
    """Host en minúsculas de un enlace http(s) con forma de nombre de dominio (no IP)."""
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").rstrip(".").lower()
    except ValueError:
        return None
    if parts.scheme not in ("http", "https"):
        return None
    if len(host) > MAX_HOST or any(len(label) > MAX_LABEL for label in host.split(".")):
        return None  # no puede ser un nombre de dominio: ni se codifica
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        return None
    return host if HOST_RE.match(host) else None


def same_site(a: str, b: str) -> bool:
    return a.removeprefix("www.") == b.removeprefix("www.")
