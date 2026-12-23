"""Reglas del verificador para `entity_details` (F6c D1, ADR 0018).

- el tipo del dato y los de `neighbors.types` existen en el catálogo (el del paquete y el de sus
  dependencias, con los tipos heredados);
- el `id` de un dato es único en el paquete para cada tipo (aunque se reparta en varias
  entradas del mismo tipo);
- cada `from` es un transform del paquete o de un paquete del que depende;
- `neighbors.match` compila y es del subconjunto seguro (`details_spec.match_problem`).

La forma (una sola clase, `max` entre 1 y 50, `min_max` con `property`, `property_max` solo con
`min_max`…) ya la comprueba el JSON Schema al leer el manifiesto.
"""

from rastro_sdk.catalog import Catalog
from rastro_sdk.details_spec import EntityFact, entity_facts, match_problem
from rastro_sdk.loader import Package


def details_problems(
    pkg: Package, catalog: Catalog | None, transforms: set[str]
) -> tuple[list[EntityFact], list[str]]:
    """Los datos del paquete y sus problemas. `transforms`: ids del paquete y de sus depends."""
    facts = entity_facts(pkg)
    allowed = {pkg.id} | {d["id"] for d in pkg.manifest.get("depends", [])}
    problems: list[str] = []
    seen: set[tuple[str, str]] = set()
    for fact in facts:
        where = f"{pkg.id}: entity_details/{fact.type}/{fact.id}"
        if (fact.type, fact.id) in seen:
            problems.append(f"{where}: id repetido para el tipo {fact.type}")
        seen.add((fact.type, fact.id))
        neighbors = fact.data.get("neighbors") or {}
        if catalog is not None:
            for t in [fact.type, *neighbors.get("types", [])]:
                if t not in catalog:
                    problems.append(f"{where}: tipo de entidad desconocido {t}")
        for tid in fact.sources:
            if tid.split(".", 1)[0] not in allowed:
                problems.append(
                    f"{where}: from: {tid} es de otro paquete (solo del suyo o de sus depends)"
                )
            elif tid not in transforms:
                problems.append(f"{where}: from: {tid} no es un transform conocido")
        if "match" in neighbors and (why := match_problem(str(neighbors["match"]))):
            problems.append(f"{where}: neighbors.match: {why}")
    return facts, problems
