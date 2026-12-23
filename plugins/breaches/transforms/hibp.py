"""Correo → filtraciones y pastes (Have I Been Pwned, API v3, con la clave del usuario).

Servicio de pago y sin plan gratuito por API: los transforms están apagados hasta que el usuario
pone su clave. El correo en claro viaja a un tercero (Australia): son `personal_data`. Minimización:
de cada filtración solo se guardan nombre, título, dominio, fechas, nº de cuentas, clases de datos,
si está verificada o es sensible, y la descripción en texto plano recortada; de cada paste, solo
fuente, id, título, fecha y nº de correos. Contraseñas, hashes, el contenido y cualquier otro campo
se descartan antes de crear entidades, de registrar la respuesta (`ctx.raw` recibe solo ese
resumen) y de escribir en el log. Ni la clave (solo va en la cabecera `hibp-api-key`) ni el correo
aparecen en la URL de procedencia, en errores ni en el log. Datos CC BY 4.0: la atribución viaja en
la procedencia (manifiesto).
"""

import json
import math
import re
from datetime import datetime
from html.parser import HTMLParser
from typing import Any
from urllib.parse import quote

import httpx

from rastro_sdk import transform
from rastro_sdk.errors import QuotaExhausted

API = "https://haveibeenpwned.com/api/v3"
SOURCE = "breaches.hibp"
LABEL = "Have I Been Pwned"
MAX_BODY = 4 * 1024 * 1024
MAX_RETRY_AFTER = 86_400.0
MAX_ITEMS = 500
MAX_DESCRIPTION = 500
EMAIL = re.compile(r"^[^@\s/\\?#%]{1,64}@[^@\s/\\?#%]{1,253}\.[^@\s/\\?#%.]{2,63}$")
KEY_FORMAT = re.compile(r"^[A-Za-z0-9_-]{8,128}$")
FULL_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
_CTRL = re.compile(r"[\x00-\x1f\x7f]")
# C1, bidi, anchura cero, BOM y separadores de línea: disfrazan un nombre al pintarlo.
_HIDDEN = re.compile(r"[\x80-\x9f\u061c\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff\u2028\u2029]")
_URL = re.compile(r"\b(?:https?|ftp)://\S+", re.IGNORECASE)
_SKIP = {"script", "style", "template", "noscript", "iframe", "object", "embed"}
DISCLAIMER = (
    "Have I Been Pwned es un servicio de pago (desde unos 4,39 $ al mes; no hay plan gratuito por "
    "API) y necesitas tu propia clave. El correo se envía en claro a Have I Been Pwned "
    "(Australia), un tercero. Sus datos son CC BY 4.0 y hay que citar la fuente. De cada "
    "filtración se guardan "
    "solo el nombre, el título, el dominio, las fechas, el nº de cuentas, las clases de datos, si "
    "está verificada o es sensible y una descripción corta en texto plano; de cada paste, la "
    "fuente, el id, el título, la fecha y el nº de correos. Nunca contraseñas ni contenido. "
    "Límite del plan básico: 10 consultas por minuto."
)


class SourceError(Exception):
    """Error de la fuente que se muestra tal cual en el panel de salida."""


_TAGLIKE = re.compile(r"<\s*[/!?A-Za-z][^<>]*>?")


