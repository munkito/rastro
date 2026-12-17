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

    def __init__(self, catalog: Catalog, packages: list[str]) -> None:
        self._catalog = catalog
        self.packages = packages
        self.version = catalog.version
        self.etag = f'"{catalog.version}"'
        self.payload = json.dumps(
            {"version": catalog.version, "types": catalog.entity_types()},
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode()
        self._icons: dict[str, bytes] = {}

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
    catalog = load_catalog(dirs)
    ids = [load_manifest(d).id for d in dirs]
    log.info("catalog.loaded", packages=ids, types=len(catalog), version=catalog.version)
    return CatalogService(catalog, ids)
