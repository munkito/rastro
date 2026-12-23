"""Datos por tipo de entidad del panel de detalle (F6c D1, ADR 0018).

Junta los `entity_details` de los paquetes cargados y activados. Cada tipo recibe los suyos y
los de sus antepasados (Company, los de Organization): primero los propios y luego los del padre
hacia la raíz, y dentro de cada tipo en el orden de carga de los paquetes. Un dato con el mismo
paquete e id en un tipo y en su antepasado sale una vez, el del tipo más concreto.

`from` solo lleva los transforms activados: si se apaga un transform o su paquete, desaparece de
`from`; si se apaga el paquete del dato, desaparece el dato.
"""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.catalog.service import CatalogService
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_sdk.details_spec import EntityFact, fact_payload


async def entity_details(
    db: AsyncSession, catalog: CatalogService, registry: TransformRegistry
) -> dict[str, list[dict[str, Any]]]:
    """`{type_id: [ficha, …]}` de `GET /api/catalog/entity-details` (solo tipos con datos)."""
    packages = await registry.enabled_packages(db)
    enabled = await registry.enabled_ids(db)
    own: dict[str, list[dict[str, Any]]] = {}
    for pkg_id, info in registry.package_info.items():
        if pkg_id not in packages:
            continue
        facts: list[EntityFact] = info.get("entity_facts", [])
        for fact in facts:
            if fact.type not in catalog:
                continue
            sources = [t for t in fact.sources if t in enabled]
            own.setdefault(fact.type, []).append(fact_payload(fact, sources))
    out: dict[str, list[dict[str, Any]]] = {}
    for type_id in catalog.type_ids():
        seen: set[tuple[str, str]] = set()
        items: list[dict[str, Any]] = []
        for t in (type_id, *catalog.ancestors(type_id)):
            for item in own.get(t, []):
                key = (item["package"], item["id"])
                if key not in seen:
                    seen.add(key)
                    items.append(item)
        if items:
            out[type_id] = items
    return out