class _PlainText(HTMLParser):
    """HTML → texto: sin etiquetas, sin enlaces (se queda su texto) y sin script ni estilos."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        self._skip += tag in _SKIP
        if tag in ("p", "br", "li", "div"):
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        self._skip = max(0, self._skip - (tag in _SKIP))
        if tag in ("p", "li", "div"):
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def text(value: Any, limit: int = 120) -> str:
    """Texto de una línea sin controles, bidi ni anchura cero, recortado."""
    if not isinstance(value, str):
        return ""
    return " ".join(_HIDDEN.sub("", _CTRL.sub(" ", value)).split())[:limit]


def plain(html: Any, limit: int = MAX_DESCRIPTION) -> str:
    if not isinstance(html, str):
        return ""
    parser = _PlainText()
    try:
        parser.feed(html[:100_000])
        parser.close()
    except Exception:  # HTML roto: se descarta, no se rompe el transform
        return ""
    # El parser ya decodifica las entidades una vez: no se vuelve a decodificar, y lo que tras
    # decodificar tenga forma de etiqueta (`&lt;script&gt;` → `<script>`) se quita igualmente.
    return text(_URL.sub("", _TAGLIKE.sub("", "".join(parser.parts))), limit)


def day(raw: Any) -> str | None:
    """AAAA-MM-DD de una fecha o fecha-hora ISO; `None` si no es una fecha real."""
    if m := FULL_DATE.match(str(raw or "").strip()):
        try:
            return datetime(int(m[1]), int(m[2]), int(m[3])).date().isoformat()
        except ValueError:
            return None
    return None


def count(raw: Any) -> int | None:
    return raw if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 0 else None


def _classes(raw: Any) -> list[str]:
    out: list[str] = []
    for item in raw if isinstance(raw, list) else []:
        if (one := text(item, 80)) and one not in out:
            out.append(one)
    return out[:40]


def minimize_breaches(data: Any) -> list[dict[str, Any]]:
    """Solo los campos permitidos de cada filtración, sin repetir por nombre."""
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for item in (data if isinstance(data, list) else [])[:MAX_ITEMS]:
        name = text(item.get("Name")) if isinstance(item, dict) else ""
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        row: dict[str, Any] = {
            "name": name,
            "title": text(item.get("Title")),
            "domain": text(item.get("Domain"), 253),
            "breach_date": day(item.get("BreachDate")),
            "added_date": day(item.get("AddedDate")),
            "pwn_count": count(item.get("PwnCount")),
            "data_classes": _classes(item.get("DataClasses")),
            "verified": item.get("IsVerified") is True,
            "sensitive": item.get("IsSensitive") is True,
            "description": plain(item.get("Description")),
        }
        out.append({k: v for k, v in row.items() if v not in (None, "", [])})
    return out


def minimize_pastes(data: Any) -> list[dict[str, Any]]:
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for item in (data if isinstance(data, list) else [])[:MAX_ITEMS]:
        if not isinstance(item, dict):
            continue
        source, paste_id = text(item.get("Source"), 60), text(item.get("Id"), 200)
        key = f"{source}/{paste_id}"
        if not source or not paste_id or key in seen:
            continue
        seen.add(key)
        row = {
            "name": key,
            "source": source,
            "paste_id": paste_id,
            "title": text(item.get("Title"), 200),
            "date": day(item.get("Date")),
            "email_count": count(item.get("EmailCount")),
        }
        out.append({k: v for k, v in row.items() if v not in (None, "")})
    return out


def _check_email(value: Any) -> str:
    email = str(value).strip()
    if (
        len(email) > 254
        or not EMAIL.fullmatch(email)
        or _HIDDEN.search(email)
        or _CTRL.search(email)
    ):
        raise SourceError("la entrada no es una dirección de correo válida")
    return email


def _key(ctx: Any) -> str:
    key = str(ctx.api_key or "").strip()  # una clave en blanco es como no tenerla
    if not key:
        raise SourceError(f"falta la clave de {LABEL}: añádela en los ajustes de credenciales")
    if not KEY_FORMAT.fullmatch(key):
        raise SourceError(f"la clave de {LABEL} no tiene un formato válido")
    return key


def _wait(resp: Any) -> float | None:
    try:
        seconds = float(resp.headers.get("retry-after", ""))
    except ValueError:
        return None
    return min(max(0.0, seconds), MAX_RETRY_AFTER) if math.isfinite(seconds) else None


async def fetch(
    ctx: Any, entity: Any, kind: str, params: dict[str, str] | None
) -> tuple[Any, str] | None:
    """Pide `breachedaccount` o `pasteaccount`. `None` = sin resultados (404)."""
    email = _check_email(entity.value)
    key = _key(ctx)
    try:
        resp = await ctx.http.get(
            f"{API}/{kind}/{quote(email, safe='')}", params=params, headers={"hibp-api-key": key}
        )
    except httpx.HTTPError as exc:
        raise SourceError(f"{LABEL} no responde ({type(exc).__name__})") from None
    code = resp.status_code
    if code == 404:
        ctx.log("info", f"{LABEL} no tiene datos de este correo")
        return None
    if code == 429:
        raise QuotaExhausted(SOURCE, _wait(resp))
    if code == 401:
        raise SourceError(f"clave de {LABEL} rechazada")
    if code == 403:
        raise SourceError(f"{LABEL} rechazó la petición (falta el User-Agent)")
    if code == 503:
        raise SourceError(f"{LABEL} no está disponible (503)")
    if code != 200:
        raise SourceError(f"{LABEL} respondió {code}")
    if len(resp.content) > MAX_BODY:
        raise SourceError(f"{LABEL} devolvió una respuesta demasiado grande")
    try:
        return json.loads(resp.content), f"{API}/{kind}/{{correo}}"
    except (ValueError, RecursionError):
        raise SourceError(f"{LABEL} no devolvió JSON válido") from None


def record(ctx: Any, found: list[dict[str, Any]], url: str) -> None:
    """La respuesta se registra ya minimizada, con la URL sin el correo ni la clave."""
    ctx.raw(json.dumps(found, ensure_ascii=False, sort_keys=True).encode(), url)


COMMON: dict[str, Any] = {
    "active": False,
    "input": "rastro.EmailAddress",
    "version": "1.0.0",
    "source": LABEL,
    "source_id": "hibp",
    "requires_api_key": "hibp",
    "personal_data": True,
    "disclaimer": DISCLAIMER,
    "rate_limit": "10/m",
    "cache_ttl": 86400,
}


@transform(
    id="breaches.hibp.email",
    outputs=["rastro.Breach"],
    display_name="Filtraciones del correo (Have I Been Pwned)",
    description=(
        "Filtraciones públicas donde aparece el correo: nombre, fechas, clases de datos y una "
        "descripción corta. De pago: necesita tu clave de Have I Been Pwned."
    ),
    **COMMON,
)
async def email_breaches(entity: Any, ctx: Any) -> list[Any]:
    got = await fetch(ctx, entity, "breachedaccount", {"truncateResponse": "false"})
    if got is None:
        return []
    found = minimize_breaches(got[0])
    record(ctx, found, got[1])
    out = []
    for row in found[: ctx.limit]:
        props = {k: v for k, v in row.items() if v not in (None, "", [])}
        props.setdefault("verified", False)
        props.setdefault("sensitive", False)
        out.append(
            ctx.entity("rastro.Breach", row["name"], link_label="expuesto en", properties=props)
        )
    ctx.log("info", f"{len(found)} filtraciones conocidas")
    return out


@transform(
    id="breaches.hibp.pastes",
    outputs=["rastro.Document"],
    display_name="Pastes del correo (Have I Been Pwned)",
    description=(
        "Pastes públicos donde aparece el correo: fuente, id, título, fecha y nº de correos; "
        "nunca el contenido. De pago: necesita tu clave de Have I Been Pwned."
    ),
    **COMMON,
)
async def email_pastes(entity: Any, ctx: Any) -> list[Any]:
    got = await fetch(ctx, entity, "pasteaccount", None)
    if got is None:
        return []
    found = minimize_pastes(got[0])
    record(ctx, found, got[1])
    out = []
    for row in found[: ctx.limit]:
        props = {k: v for k, v in row.items() if k != "name"}
        out.append(
            ctx.entity("rastro.Document", row["name"], link_label="aparece en", properties=props)
        )
    ctx.log("info", f"{len(found)} pastes conocidos")
    return out
