"""Carga de paquetes (`package.yaml` + `entities/*.yaml`) desde disco."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from rastro_sdk.catalog import Catalog
from rastro_sdk.catalog_build import RawType, build_catalog
from rastro_sdk.errors import CatalogError
from rastro_sdk.schemas import schema_problems

SUPPORTED_CONTRACT = 1


@dataclass(frozen=True)
class Package:
    id: str
    version: str
    path: Path
    manifest: dict[str, Any]


def _read_yaml(path: Path) -> Any:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        raise CatalogError([f"{path}: YAML ilegible ({exc})"]) from exc


def load_manifest(package_dir: Path) -> Package:
    """Lee y valida `package.yaml`. Lanza `CatalogError`."""
    path = package_dir / "package.yaml"
    if not path.is_file():
        raise CatalogError([f"{package_dir}: falta package.yaml"])
    data = _read_yaml(path)
    problems = schema_problems("package", data)
    if not problems and data["contract"] != SUPPORTED_CONTRACT:
        problems.append(
            f"contract: el paquete usa {data['contract']} y el núcleo admite {SUPPORTED_CONTRACT}"
        )
    if problems:
        raise CatalogError([f"{path}: {p}" for p in problems])
    return Package(data["id"], data["version"], package_dir, data)


def load_raw_types(package: Package) -> list[RawType]:
    """Tipos crudos de `entities/*.yaml`. Cada fichero es una lista de tipos."""
    out: list[RawType] = []
    problems: list[str] = []
    for path in sorted((package.path / "entities").glob("*.yaml")):
        rel = f"{package.id}/entities/{path.name}"
        try:
            items = _read_yaml(path)
        except CatalogError as exc:
            problems.extend(exc.problems)
            continue
        if items is None:
            continue
        if not isinstance(items, list):
            problems.append(f"{rel}: debe ser una lista de tipos")
            continue
        out.extend(RawType(item, package.id, package.path, rel) for item in items)
    if problems:
        raise CatalogError(problems)
    return out


def load_catalog(package_dirs: list[Path], *, strict_root: bool = True) -> Catalog:
    """Carga y valida los tipos de una o varias rutas de paquete en un único catálogo."""
    raw: list[RawType] = []
    seen: dict[str, Path] = {}
    problems: list[str] = []
    for d in package_dirs:
        try:
            pkg = load_manifest(Path(d))
            if pkg.id in seen:
                problems.append(f"paquete {pkg.id} repetido ({seen[pkg.id]} y {d})")
                continue
            seen[pkg.id] = Path(d)
            raw.extend(load_raw_types(pkg))
        except CatalogError as exc:
            problems.extend(exc.problems)
    if problems:
        raise CatalogError(problems)
    return build_catalog(raw, strict_root=strict_root)


def discover_packages(plugins_dir: Path) -> list[Path]:
    """Subcarpetas de `plugins_dir` con `package.yaml`, en orden alfabético."""
    if not plugins_dir.is_dir():
        return []
    return sorted(p for p in plugins_dir.iterdir() if (p / "package.yaml").is_file())
