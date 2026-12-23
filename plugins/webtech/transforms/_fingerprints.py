"""Lectura de las huellas de `webtech.fingerprints` y `webtech.fingerprints_rz` (sin red), con
caché por generación.

Van en dos conjuntos porque uno admite como mucho 20 URL y las huellas son 28 ficheros. El
analizador (`datasets/fingerprints.py`) las guarda en trozos `fp:NNNN` y un `index` con el número
de trozos (el lector solo da `get(clave)`); las categorías, en el primero. Se leen una vez por
generación y proceso. Sin el primero no hay comparación (`DatasetNotReady`); sin el segundo se
sigue con aviso (faltan las tecnologías de r a z).
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from rastro_sdk.datasets import DatasetNotReady

DATASET = "webtech.fingerprints"
DATASET_RZ = "webtech.fingerprints_rz"
DATASETS = (DATASET, DATASET_RZ)
MAX_CHUNKS = 1_000


@dataclass(frozen=True)
class Fingerprints:
    generation_at: datetime
    techs: tuple[dict[str, Any], ...]
    categories: dict[int, str]
    stale: bool = False
    missing: tuple[str, ...] = ()


_cache: dict[tuple[str, ...], Fingerprints] = {}


def _int(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


async def _techs(ctx: Any, dataset_id: str) -> list[dict[str, Any]] | None:
    index = await ctx.datasets.get(dataset_id, "index")
    if index is None:
        return None
    chunks = min(max(_int(index.data.get("chunks")), 0), MAX_CHUNKS)
    out: list[dict[str, Any]] = []
    for n in range(chunks):
        rec = await ctx.datasets.get(dataset_id, f"fp:{n:04d}")
        items = rec.data.get("t") if rec is not None else None
        if isinstance(items, list):
            out += [t for t in items if isinstance(t, dict) and isinstance(t.get("n"), str)]
    return out


async def _categories(ctx: Any) -> dict[int, str]:
    rec = await ctx.datasets.get(DATASET, "categories")
    raw = rec.data.get("c") if rec is not None else None
    return {
        int(k): v
        for k, v in (raw.items() if isinstance(raw, dict) else [])
        if isinstance(k, str) and k.isdigit() and len(k) <= 6 and isinstance(v, str)
    }


async def load(ctx: Any) -> Fingerprints:
    """Huellas de las generaciones vigentes. `DatasetNotReady` si el primero no está."""
    statuses = [await ctx.datasets.status(d) for d in DATASETS]
    ready = [s for s in statuses if s.ready and s.generation_at is not None]
    if not ready or ready[0].id != DATASET:
        raise DatasetNotReady(DATASET)
    key = tuple(f"{s.id}@{s.generation_at.isoformat()}" for s in ready if s.generation_at)
    stale = any(s.stale for s in ready)
    missing = tuple(d for d in DATASETS if d not in {s.id for s in ready})
    cached = _cache.get(key)
    if cached is not None:
        return Fingerprints(cached.generation_at, cached.techs, cached.categories, stale, missing)
    techs: list[dict[str, Any]] = []
    for s in ready:
        found = await _techs(ctx, s.id)
        if found is None and s.id == DATASET:
            raise DatasetNotReady(DATASET)
        techs += found or []
    when = min(s.generation_at for s in ready if s.generation_at)
    result = Fingerprints(when, tuple(techs), await _categories(ctx), stale, missing)
    _cache.clear()  # solo la generación vigente
    _cache[key] = result
    return result
