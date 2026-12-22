"""Correo → filtraciones conocidas (XposedOrNot, `check-email`).

El correo en claro viaja a un tercero: el transform es `personal_data` (pide base jurídica y
queda en auditoría). Minimización: de la respuesta solo se conservan el nombre de cada filtración,
su fecha y las clases de datos expuestos. Contraseñas, registros, dominios y cualquier otro campo
que la API devuelva se descartan antes de crear entidades, de registrar la respuesta (`ctx.raw`
recibe solo ese resumen) y de escribir en el log. El correo no se registra en ninguna parte: ni en
los mensajes, ni en la URL de la procedencia.
"""

import json
import math
import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import httpx

from rastro_sdk import transform
from rastro_sdk.errors import QuotaExhausted

URL = "https://api.xposedornot.com/v1/check-email/{email}"
PROVENANCE_URL = "https://api.xposedornot.com/v1/check-email/{correo}"
SOURCE = "breaches.xposedornot"
DAILY_QUOTA = 100
MAX_BODY = 4 * 1024 * 1024
MAX_RETRY_AFTER = 86_400.0
MAX_BREACHES = 500
EMAIL = re.compile(r"^[^@\s/\\?#%]{1,64}@[^@\s/\\?#%]{1,253}\.[^@\s/\\?#%.]{2,63}$")
FULL_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
YEAR = re.compile(r"^(\d{4})$")
DISCLAIMER = (
    "El correo se envía en claro a XposedOrNot (xposedornot.com), un tercero. Es gratis solo para "
    "uso sin ingresos (código abierto, investigación) y exige citar la fuente; sin reventa. Se "
    "guardan únicamente el nombre de la filtración, su fecha y las clases de datos expuestos. "
    "Límites: 2 por segundo, 25 por hora y 100 al día por instalación."
)

_day = ""
_used = 0
now = lambda: datetime.now(UTC)  # noqa: E731  (sustituible en las pruebas)


class SourceError(Exception):
    """Error de la fuente que se muestra tal cual en el panel de salida."""


def _take_daily_slot() -> None:
    """Cuota diaria propia (UTC): la 101.ª consulta del día es `source_quota`."""
    global _day, _used
    moment = now()
    today = moment.date().isoformat()
    if today != _day:
        _day, _used = today, 0
    if _used >= DAILY_QUOTA:
        tomorrow = datetime.fromordinal(moment.date().toordinal() + 1).replace(tzinfo=UTC)
        raise QuotaExhausted(SOURCE, max(1.0, (tomorrow - moment).total_seconds()))
    _used += 1


def _classes(raw: Any) -> list[str]:
    parts = raw if isinstance(raw, list) else str(raw or "").split(";")
    out: list[str] = []
    for p in parts:
        text = " ".join(str(p).split())[:80]
        if text and text not in out:
            out.append(text)
    return out[:40]


def _date(raw: Any) -> tuple[str | None, str | None]:
    """(fecha completa, año): solo se da fecha si la fuente la trae completa."""
    text = str(raw or "").strip()
    if m := FULL_DATE.match(text):
        try:
            return datetime(int(m[1]), int(m[2]), int(m[3])).date().isoformat(), m[1]
        except ValueError:
            return None, None
    return (None, m[1]) if (m := YEAR.match(text)) else (None, None)


def _name(raw: Any) -> str:
    return " ".join(str(raw).split())[:120] if isinstance(raw, str) else ""


def minimize(data: Any) -> list[dict[str, Any]]:
    """Solo nombre, fecha y clases de datos de cada filtración, sin repetir."""
    if not isinstance(data, dict):
        return []
    items: list[Any] = []
    listed = data.get("breaches")
    for entry in listed if isinstance(listed, list) else []:
        items += entry if isinstance(entry, list) else [entry]
    out: dict[str, dict[str, Any]] = {}
    for item in items[:MAX_BREACHES]:
        if isinstance(item, str):
            name, row = _name(item), {}
        elif isinstance(item, dict):
            name = _name(item.get("breach") or item.get("name"))
            full, year = _date(item.get("xposed_date") or item.get("date"))
            row = {
                "breach_date": full,
                "breach_year": year,
                "data_classes": _classes(item.get("xposed_data") or item.get("data_classes")),
            }
        else:
            continue
        if name and name.lower() not in {k.lower() for k in out}:
            out[name] = {"name": name, **{k: v for k, v in row.items() if v}}
    return list(out.values())


@transform(
    id="breaches.xposedornot.email",
    active=False,
    input="rastro.EmailAddress",
    outputs=["rastro.Breach"],
    version="1.0.0",
    source="XposedOrNot",
    source_id="xposedornot",
    display_name="Filtraciones del correo (XposedOrNot)",
    description="Filtraciones públicas donde aparece el correo: nombre, fecha y clases de datos.",
    personal_data=True,
    disclaimer=DISCLAIMER,
    rate_limit="2/s",
    cache_ttl=86400,
)
async def email_breaches(entity: Any, ctx: Any) -> list[Any]:
    email = entity.value.strip()
    if len(email) > 254 or not EMAIL.match(email):
        raise SourceError("la entrada no es una dirección de correo válida")
    _take_daily_slot()
    try:
        resp = await ctx.http.get(
            URL.format(email=quote(email, safe="")), params={"details": "true"}
        )
    except httpx.HTTPError as exc:
        raise SourceError(f"XposedOrNot no responde ({type(exc).__name__})") from None
    if resp.status_code == 404:
        ctx.log("info", "XposedOrNot no conoce filtraciones de este correo")
        return []
    if resp.status_code == 429:
        try:
            seconds = float(resp.headers.get("retry-after", ""))
        except ValueError:
            seconds = math.nan
        wait = min(max(0.0, seconds), MAX_RETRY_AFTER) if math.isfinite(seconds) else None
        raise QuotaExhausted(SOURCE, wait)
    if resp.status_code != 200 or len(resp.content) > MAX_BODY:
        raise SourceError(f"XposedOrNot respondió {resp.status_code}")
    try:
        found = minimize(json.loads(resp.content))
    except ValueError:
        raise SourceError("XposedOrNot no devolvió JSON válido") from None
    ctx.raw(json.dumps(found, ensure_ascii=False, sort_keys=True).encode(), PROVENANCE_URL)
    out = []
    for row in found[: ctx.limit]:
        props: dict[str, Any] = {"name": row["name"]}
        for key in ("breach_date", "breach_year", "data_classes"):
            if key in row:
                props[key] = row[key]
        out.append(
            ctx.entity("rastro.Breach", row["name"], link_label="expuesto en", properties=props)
        )
    ctx.log("info", f"{len(found)} filtraciones conocidas")
    return out
