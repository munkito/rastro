"""¿Es la IP un nodo de salida de Tor? Lee el conjunto de datos `infra.tor_exits` (sin red).

La lista solo tiene IPv4. `tor_exit=false` también se guarda, con la fecha de la lista, para
distinguir «no es salida» de «no consultado».
"""

import ipaddress
from typing import Any

from rastro_sdk import transform
from rastro_sdk.datasets import DatasetNotReady

from ._common import SourceError

DATASET = "infra.tor_exits"


@transform(
    id="infra.tor.ip_exit",
    active=False,
    input=["rastro.IPv4Address", "rastro.IPv6Address"],
    outputs=["rastro.IPv4Address"],
    version="1.0.0",
    display_name="¿Nodo de salida de Tor?",
    description=(
        "Marca la IP con tor_exit (true o false) y la fecha de la lista de nodos de salida de "
        "Tor. Solo IPv4; consulta la copia local, sin red."
    ),
    source="Tor (lista de nodos de salida)",
    source_id="tor",
    cache_ttl=0,
    transform_set="infra.tor",
    datasets=[DATASET],
)
async def ip_exit(entity: Any, ctx: Any) -> list[Any]:
    try:
        ip = ipaddress.ip_address(entity.value.strip())
    except ValueError:
        raise SourceError(f"{entity.value!r} no es una IP") from None
    if ip.version != 4:
        ctx.log("warning", "la lista de nodos de salida de Tor solo tiene IPv4; no hay datos")
        return []
    status = await ctx.datasets.status(DATASET)
    if not status.ready or status.generation_at is None:
        raise DatasetNotReady(DATASET)
    when = status.generation_at.isoformat()
    if status.stale:
        ctx.log("warning", f"la lista de Tor está desactualizada (datos del {when[:10]})")
    found = await ctx.datasets.get(DATASET, str(ip))
    return [
        ctx.entity(
            "rastro.IPv4Address",
            str(ip),
            properties={"tor_exit": found is not None, "tor_list_at": when},
        )
    ]
