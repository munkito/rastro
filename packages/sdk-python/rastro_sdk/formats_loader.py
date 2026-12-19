"""Importa los formatos que declara un paquete en `package.yaml` (`formats:`), como los transforms.

Cada módulo se importa como `rastro_formats_<id>.formats.<módulo>`. Un paquete que se vuelve a
cargar se importa de cero.
"""

import importlib

from rastro_sdk.errors import CatalogError
from rastro_sdk.formats import ExporterSpec, FormatSpecError, ImporterSpec
from rastro_sdk.loader import Package
from rastro_sdk.transforms_loader import _mount, _purge


def load_formats(pkg: Package) -> tuple[list[ImporterSpec], list[ExporterSpec]]:
    """Importadores y exportadores del paquete, en el orden del manifiesto. Lanza `CatalogError`."""
    modules: list[str] = pkg.manifest.get("formats", [])
    if not modules:
        return [], []
    base = f"rastro_formats_{pkg.id}"
    _purge(base)
    problems: list[str] = []
    imps: list[ImporterSpec] = []
    exps: list[ExporterSpec] = []
    try:
        _mount(pkg, base, "formats")
        for rel in modules:
            name = f"{base}.formats.{rel.removeprefix('formats/').removesuffix('.py')}"
            where = f"{pkg.id}/{rel}"
            if not (pkg.path / rel).is_file():
                problems.append(f"{where}: no existe")
                continue
            try:
                mod = importlib.import_module(name)
            except FormatSpecError as exc:
                problems.append(f"{where}: {exc}")
                continue
            except Exception as exc:  # el error del paquete se informa, no tumba la carga
                problems.append(f"{where}: no se puede importar ({type(exc).__name__}: {exc})")
                continue
            found_i = [v for v in vars(mod).values() if isinstance(v, ImporterSpec)]
            found_e = [v for v in vars(mod).values() if isinstance(v, ExporterSpec)]
            if not found_i and not found_e:
                problems.append(f"{where}: no define ningún importador ni exportador")
            imps.extend(found_i)
            exps.extend(found_e)
    finally:
        _purge(base)
    problems.extend(_spec_problems(pkg.id, imps, exps))
    if problems:
        raise CatalogError(problems)
    return imps, exps


def _spec_problems(pkg_id: str, imps: list[ImporterSpec], exps: list[ExporterSpec]) -> list[str]:
    out: list[str] = []
    for kind, specs in (("importador", imps), ("exportador", exps)):
        seen: set[str] = set()
        for s in specs:
            if not s.id.startswith(f"{pkg_id}."):
                out.append(f"{s.id}: el id debe empezar por el del paquete ({pkg_id}.)")
            if s.id in seen:
                out.append(f"{s.id}: {kind} repetido")
            seen.add(s.id)
    for s in imps:
        if s.needs_mapping and s.preview_func is None:
            out.append(f"{s.id}: pide mapeo y no tiene vista previa (@{s.parse.__name__}.preview)")
    return out
