"""Verificador de contrato de un paquete (`rastro-sdk verify`).

Comprueba el manifiesto, los tipos de entidad, los iconos, los transforms (que importan, que sus
ids son del paquete y que sus tipos de entrada y salida existen), los formatos de importación y
exportación, los informes, las machines (`machines/*.yaml`: forma y validador semántico, contra
los transforms del paquete y de los de `--with`), las fuentes y los conjuntos de datos (F6b-1,
`verify_datasets`), los datos por tipo de entidad (F6c, `verify_details`) y el tamaño de los
ficheros.

Una dependencia que no se pasa con `--with` se busca en la carpeta hermana con su id (así
`rastro-sdk verify plugins/infra` encuentra `plugins/core`).
"""

import re
from dataclasses import dataclass, field
from pathlib import Path

from rastro_sdk.catalog import Catalog
from rastro_sdk.errors import CatalogError
from rastro_sdk.formats_loader import load_formats
from rastro_sdk.loader import Package, load_catalog, load_manifest
from rastro_sdk.machines.load import load_machine
from rastro_sdk.machines.model import MachineDef, MachineError, Problem, TransformInfo, blocking
from rastro_sdk.machines.validate import validate_machine
from rastro_sdk.reports_loader import load_reports
from rastro_sdk.transform import TransformSpec
from rastro_sdk.transforms_loader import load_transforms
from rastro_sdk.verify_datasets import dataset_problems, source_problems, transform_source_problems
from rastro_sdk.verify_details import details_problems
from rastro_sdk.verify_keys import key_problems

MAX_LINES = 550
CODE_SUFFIXES = {".py", ".ts", ".tsx", ".js", ".jsx", ".sh"}
SKIP_DIRS = {"__pycache__", "node_modules", ".venv", ".mypy_cache", ".pytest_cache"}
# Igual que en los paquetes instalables (`package_archive.ALLOWED`).
MACHINE_FILE = re.compile(r"^[a-z0-9][a-z0-9_-]*\.yaml$")


@dataclass
class VerifyReport:
    package: Package | None = None
    types: int = 0
    transforms: int = 0
    formats: int = 0
    reports: int = 0
    machines: int = 0
    datasets: int = 0
    details: int = 0  # datos de entity_details (F6c)
    problems: list[str] = field(default_factory=list)
    specs: list[TransformSpec] = field(default_factory=list, repr=False)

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
    given = {load_manifest(p).id for p in extras}
    for dep in report.package.manifest.get("depends", []):
        if dep["id"] in given:
            continue
        sibling = path.parent / dep["id"]
        if (sibling / "package.yaml").is_file() and load_manifest(sibling).id == dep["id"]:
            extras.append(sibling)
        else:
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
    report.problems.extend(source_problems(report.package))
    report.problems.extend(key_problems(report.package))
    specs, problems = dataset_problems(report.package)
    report.datasets = len(specs)
    report.problems.extend(problems)
    report.problems.extend(transform_source_problems(report.package, report.specs, extras))
    report.problems.extend(_format_problems(report))
    report.problems.extend(_report_problems(report))
    report.problems.extend(_machine_problems(report, catalog, extras))
    report.problems.extend(_details_problems(report, catalog, extras))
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
    report.specs = specs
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


def _details_problems(
    report: VerifyReport, catalog: Catalog | None, extras: list[Path]
) -> list[str]:
    assert report.package is not None
    pkg = report.package
    if not pkg.manifest.get("entity_details"):
        return []
    deps = {d["id"] for d in pkg.manifest.get("depends", [])}
    dep_dirs = [e for e in extras if load_manifest(e).id in deps]
    known, problems = _known_transforms(report, dep_dirs)
    facts, more = details_problems(pkg, catalog, set(known))
    report.details = len(facts)
    return problems + more


def _machine_files(root: Path) -> tuple[list[Path], list[str]]:
    folder = root / "machines"
    if not folder.is_dir():
        return [], []
    files, problems = [], []
    for path in sorted(folder.rglob("*")):
        rel = path.relative_to(folder)
        if any(part.startswith(".") for part in rel.parts) or SKIP_DIRS & set(rel.parts):
            continue
        if path.is_dir():
            continue
        if len(rel.parts) == 1 and MACHINE_FILE.fullmatch(path.name):
            files.append(path)
        else:
            problems.append(
                f"machines/{rel.as_posix()}: fichero no admitido (solo machines/*.yaml)"
            )
    return files, problems


def _known_transforms(
    report: VerifyReport, extras: list[Path]
) -> tuple[dict[str, TransformInfo], list[str]]:
    specs = list(report.specs)
    problems: list[str] = []
    for extra in extras:
        try:
            specs.extend(load_transforms(load_manifest(extra)))
        except CatalogError as exc:
            problems.extend(exc.problems)
    return {s.id: TransformInfo.from_spec(s) for s in specs}, problems


def _machine_problems(
    report: VerifyReport, catalog: Catalog | None, extras: list[Path]
) -> list[str]:
    assert report.package is not None
    pkg = report.package
    files, out = _machine_files(pkg.path)
    report.machines = len(files)
    if not files:
        return out
    transforms, extra_problems = _known_transforms(report, extras)
    out.extend(extra_problems)
    seen: dict[str, str] = {}
    for path in files:
        where = f"{pkg.id}/machines/{path.name}"
        problems: list[Problem]
        try:
            defn: MachineDef = load_machine(path.read_bytes(), source=pkg.id)
        except MachineError as exc:
            problems = exc.problems
        else:
            problems = []
            if defn.id in seen:
                line, col = defn.where("id")
                msg = f"el id {defn.id} ya está en {seen[defn.id]}"
                problems.append(Problem("id", line, col, "duplicate_id", msg))
            seen.setdefault(defn.id, path.name)
            if catalog is not None:
                problems += blocking(validate_machine(defn, catalog, transforms))
        out.extend(f"{where}:{p.line}:{p.col}: {p.code}: {p.message}" for p in problems)
    return out
