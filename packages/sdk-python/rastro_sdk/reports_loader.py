"""Importa los informes que declara un paquete en `package.yaml` (`reports:`), como los formatos.

Cada módulo se importa como `rastro_reports_<id>.reports.<módulo>`.
"""

import importlib

from rastro_sdk.errors import CatalogError
from rastro_sdk.loader import Package
from rastro_sdk.reports import ReportSpecError, ReportWriterSpec
from rastro_sdk.transforms_loader import _mount, _purge


def load_reports(pkg: Package) -> list[ReportWriterSpec]:
    """Los generadores de informe del paquete, en el orden del manifiesto. Lanza `CatalogError`."""
    modules: list[str] = pkg.manifest.get("reports", [])
    if not modules:
        return []
    base = f"rastro_reports_{pkg.id}"
    _purge(base)
    problems: list[str] = []
    specs: list[ReportWriterSpec] = []
    try:
        _mount(pkg, base, "reports")
        for rel in modules:
            name = f"{base}.reports.{rel.removeprefix('reports/').removesuffix('.py')}"
            where = f"{pkg.id}/{rel}"
            if not (pkg.path / rel).is_file():
                problems.append(f"{where}: no existe")
                continue
            try:
                mod = importlib.import_module(name)
            except ReportSpecError as exc:
                problems.append(f"{where}: {exc}")
                continue
            except Exception as exc:  # el error del paquete se informa, no tumba la carga
                problems.append(f"{where}: no se puede importar ({type(exc).__name__}: {exc})")
                continue
            found = [v for v in vars(mod).values() if isinstance(v, ReportWriterSpec)]
            if not found:
                problems.append(f"{where}: no define ningún informe")
            specs.extend(found)
    finally:
        _purge(base)
    seen: set[str] = set()
    for s in specs:
        if not s.id.startswith(f"{pkg.id}."):
            problems.append(f"{s.id}: el id debe empezar por el del paquete ({pkg.id}.)")
        if s.id in seen:
            problems.append(f"{s.id}: informe repetido")
        seen.add(s.id)
    if problems:
        raise CatalogError(problems)
    return specs
