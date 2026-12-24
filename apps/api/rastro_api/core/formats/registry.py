"""Formatos de importación y exportación instalados (F4a, ADR 0010). Se cargan al arrancar."""

from pathlib import Path

from rastro_api.core.catalog.service import default_plugins_dir
from rastro_api.logging_setup import log
from rastro_sdk.errors import CatalogError
from rastro_sdk.formats import ExporterSpec, ImporterSpec
from rastro_sdk.formats_loader import load_formats
from rastro_sdk.loader import discover_packages, load_manifest


class FormatRegistry:
    def __init__(
        self,
        importers: list[ImporterSpec],
        exporters: list[ExporterSpec],
        root: Path | None = None,
    ) -> None:
        self.root = root  # carpeta de los paquetes: el hijo de la importación los carga de ahí
        self.importers = {s.id: s for s in importers}
        self.exporters = {s.id: s for s in exporters}
        for kind, items, specs in (
            ("importador", self.importers, importers),
            ("exportador", self.exporters, exporters),
        ):
            if len(items) != len(specs):
                raise CatalogError([f"{kind} con id repetido entre paquetes"])

    def importer_for(self, filename: str) -> ImporterSpec | None:
        """El importador cuya extensión más larga coincide con el final del nombre."""
        name = filename.lower()
        best: tuple[int, ImporterSpec] | None = None
        for spec in self.importers.values():
            for ext in spec.extensions:
                if name.endswith(ext) and (best is None or len(ext) > best[0]):
                    best = (len(ext), spec)
        return best[1] if best else None


def load_format_registry(plugins_dir: Path | str | None = None) -> FormatRegistry:
    root = Path(plugins_dir) if plugins_dir else default_plugins_dir()
    imps: list[ImporterSpec] = []
    exps: list[ExporterSpec] = []
    for d in discover_packages(root):
        i, e = load_formats(load_manifest(d))
        imps += i
        exps += e
    registry = FormatRegistry(imps, exps, root)
    log.info(
        "formats.loaded", importers=sorted(registry.importers), exporters=sorted(registry.exporters)
    )
    return registry
