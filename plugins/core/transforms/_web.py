"""Descarga y análisis seguro de una página web para `core.web.page` y `core.web.contacts`.

Reglas (docs/F6-PLAN.md §1.3): user-agent identificable (el del cliente común), `robots.txt`
primero, 2 MiB de página como máximo, solo http/https y HTML leído con el `html.parser` de la
biblioteca estándar: nunca se ejecuta nada y el contenido de `<script>`/`<style>` se ignora.
"""

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from ._common import SourceError

MAX_PAGE_BYTES = 2 * 1024 * 1024
MAX_FAVICON_BYTES = 256 * 1024
MAX_LINKS = 5000
MAX_HREF = 2048
MAX_TITLE = 300
ROBOTS_AGENT = "Rastro"
SKIP_TAGS = frozenset({"script", "style", "noscript", "template"})
HOST_RE = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
TEXT_TYPES = ("html", "xml", "text/")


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


async def robots_allows(ctx: Any, url: str) -> bool:
    """True si `robots.txt` deja pedir `url`. 4xx (sin fichero) y fallos de la fuente: permitido."""
    robots_url = _origin(url) + "/robots.txt"
    try:
        resp = await ctx.http.get(robots_url)
    except Exception as exc:
        ctx.log("warn", f"no se pudo leer {robots_url} ({type(exc).__name__}); se continúa")
        return True
    if resp.status_code != 200:
        if resp.status_code >= 500:
            ctx.log("warn", f"{robots_url} respondió {resp.status_code}; se continúa")
        return True
    ctx.raw(resp.content, str(resp.url))
    parser = RobotFileParser()
    parser.parse(resp.content[:MAX_PAGE_BYTES].decode("utf-8", "replace").splitlines())
    return parser.can_fetch(ROBOTS_AGENT, url)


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

    @property
    def ok(self) -> bool:
        return self.status_code < 400


def _decode(resp: Any, body: bytes) -> str:
    try:
        return body.decode(resp.charset_encoding or "utf-8", "replace")
    except LookupError:
        return body.decode("utf-8", "replace")


async def fetch_page(entity: Any, ctx: Any) -> Page:
    """Pide la página respetando `robots.txt` y devuelve lo extraído."""
    url = start_url(entity)
    if not await robots_allows(ctx, url):
        raise SourceError(f"robots.txt de {urlsplit(url).netloc} prohíbe la página {url}")
    resp = await _get(ctx, url)
    final = str(resp.url)
    if urlsplit(final).netloc != urlsplit(url).netloc and not await robots_allows(ctx, final):
        raise SourceError(f"robots.txt de {urlsplit(final).netloc} prohíbe la página {final}")
    body = resp.content
    if len(body) > MAX_PAGE_BYTES:
        ctx.log("info", f"página de {len(body)} bytes; se procesan solo los primeros 2 MiB")
        body = body[:MAX_PAGE_BYTES]
    ctx.raw(body, final)
    page = Page(url, final, resp.status_code, {k.lower(): v for k, v in resp.headers.items()})
    kind = page.headers.get("content-type", "").lower()
    if page.ok and (not kind or any(t in kind for t in TEXT_TYPES)):
        ex = _Extractor()
        ex.feed(_decode(resp, body))
        ex.close()
        page.title, page.generator, page.icon = ex.title, ex.generator, ex.icon
        page.hrefs, page.text = ex.hrefs, "".join(ex.text)
    return page


async def _get(ctx: Any, url: str) -> Any:
    try:
        return await ctx.http.get(url)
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
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        return None
    return host if HOST_RE.match(host) else None


def same_site(a: str, b: str) -> bool:
    return a.removeprefix("www.") == b.removeprefix("www.")
