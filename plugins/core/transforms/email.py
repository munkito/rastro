"""Correo → dominio. Local: no sale a la red ni toca el objetivo."""

import re
from typing import Any

import idna

from rastro_sdk import transform

from ._common import SourceError

LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")


def domain_of(email: str) -> str:
    """Parte tras la última `@`, en minúsculas y sin punto final; error si no es un dominio."""
    local, at, host = email.strip().rpartition("@")
    host = host.strip().rstrip(".").lower()
    try:  # IDN a punycode, como la normalización del grafo (IDNA 2008 con UTS 46)
        host = idna.encode(host, uts46=True).decode("ascii") if host else host
    except (idna.IDNAError, UnicodeError, ValueError):
        raise SourceError(f"{email!r} no tiene un dominio válido") from None
    labels = host.split(".")
    if not at or not local or len(labels) < 2 or len(host) > 253:
        raise SourceError(f"{email!r} no tiene un dominio válido")
    if not all(LABEL.match(lb) for lb in labels) or not labels[-1].isalpha():
        raise SourceError(f"{email!r} no tiene un dominio válido")
    return host


@transform(
    id="core.email.to_domain",
    active=False,
    input="rastro.EmailAddress",
    outputs=["rastro.Domain"],
    version="1.0.0",
    source="Local",
    display_name="Dominio del correo",
    description="El dominio de la dirección de correo, sin consultar a nadie.",
    cache_ttl=0,
)
async def email_to_domain(entity: Any, ctx: Any) -> list[Any]:
    return [ctx.entity("rastro.Domain", domain_of(entity.value), link_label="dominio")]
