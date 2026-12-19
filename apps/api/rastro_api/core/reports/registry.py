"""Generadores de informe instalados (F4b). Se cargan al arrancar, como los formatos."""

from pathlib import Path

from rastro_api.core.catalog.service import default_plugins_dir
from rastro_api.logging_setup import log
from rastro_sdk.errors import CatalogError
from rastro_sdk.loader import discover_packages, load_manifest
from rastro_sdk.reports import ReportWriterSpec
from rastro_sdk.reports_loader import load_reports


class ReportRegistry:
    def __init__(self, writers: list[ReportWriterSpec]) -> None:
        self.writers = {s.id: s for s in writers}
        if len(self.writers) != len(writers):
            raise CatalogError(["informe con id repetido entre paquetes"])


def load_report_registry(plugins_dir: Path | str | None = None) -> ReportRegistry:
    root = Path(plugins_dir) if plugins_dir else default_plugins_dir()
    writers: list[ReportWriterSpec] = []
    for d in discover_packages(root):
        writers += load_reports(load_manifest(d))
    registry = ReportRegistry(writers)
    log.info("reports.loaded", writers=sorted(registry.writers))
    return registry
