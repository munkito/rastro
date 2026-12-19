"""Importa los transforms que declara un paquete en `package.yaml` (`transforms:`).

Cada paquete se importa como `rastro_plugin_<id>.transforms.<módulo>`, así que sus módulos pueden
importarse entre sí con imports relativos. Un paquete que se vuelve a cargar se importa de cero.
"""

import importlib
import importlib.util
import sys
import types

from rastro_sdk.errors import CatalogError
from rastro_sdk.loader import Package
from rastro_sdk.transform import ATTR, TransformSpec, TransformSpecError


def _purge(base: str) -> None:
    for name in [m for m in sys.modules if m == base or m.startswith(base + ".")]:
        del sys.modules[name]


def _mount(pkg: Package, base: str, folder: str = "transforms") -> None:
    if base not in sys.modules:
        root = types.ModuleType(base)
        root.__path__ = [str(pkg.path)]
        sys.modules[base] = root
    tdir = pkg.path / folder
    init = tdir / "__init__.py"
    name = f"{base}.{folder}"
    if not init.is_file():  # sin __init__.py: un paquete vacío que apunta a la carpeta
        mod = types.ModuleType(name)
        mod.__path__ = [str(tdir)]
        sys.modules[name] = mod
        return
    spec = importlib.util.spec_from_file_location(
        name, init, submodule_search_locations=[str(tdir)]
    )
    if spec is None or spec.loader is None:
        raise CatalogError([f"{pkg.id}: no se puede importar {folder}/"])
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)


def load_transforms(pkg: Package) -> list[TransformSpec]:
    """Transforms del paquete, en el orden del manifiesto. Lanza `CatalogError`."""
    modules: list[str] = pkg.manifest.get("transforms", [])
    if not modules:
        return []
    base = f"rastro_plugin_{pkg.id}"
    _purge(base)
    problems: list[str] = []
    specs: list[TransformSpec] = []
    try:
        _mount(pkg, base)
        for rel in modules:
            name = f"{base}.transforms.{rel.removeprefix('transforms/').removesuffix('.py')}"
            where = f"{pkg.id}/{rel}"
            if not (pkg.path / rel).is_file():
                problems.append(f"{where}: no existe")
                continue
            try:
                mod = importlib.import_module(name)
            except TransformSpecError as exc:
                problems.append(f"{where}: {exc}")
                continue
            except Exception as exc:  # el error del paquete se informa, no tumba la carga
                problems.append(f"{where}: no se puede importar ({type(exc).__name__}: {exc})")
                continue
            found = [getattr(v, ATTR) for v in vars(mod).values() if hasattr(v, ATTR)]
            if not found:
                problems.append(f"{where}: no define ningún transform")
            specs.extend(found)
    finally:
        _purge(base)
    seen: set[str] = set()
    for s in specs:
        if not s.id.startswith(f"{pkg.id}."):
            problems.append(f"{s.id}: el id debe empezar por el del paquete ({pkg.id}.)")
        if s.id in seen:
            problems.append(f"{s.id}: id repetido")
        seen.add(s.id)
    if problems:
        raise CatalogError(problems)
    return specs
