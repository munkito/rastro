"""Lo que un job de transform toma de su fuente y de sus conjuntos de datos (F6b-1 D2, D4 a D6).

- `source_of`: la entrada de `sources` del paquete (`@transform(source_id=...)`), para el
  User-Agent con contacto, los límites compartidos y la atribución de la procedencia.
- `datasets_for`: el lector `ctx.datasets`, limitado a los conjuntos que el transform declara y
  que siguen activos; sin conjuntos declarados, uno que todo lo rechaza.
- `QuotaJobFailed`: el error de job `source_quota` (docs/api/F6b-1.md §4).
"""

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.datasets.reader import DbDatasets
from rastro_api.core.datasets.registry import DatasetRegistry
from rastro_api.core.datasets.state import readable
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.core.transforms.remote import is_remote
from rastro_api.core.transforms.source_limits import SourceInfo, quota_message, spec_source
from rastro_api.db.base import get_engine
from rastro_api.db.dataset_models import Dataset
from rastro_api.settings import get_settings
from rastro_sdk import TransformSpec
from rastro_sdk.datasets import NoDatasets
from rastro_sdk.errors import QuotaExhausted


class QuotaJobFailed(Exception):
    """El job acaba con `error_code = source_quota` y `retry_after`."""

    def __init__(self, exc: QuotaExhausted) -> None:
        message, self.retry_after = quota_message(exc)
        super().__init__(message)


def source_of(registry: TransformRegistry, spec: TransformSpec) -> SourceInfo | None:
    if is_remote(spec) or not spec.source_id:
        return None
    try:
        package = registry.package_of(spec.id)
    except KeyError:
        return None
    return spec_source(registry.package_info, package, spec)


async def datasets_for(
    db: AsyncSession, registry: DatasetRegistry | None, spec: TransformSpec
) -> DbDatasets | NoDatasets:
    if not spec.datasets or registry is None or is_remote(spec):
        return NoDatasets("el transform no declara conjuntos de datos")
    on = await registry.package_enabled(db)
    rows = {
        r.id: r
        for r in (
            await db.scalars(select(Dataset).where(Dataset.id.in_(list(spec.datasets))))
        ).all()
    }
    active = []
    for dataset_id in spec.datasets:
        entry = registry.get(dataset_id)
        if entry and readable(entry, rows.get(dataset_id), package_on=on[entry.spec.package]):
            active.append(dataset_id)
    files_root = get_settings().dataset_files_dir or None
    return DbDatasets(get_engine(), registry, spec.datasets, active, files_root=files_root)


def dataset_parameters(reader: Any) -> dict[str, str]:
    """`dataset_generation_at` para la procedencia: la fecha de los datos leídos (la más
    antigua si leyó varios conjuntos)."""
    read = getattr(reader, "read_at", None) or {}
    if not read:
        return {}
    return {"dataset_generation_at": min(read.values()).isoformat()}
