"""Reglas del verificador de F6b-1 (D2 y D5): fuentes, conjuntos de datos y lo que los transforms
declaran de ellos.

- una fuente con `attribution_required` lleva `attribution`;
- cada conjunto valida (`datasets_spec`) y su analizador (y `urls_for_day` en `daily`) existe y
  tiene la forma del contrato;
- el `source_id` de cada transform es una fuente del paquete;
- los conjuntos que lee un transform existen y son de su paquete o de sus `depends`.
"""

from pathlib import Path

from rastro_sdk.datasets_spec import (
    DEFAULT_MAX_BYTES_CEILING,
    DatasetSpec,
    dataset_specs,
    function_problem,
    load_dataset_function,
)
from rastro_sdk.errors import CatalogError
from rastro_sdk.loader import Package, load_manifest
from rastro_sdk.transform import TransformSpec


def source_problems(pkg: Package) -> list[str]:
    return [
        f"{pkg.id}: sources/{s['id']}: attribution es obligatoria (attribution_required)"
        for s in pkg.manifest.get("sources", [])
        if s.get("attribution_required") and not s.get("attribution")
    ]


def dataset_problems(
    pkg: Package, *, max_bytes_ceiling: int = DEFAULT_MAX_BYTES_CEILING
) -> tuple[list[DatasetSpec], list[str]]:
    """Conjuntos válidos del paquete y los problemas (forma y funciones del analizador)."""
    try:
        specs = dataset_specs(pkg, max_bytes_ceiling=max_bytes_ceiling)
    except CatalogError as exc:
        return [], exc.problems
    problems: list[str] = []
    for spec in specs:
        refs = [("extractor" if spec.mode == "file" else "parser", spec.parser)]
        if spec.day_urls:
            refs.append(("day_urls", spec.day_urls))
        for kind, ref in refs:
            try:
                func = load_dataset_function(pkg, ref)
            except CatalogError as exc:
                problems += [f"datasets/{spec.name}: {kind}: {p}" for p in exc.problems]
                continue
            if problem := function_problem(func, ref, kind=kind):
                problems.append(f"{pkg.id}: datasets/{spec.name}: {kind}: {problem}")
    return specs, problems


def _declared_datasets(pkg: Package, extras: list[Path]) -> dict[str, set[str]]:
    """Ids completos de los conjuntos que puede leer: del paquete y de sus dependencias."""
    deps = {d["id"] for d in pkg.manifest.get("depends", [])}
    out: dict[str, set[str]] = {
        pkg.id: {f"{pkg.id}.{d['id']}" for d in pkg.manifest.get("datasets", [])}
    }
    for extra in extras:
        try:
            other = load_manifest(extra)
        except CatalogError:
            continue  # ya lo informa la carga del catálogo
        if other.id in deps:
            out[other.id] = {f"{other.id}.{d['id']}" for d in other.manifest.get("datasets", [])}
    return out


def transform_source_problems(
    pkg: Package, specs: list[TransformSpec], extras: list[Path]
) -> list[str]:
    sources = {s["id"] for s in pkg.manifest.get("sources", [])}
    readable = _declared_datasets(pkg, extras)
    allowed_pkgs = {pkg.id} | {d["id"] for d in pkg.manifest.get("depends", [])}
    problems: list[str] = []
    for s in specs:
        if s.source_id is not None and s.source_id not in sources:
            problems.append(f"{s.id}: source_id {s.source_id} no está en sources del paquete")
        for ds in s.datasets:
            owner = ds.split(".", 1)[0]
            if owner not in allowed_pkgs:
                problems.append(
                    f"{s.id}: datasets: {ds} es de otro paquete (solo del suyo o de sus depends)"
                )
            elif ds not in readable.get(owner, set()):
                problems.append(f"{s.id}: datasets: {ds} no está declarado en {owner}")
    return problems
