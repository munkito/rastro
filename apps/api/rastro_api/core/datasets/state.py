"""Estado efectivo de un conjunto de datos (docs/api/F6b-1.md §2.1), compartido por la
administración, el barrido del worker y el lector de los transforms."""

from datetime import UTC, datetime, timedelta

from rastro_api.core.datasets.registry import DatasetEntry
from rastro_api.db.dataset_models import Dataset

STALE_INTERVALS = 3


def own_enabled(entry: DatasetEntry, row: Dataset | None) -> bool:
    """El interruptor propio: el del admin o, si no lo tocó, `enabled_by_default`."""
    if row is not None and row.enabled is not None:
        return bool(row.enabled)
    return entry.spec.enabled_by_default


def off_reason(
    entry: DatasetEntry, row: Dataset | None, *, package_on: bool, datasets_on: bool
) -> str | None:
    """Por qué está apagado (`package_disabled`, `switched_off`, `datasets_off`) o None."""
    if not package_on:
        return "package_disabled"
    if not own_enabled(entry, row):
        return "switched_off"
    if not datasets_on:
        return "datasets_off"
    return None


def readable(entry: DatasetEntry, row: Dataset | None, *, package_on: bool) -> bool:
    """Un transform puede leerlo: paquete encendido e interruptor propio (con
    `RASTRO_DATASETS=off` se sigue leyendo lo ya descargado: solo se para la descarga)."""
    return package_on and own_enabled(entry, row)


def is_stale(row: Dataset | None, refresh_seconds: int, now: datetime | None = None) -> bool:
    if row is None or row.generation_at is None:
        return False
    now = now or datetime.now(UTC)
    last = row.last_success_at or row.generation_at
    return now - last > timedelta(seconds=STALE_INTERVALS * refresh_seconds)


def state_of(
    entry: DatasetEntry,
    row: Dataset | None,
    *,
    package_on: bool,
    datasets_on: bool,
    now: datetime | None = None,
) -> str:
    """`off`, `never`, `running`, `failed`, `stale` u `ok`."""
    if off_reason(entry, row, package_on=package_on, datasets_on=datasets_on):
        return "off"
    if row is not None and row.status == "running":
        return "running"
    if row is None or row.generation_at is None:
        return "failed" if row is not None and row.status == "failed" else "never"
    if row.status == "failed":
        return "failed"
    if is_stale(row, entry.spec.refresh_seconds, now):
        return "stale"
    return "ok"
