"""Catálogo resuelto en memoria: tipos, herencia, aplicabilidad de transforms e iconos."""

import json
from pathlib import Path

from rastro_api.logging_setup import log
from rastro_sdk.catalog import Catalog
from rastro_sdk.errors import CatalogError
from rastro_sdk.loader import discover_packages, load_catalog, load_manifest


def default_plugins_dir() -> Path:
    """La carpeta `plugins` del repo (o de la imagen: `/app/plugins`)."""
    return Path(__file__).resolve().parents[5] / "plugins"


class CatalogService:
    """Solo lectura. Se construye una vez al arrancar y se comparte entre peticiones."""

    def __init__(
        self, catalog: Catalog, packages: list[str], generation: int | None = None
    ) -> None:
        self._catalog = catalog
        self.packages = packages
        # generación de la BD con la que se cargó (F6 · E5); None: sin paquetes instalados
        # cargados de la BD (pruebas), no se comprueba al escribir en un grafo
        self.generation = generation
        self.version = catalog.version
        self.etag = f'"{catalog.version}"'
        self.payload = json.dumps(
            {"version": catalog.version, "types": catalog.entity_types()},
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode()
        self._icons: dict[str, bytes] = {}

    @property
    def catalog(self) -> Catalog:
        """El catálogo del SDK (lo que piden sus validadores, como `validate_machine`)."""
        return self._catalog

    def __len__(self) -> int:
        return len(self._catalog)

    def __contains__(self, type_id: object) -> bool:
        return type_id in self._catalog

    def type_ids(self) -> list[str]:
        return self._catalog.ids()

    def get(self, type_id: str) -> dict[str, object] | None:
        t = self._catalog.get(type_id)
        return t.data if t else None

    def ancestors(self, type_id: str) -> list[str]:
        return self._catalog.ancestors(type_id)

    def is_ancestor(self, ancestor_id: str, type_id: str) -> bool:
        """`ancestor_id` es antepasado estricto de `type_id`."""
        return self._catalog.is_ancestor(ancestor_id, type_id)

    def applicable_types(self, input_type_id: str) -> list[str]:
        """Tipos a los que se aplica un transform sobre `input_type_id` (F1-03)."""
        return self._catalog.applicable_types(input_type_id)

    def transform_applies(self, input_type_id: str, entity_type_id: str) -> bool:
        """Un transform sobre DNSName aplica a MXRecord; uno sobre Unknown, a todo (F1-03)."""
        return self._catalog.applies_to(input_type_id, entity_type_id)

    def package_of(self, type_id: str) -> str | None:
        t = self._catalog.get(type_id)
        return t.package_id if t else None

    def count_for_package(self, package_id: str) -> int:
        return self._catalog.count_for_package(package_id)

    def preload_icons(self) -> None:
        """Lee ya todos los iconos (los de los paquetes instalados viven en una carpeta temporal
        que se borra en cuanto se carga el catálogo)."""
        for type_id in self._catalog.ids():
            self.icon_svg(type_id)

    def icon_svg(self, type_id: str) -> bytes | None:
        """El SVG del tipo, leído del paquete la primera vez. None si el tipo no existe."""
        if type_id in self._icons:
            return self._icons[type_id]
        t = self._catalog.get(type_id)
        if t is None:
            return None
        self._icons[type_id] = data = t.icon_path.read_bytes()
        return data


def load_catalog_service(plugins_dir: Path | str | None = None) -> CatalogService:
    """Carga todos los paquetes de `plugins_dir`. Lanza `CatalogError` si algo no valida."""
    root = Path(plugins_dir) if plugins_dir else default_plugins_dir()
    dirs = discover_packages(root)
    if not dirs:
        raise CatalogError([f"{root}: no hay ningún paquete (carpeta con package.yaml)"])
    return catalog_from_dirs(dirs)


def catalog_from_dirs(dirs: list[Path], generation: int | None = None) -> CatalogService:
    """El catálogo de estas carpetas de paquete. Lanza `CatalogError` si algo no valida."""
    catalog = load_catalog(dirs)
    ids = [load_manifest(d).id for d in dirs]
    log.info("catalog.loaded", packages=ids, types=len(catalog), version=catalog.version)
    return CatalogService(catalog, ids, generation)
