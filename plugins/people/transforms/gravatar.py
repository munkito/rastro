"""Correo → perfil público de Gravatar (API v3 de perfiles, Automattic).

A Gravatar solo llega el SHA-256 del correo (en minúsculas y sin espacios), nunca el correo; aun
así el transform es `personal_data` (identifica a una persona y queda en auditoría). El correo no
aparece en la URL de procedencia (`…/profiles/{sha256}`), ni en errores ni en el log. Minimización:
solo nombre visible, URL del perfil y del avatar, ubicación, cargo, empresa, pronombres, una
descripción recortada y las cuentas verificadas (URL https). `contact_info`, `payments`, `links`,
la galería, el nombre y apellidos y todo lo demás se descartan antes de crear entidades y de
registrar la respuesta (`ctx.raw` recibe solo el resumen). La clave opcional va solo en
`Authorization`.
"""

import hashlib
import re
from typing import Any
from urllib.parse import urlsplit

from rastro_sdk import transform

from ._common import SourceError, api_headers, domain_of, dump, get_json, https_url, text

URL = "https://api.gravatar.com/v3/profiles/{sha256}"
SOURCE = "people.gravatar"
LABEL = "Gravatar"
EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,63}")
HANDLE = re.compile(r"@?[A-Za-z0-9][A-Za-z0-9_.~+-]{0,99}")
SERVICE = re.compile(r"[a-z0-9][a-z0-9_.-]{0,39}")
MAX_DESCRIPTION = 300
MAX_ACCOUNTS = 20
HEADERS = {"Accept": "application/json"}
DISCLAIMER = (
    "A Gravatar (Automattic, EE. UU.) solo llega el SHA-256 del correo, no el correo. Se guardan "
    "únicamente el nombre visible, la URL del perfil y del avatar, la ubicación, el cargo, la "
    "empresa, los pronombres, una descripción recortada y las cuentas verificadas; nunca datos de "
    "contacto, pagos, enlaces ni galería. Sin clave, 100 peticiones por hora; con clave "
    "(opcional), 1.000."
)


def _handle(url: str) -> str | None:
    """Última parte de la ruta de una URL (o su dominio si no hay ruta), si tiene forma de alias."""
    parts = [p for p in urlsplit(url).path.split("/") if p]
    for candidate in (parts[-1] if parts else "", domain_of(url) or ""):
        if candidate and HANDLE.fullmatch(candidate):
            return candidate
    return None


def _platform(account: dict[str, Any]) -> str | None:
    kind = text(account.get("service_type"), 40)
    if kind and SERVICE.fullmatch(kind.lower()):
        return kind.lower()
    label = text(account.get("service_label"), 40)
    return label.lower() if label else None


def _accounts(data: Any) -> list[dict[str, str]]:
    seen: set[tuple[str, str]] = set()
    out: list[dict[str, str]] = []
    for account in data[:MAX_ACCOUNTS] if isinstance(data, list) else []:
        if not isinstance(account, dict):
            continue
        url = https_url(account.get("url"))
        platform = _platform(account)
        handle = _handle(url) if url else None
        if url and platform and handle and (platform, handle) not in seen:
            seen.add((platform, handle))
            out.append({"platform": platform, "handle": handle, "profile_url": url})
    return out


def minimize(data: dict[str, Any]) -> dict[str, Any]:
    """Lista blanca de campos del perfil; lo demás no sale de aquí."""
    fields = {
        "display_name": text(data.get("display_name"), 120),
        "profile_url": https_url(data.get("profile_url")),
        "avatar_url": https_url(data.get("avatar_url")),
        "location": text(data.get("location"), 120),
        "job_title": text(data.get("job_title"), 120),
        "company": text(data.get("company"), 120),
        "pronouns": text(data.get("pronouns"), 40),
        "description": text(data.get("description"), MAX_DESCRIPTION),
    }
    out: dict[str, Any] = {k: v for k, v in fields.items() if v is not None}
    out["verified_accounts"] = _accounts(data.get("verified_accounts"))
    return out


def _entities(ctx: Any, row: dict[str, Any]) -> list[Any]:
    out = []
    if name := row.get("display_name"):
        keys = ("profile_url", "avatar_url", "job_title", "company", "pronouns", "description")
        props = {"full_name": name, **{k: row[k] for k in keys if k in row}}
        out.append(
            ctx.entity("rastro.Person", name, link_label="perfil de Gravatar", properties=props)
        )
    profiles = list(row["verified_accounts"])
    if (url := row.get("profile_url")) and (handle := _handle(url)):
        profiles.insert(0, {"platform": "gravatar", "handle": handle, "profile_url": url})
    for p in profiles:
        label = "perfil de Gravatar" if p["platform"] == "gravatar" else "cuenta verificada"
        out.append(ctx.entity("rastro.SocialProfile", p["handle"], link_label=label, properties=p))
    if place := row.get("location"):
        out.append(
            ctx.entity("rastro.Location", place, link_label="ubicación", properties={"name": place})
        )
    return out


@transform(
    id="people.gravatar.email",
    active=False,
    input="rastro.EmailAddress",
    outputs=["rastro.Person", "rastro.SocialProfile", "rastro.Location"],
    version="1.0.0",
    source="Gravatar",
    source_id="gravatar",
    optional_api_key="gravatar",
    display_name="Perfil público de Gravatar",
    description=(
        "Nombre visible, ubicación, cargo, empresa y cuentas verificadas del perfil público de "
        "Gravatar asociado a un correo. Solo se envía el SHA-256 del correo."
    ),
    personal_data=True,
    disclaimer=DISCLAIMER,
    rate_limit="1/s",
    cache_ttl=86400,
    transform_set="people.gravatar",
)
async def email_profile(entity: Any, ctx: Any) -> list[Any]:
    email = entity.value.strip() if isinstance(entity.value, str) else ""
    if len(email) > 254 or not EMAIL.fullmatch(email):
        raise SourceError("la entrada no es una dirección de correo válida")
    digest = hashlib.sha256(email.lower().encode()).hexdigest()
    data = await get_json(
        ctx,
        URL.format(sha256=digest),
        source=SOURCE,
        label=LABEL,
        headers=api_headers(ctx, LABEL, HEADERS),
    )
    if data is None:
        ctx.log("info", "Gravatar no tiene perfil para este correo")
        return []
    if not isinstance(data, dict):
        raise SourceError("Gravatar devolvió una respuesta inesperada")
    row = minimize(data)
    ctx.raw(dump(row), URL)
    out = _entities(ctx, row)
    ctx.log("info", f"perfil de Gravatar con {len(out)} datos")
    return out[: ctx.limit]
