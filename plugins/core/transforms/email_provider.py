"""¿El correo es de un proveedor gratuito o de un dominio desechable? Local: sin red.

`free_provider` sale de una lista corta del paquete (`lists/free_providers.txt`). `disposable` sale
del conjunto `core.disposable_domains`; si aún no está descargado, se omite (sin datos).
"""

from functools import cache
from pathlib import Path
from typing import Any

from rastro_sdk import transform

from .email import domain_of

DATASET = "core.disposable_domains"
FREE_FILE = Path(__file__).resolve().parent.parent / "lists" / "free_providers.txt"


@cache
def free_providers() -> frozenset[str]:
    lines = (ln.strip().lower() for ln in FREE_FILE.read_text(encoding="utf-8").splitlines())
    return frozenset(ln for ln in lines if ln and not ln.startswith("#"))


@transform(
    id="core.email.provider_kind",
    active=False,
    input="rastro.EmailAddress",
    outputs=["rastro.EmailAddress"],
    version="1.0.0",
    source="Local y disposable-email-domains (CC0)",
    source_id="disposable_email",
    display_name="¿Correo gratuito o desechable?",
    description=(
        "Marca el correo con free_provider (proveedor gratuito) y disposable (dominio desechable). "
        "Consulta listas locales, sin red."
    ),
    cache_ttl=0,
    datasets=[DATASET],
)
async def provider_kind(entity: Any, ctx: Any) -> list[Any]:
    domain = domain_of(entity.value)
    props: dict[str, Any] = {"free_provider": domain in free_providers()}
    status = await ctx.datasets.status(DATASET)
    if status.ready:
        props["disposable"] = await ctx.datasets.get(DATASET, domain) is not None
    else:
        ctx.log("info", "la lista de dominios desechables aún no está descargada; sin dato")
    return [ctx.entity(entity.type_id, entity.value, properties=props)]
