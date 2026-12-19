"""Verificador de contrato de un paquete (`rastro-sdk verify`).

Comprueba el manifiesto, los tipos de entidad, los iconos, los transforms (que importan, que sus
ids son del paquete y que sus tipos de entrada y salida existen), los formatos de importación y
exportación, los informes y el tamaño de los ficheros.
"""

from dataclasses import dataclass, field
from pathlib import Path

from rastro_sdk.catalog import Catalog
from rastro_sdk.errors import CatalogError
from rastro_sdk.formats_loader import load_formats
from rastro_sdk.loader import Package, load_catalog, load_manifest
from rastro_sdk.reports_loader import load_reports
from rastro_sdk.transforms_loader import load_transforms

MAX_LINES = 550
CODE_SUFFIXES = {".py", ".ts", ".tsx", ".js", ".jsx", ".sh"}
SKIP_DIRS = {"__pycache__", "node_modules", ".venv", ".mypy_cache", ".pytest_cache"}


@dataclass
class VerifyReport:
    package: Package | None = None
    types: int = 0
    transforms: int = 0
    formats: int = 0
    reports: int = 0
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def _size_problems(root: Path) -> list[str]:
    out = []
    for path in sorted(root.rglob("*")):
        if path.suffix not in CODE_SUFFIXES or SKIP_DIRS & set(path.parts) or not path.is_file():
            continue
        with path.open(encoding="utf-8", errors="replace") as fh:
            lines = sum(1 for _ in fh)
        if lines > MAX_LINES:
            out.append(f"{path.relative_to(root)}: {lines} líneas (máximo {MAX_LINES})")
    return out


def verify_package(path: Path, with_packages: list[Path] | None = None) -> VerifyReport:
    """Verifica un paquete. `with_packages` aporta tipos de los que depende (p. ej. `core`)."""
    report = VerifyReport()
    try:
        report.package = load_manifest(path)
    except CatalogError as exc:
        report.problems.extend(exc.problems)
        return report
    extras = [Path(p) for p in (with_packages or [])]
    for dep in report.package.manifest.get("depends", []):
        if dep["id"] not in {load_manifest(p).id for p in extras}:
            report.problems.append(f"depende de {dep['id']}: indica su ruta con --with")
    if not (path / "tests").is_dir():
        report.problems.append("falta la carpeta tests/ (obligatoria)")
    catalog: Catalog | None = None
    try:
        catalog = load_catalog([*extras, path], strict_root=bool(extras) or _has_types(path))
        report.types = catalog.count_for_package(report.package.id)
    except CatalogError as exc:
        report.problems.extend(exc.problems)
    report.problems.extend(_transform_problems(report, catalog))
    report.problems.extend(_format_problems(report))
    report.problems.extend(_report_problems(report))
    report.problems.extend(_size_problems(path))
    return report


def _has_types(path: Path) -> bool:
    return any((path / "entities").glob("*.yaml"))


def _transform_problems(report: VerifyReport, catalog: Catalog | None) -> list[str]:
    assert report.package is not None
    try:
        specs = load_transforms(report.package)
    except CatalogError as exc:
        return exc.problems
    report.transforms = len(specs)
    if catalog is None:
        return []
    return [
        f"{s.id}: tipo de entidad desconocido {t}"
        for s in specs
        for t in (*s.inputs, *s.outputs)
        if t not in catalog
    ]


def _format_problems(report: VerifyReport) -> list[str]:
    assert report.package is not None
    try:
        imps, exps = load_formats(report.package)
    except CatalogError as exc:
        return exc.problems
    report.formats = len(imps) + len(exps)
    return []


def _report_problems(report: VerifyReport) -> list[str]:
    assert report.package is not None
    try:
        specs = load_reports(report.package)
    except CatalogError as exc:
        return exc.problems
    report.reports = len(specs)
    return []
