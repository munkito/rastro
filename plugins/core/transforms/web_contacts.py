"""Correos y teléfonos publicados en la página del objetivo (activo y con datos personales).

Correos: enlaces `mailto:` y texto visible. Teléfonos: solo enlaces `tel:` (el texto libre da
demasiados falsos positivos). El contenido de `<script>` y `<style>` no cuenta.
"""

import re
from typing import Any
from urllib.parse import unquote

from rastro_sdk import transform

from ._common import dedupe
from ._web import fetch_page

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]{1,64}@(?:[A-Za-z0-9-]{1,63}\.){1,8}[A-Za-z]{2,24}")
ASSET_TLDS = frozenset({"png", "jpg", "jpeg", "gif", "svg", "webp", "css", "js", "ico"})
MIN_DIGITS, MAX_DIGITS = 6, 15


def emails_in(text: str) -> list[str]:
    found = []
    for m in EMAIL_RE.finditer(text):
        mail = m.group(0).strip(".").lower()
        if mail.rsplit(".", 1)[-1] not in ASSET_TLDS:
            found.append(mail)
    return found


def mailto_emails(href: str) -> list[str]:
    if not href.lower().startswith("mailto:"):
        return []
    return emails_in(unquote(href[7:].split("?", 1)[0]).replace(",", " ").replace(";", " "))


def tel_number(href: str) -> str | None:
    if not href.lower().startswith("tel:"):
        return None
    raw = unquote(href[4:]).split(";", 1)[0].strip()
    digits = re.sub(r"\D", "", raw)
    if not MIN_DIGITS <= len(digits) <= MAX_DIGITS:
        return None
    return ("+" if raw.startswith("+") else "") + digits


@transform(
    id="core.web.contacts",
    input=["rastro.URL", "rastro.Website"],
    outputs=["rastro.EmailAddress", "rastro.PhoneNumber"],
    version="1.0.0",
    source="Web del objetivo",
    display_name="Contactos publicados en la web",
    description="Correos (mailto: y texto) y teléfonos (tel:) que la página publica.",
    timeout=60,
    cache_ttl=86400,
    rate_limit="1/s",
    personal_data=True,
    active=True,
)
async def contacts(entity: Any, ctx: Any) -> list[Any]:
    pg = await fetch_page(entity, ctx)
    mails: list[str] = []
    for href in pg.hrefs:
        mails += mailto_emails(href)
    mails = dedupe(mails + emails_in(pg.text))
    phones = dedupe([n for n in map(tel_number, pg.hrefs) if n])
    found = [("rastro.EmailAddress", m) for m in mails] + [
        ("rastro.PhoneNumber", p) for p in phones
    ]
    if len(found) > ctx.limit:
        ctx.log("info", f"{len(found)} contactos; se muestran {ctx.limit}")
    return [ctx.entity(t, v, link_label="publicado en") for t, v in found[: ctx.limit]]
