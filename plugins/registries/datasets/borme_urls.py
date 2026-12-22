"""URL del día del conjunto `registries.borme`: los XML de la sección A (uno por provincia).

Se pide el sumario del día a la API del BOE (`/datosabiertos/api/borme/sumario/AAAAMMDD`) y se
sacan las `url_xml` de la sección A. Ojo: la API contesta 400 si la petición no pide
`application/xml` o `application/json` en `Accept`; lo envía `fetch` del núcleo.
"""

import json
import re
from collections.abc import Awaitable, Callable
from datetime import date
from typing import Any
from urllib.parse import urlsplit

from rastro_sdk.safe_io import parse_xml

SUMARIO_URL = "https://www.boe.es/datosabiertos/api/borme/sumario/{}"
HOST = "www.boe.es"
MAX_URLS = 100  # una por provincia (52) y holgura
MAX_SUMARIO = 2 * 1024 * 1024  # un sumario real ocupa decenas de KiB (escaneo 22/12/2026, F16)
_ID = re.compile(r"^BORME-A-\d{4}-\d{1,4}-\d{2}$")
_NOT_PUBLISHED = frozenset({"404"})


class SumarioError(ValueError):
    """La respuesta del BOE no es un sumario del BORME."""


def _ok_url(url: object) -> str | None:
    if not isinstance(url, str):
        return None
    parts = urlsplit(url.strip())
    if parts.scheme != "https" or parts.hostname != HOST or parts.path != "/diario_borme/xml.php":
        return None
    prefix = "id="
    if not parts.query.startswith(prefix) or not _ID.fullmatch(parts.query[len(prefix) :]):
        return None
    return f"https://{HOST}{parts.path}?{parts.query}"


def _from_xml(raw: bytes) -> list[Any]:
    root = parse_xml(raw)
    if root.tag != "response":
        raise SumarioError("el sumario del BORME tiene otra estructura")
    code = (root.findtext("status/code") or "").strip()
    if code in _NOT_PUBLISHED:
        return []
    if code != "200":
        raise SumarioError(
            f"el BOE contestó {code or 'sin código'}: {root.findtext('status/text')}"
        )
    return [
        item.findtext("url_xml")
        for section in root.iter("seccion")
        if section.get("codigo") == "A"
        for item in section.iter("item")
    ]


def _listing(value: object) -> list[Any]:
    return value if isinstance(value, list) else [] if value is None else [value]


def _from_json(raw: bytes) -> list[Any]:
    doc = json.loads(raw)
    status = doc.get("status", {}) if isinstance(doc, dict) else {}
    code = str(status.get("code", "")) if isinstance(status, dict) else ""
    if code in _NOT_PUBLISHED:
        return []
    if code != "200" or not isinstance(doc.get("data"), dict):
        raise SumarioError(f"el BOE contestó {code or 'sin código'}")
    out: list[Any] = []
    for diary in _listing(doc["data"].get("sumario", {}).get("diario")):
        for section in _listing(diary.get("seccion") if isinstance(diary, dict) else None):
            if isinstance(section, dict) and section.get("codigo") == "A":
                out += [
                    i.get("url_xml") for i in _listing(section.get("item")) if isinstance(i, dict)
                ]
    return out


def section_a_urls(raw: bytes) -> list[str]:
    """URL de los XML de la sección A de un sumario (XML o JSON). Vacío: no hay publicación.
    Lanza `SumarioError` si la respuesta no es un sumario."""
    if len(raw) > MAX_SUMARIO:
        raise SumarioError("el sumario es demasiado grande")
    text = raw.lstrip()
    if not text:
        return []
    try:
        found = _from_json(text) if text[:1] in (b"{", b"[") else _from_xml(text)
    except SumarioError:
        raise
    except Exception as exc:  # XML o JSON mal formado, estructura rara
        raise SumarioError(f"sumario ilegible ({type(exc).__name__})") from None
    urls = dict.fromkeys(u for url in found if (u := _ok_url(url)) is not None)
    return sorted(urls)[:MAX_URLS]


async def urls_for_day(day: date, fetch: Callable[[str], Awaitable[bytes]]) -> list[str]:
    """XML de provincia de la sección A del BORME de ese día (lista vacía si no se publicó)."""
    return section_a_urls(await fetch(SUMARIO_URL.format(day.strftime("%Y%m%d"))))
