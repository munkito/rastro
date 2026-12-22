"""Conjuntos de datos declarados por los paquetes de `plugins/` (F6b-1 D2, ADR 0015).

Se cargan una vez al arrancar (API y worker), como los transforms: solo los paquetes de
`plugins/` pueden declarar conjuntos (los instalables desde la web no, F6 · E5). Qué está activo
se decide en cada consulta (`state.py`): paquete encendido, interruptor propio y
`RASTRO_DATASETS`.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.catalog.service import default_plugins_dir
from rastro_api.core.transforms.source_limits import SourceInfo, source_from_manifest
from rastro_api.db.dataset_models import Dataset
from rastro_api.db.transform_models import PackageState
from rastro_api.logging_setup import log
from rastro_sdk.datasets_spec import DatasetSpec, dataset_specs
from rastro_sdk.errors import CatalogError
from rastro_sdk.loader import discover_packages, load_manifest


@dataclass(frozen=True)
class DatasetEntry:
    spec: DatasetSpec
    package_dir: Path
    package_default: bool  # `enabled_by_default` del paquete
    source: SourceInfo

    @property
    def id(self) -> str:
        return self.spec.id


class DatasetRegistry:
    def __init__(self, entries: list[DatasetEntry]) -> None:
        self._entries = {e.id: e for e in sorted(entries, key=lambda e: (e.spec.package, e.id))}

    def __len__(self) -> int:
        return len(self._entries)

    def __iter__(self) -> Iterator[DatasetEntry]:
        return iter(self._entries.values())

    def get(self, dataset_id: str) -> DatasetEntry | None:
        return self._entries.get(dataset_id)

    def ids(self) -> list[str]:
        return list(self._entries)

    async def package_enabled(self, db: AsyncSession) -> dict[str, bool]:
        rows = dict((await db.execute(select(PackageState.id, PackageState.enabled))).all())
        return {e.spec.package: bool(rows.get(e.spec.package, e.package_default)) for e in self}

    async def sync_rows(self, db: AsyncSession) -> None:
        """Crea la fila de estado de cada conjunto que aún no la tenga (no confirma)."""
        if not self._entries:
            return
        values = [{"id": e.id, "package_id": e.spec.package} for e in self]
        await db.execute(insert(Dataset).values(values).on_conflict_do_nothing())


def load_dataset_registry(
    plugins_dir: Path | str | None = None, *, max_bytes_ceiling: int = 64 * 1024 * 1024
) -> DatasetRegistry:
    """Lee la sección `datasets` de cada paquete. Un paquete con conjuntos inválidos no tumba el
    arranque: se registra y sus conjuntos no se cargan (el verificador ya lo habría rechazado)."""
    root = Path(plugins_dir) if plugins_dir else default_plugins_dir()
    entries: list[DatasetEntry] = []
    for d in discover_packages(root):
        try:
            pkg = load_manifest(d)
            specs = dataset_specs(pkg, max_bytes_ceiling=max_bytes_ceiling)
        except CatalogError as exc:
            log.error("datasets.package_invalid", package=d.name, problems=exc.problems[:5])
            continue
        sources = {str(s["id"]): s for s in pkg.manifest.get("sources", [])}
        default = bool(pkg.manifest.get("enabled_by_default", True))
        for spec in specs:
            source = source_from_manifest(pkg.id, sources[spec.source])
            entries.append(DatasetEntry(spec, d, default, source))
    registry = DatasetRegistry(entries)
    log.info("datasets.loaded", datasets=len(registry))
    return registry
