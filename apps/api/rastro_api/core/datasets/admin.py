"""Servicio de la administración de conjuntos de datos (docs/api/F6b-1.md §2). Solo lo usa el
router `admin_datasets`; la auditoría va aquí, sin valores de registros ni de settings de texto."""

import math
from datetime import UTC, datetime, timedelta
from typing import Any

from arq.connections import ArqRedis
from redis.asyncio import Redis
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.audit.log import record
from rastro_api.core.datasets.registry import DatasetEntry, DatasetRegistry
from rastro_api.core.datasets.state import is_stale, off_reason, own_enabled, state_of
from rastro_api.core.transforms.source_limits import source_from_manifest
from rastro_api.db.dataset_models import Dataset, DatasetName, DatasetPartition, DatasetRecordRow
from rastro_api.db.models import User
from rastro_sdk.transform import SETTING_TYPES

JOB_NAME = "refresh_dataset"
REFRESH_EVERY = 60  # «Actualizar ahora»: como mucho una por minuto y conjunto


class AdminError(Exception):
    def __init__(self, status: int, detail: str, **extra: Any) -> None:
        self.status, self.detail, self.extra = status, detail, extra
        super().__init__(detail)

    def body(self) -> dict[str, Any]:
        return {"detail": self.detail, **self.extra}


def job_id(dataset_id: str) -> str:
    return f"dataset:{dataset_id}"


def _iso(value: datetime | None) -> str | None:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z") if value else None


def _settings_out(entry: DatasetEntry, row: Dataset | None) -> list[dict[str, Any]]:
    current = (row.settings if row else None) or {}
    out = []
    for name, decl in entry.spec.settings.items():
        default = decl.get("default")
        out.append(
            {
                "name": name,
                "type": decl["type"],
                "default": default,
                "value": current.get(name, default),
                "description": str(decl.get("description", "")),
            }
        )
    return out


async def _partitions(db: AsyncSession, entry: DatasetEntry, row: Dataset | None) -> Any:
    if entry.spec.mode != "daily":
        return None
    rows = (
        await db.execute(
            select(DatasetPartition.status, func.count(), func.min(DatasetPartition.partition),
                   func.max(DatasetPartition.partition))
            .where(DatasetPartition.dataset_id == entry.id)
            .group_by(DatasetPartition.status)
        )
    ).all()  # fmt: skip
    counts = {s: int(n) for s, n, _, _ in rows}
    settings = {**entry.spec.settings_defaults(), **((row.settings if row else None) or {})}
    oks = [(lo, hi) for s, _, lo, hi in rows if s in ("ok", "empty")]
    return {
        "ok": counts.get("ok", 0),
        "empty": counts.get("empty", 0),
        "failed": counts.get("failed", 0),
        "pending": counts.get("pending", 0) + counts.get("running", 0),
        "oldest": min((lo for lo, _ in oks), default=None),
        "newest": max((hi for _, hi in oks), default=None),
        "backfill_days": settings.get("backfill_days", 90),
    }


async def dataset_out(
    db: AsyncSession, entry: DatasetEntry, row: Dataset | None, *, package_on: bool,
    datasets_on: bool,
) -> dict[str, Any]:  # fmt: skip
    spec, src = entry.spec, entry.source
    never = row is None or row.generation_at is None
    return {
        "id": entry.id,
        "package": spec.package,
        "package_enabled": package_on,
        "display_name": spec.display_name,
        "display_name_en": spec.display_name_en,
        "description": spec.description,
        "source": {
            "id": src.id,
            "license": src.license,
            "attribution": src.attribution,
            "user_agent": src.user_agent,
        },
        "mode": spec.mode,
        "refresh_seconds": spec.refresh_seconds,
        "max_bytes": spec.max_bytes,
        "max_records": spec.max_records,
        "enabled": own_enabled(entry, row),
        "enabled_by_default": spec.enabled_by_default,
        "switch": not spec.enabled_by_default,
        "state": state_of(entry, row, package_on=package_on, datasets_on=datasets_on),
        "status": row.status if row else "idle",
        "generation": 0 if never or row is None else row.generation,
        "generation_at": None if row is None else _iso(row.generation_at),
        "records": 0 if never or row is None else int(row.records),
        "last_success_at": _iso(row.last_success_at) if row else None,
        "last_error": row.last_error if row else None,
        "last_error_at": _iso(row.last_error_at) if row else None,
        "started_at": _iso(row.started_at) if row else None,
        "next_refresh_at": _iso(row.next_refresh_at) if row else None,
        "stale": is_stale(row, spec.refresh_seconds),
        "settings": _settings_out(entry, row),
        "partitions": await _partitions(db, entry, row),
    }


class DatasetAdmin:
    def __init__(
        self, db: AsyncSession, registry: DatasetRegistry, *, datasets_on: bool,
        contact_email: str | None,
    ) -> None:  # fmt: skip
        self.db, self.registry = db, registry
        self.datasets_on, self.contact_email = datasets_on, contact_email

    def entry(self, dataset_id: str) -> DatasetEntry:
        entry = self.registry.get(dataset_id)
        if entry is None:
            raise AdminError(404, "not_found")
        return entry

    async def _row(self, dataset_id: str, *, lock: bool = False) -> Dataset | None:
        await self.registry.sync_rows(self.db)
        return await self.db.get(Dataset, dataset_id, with_for_update=lock, populate_existing=True)

    async def list(
        self, package_info: dict[str, Any], packages_on: dict[str, bool]
    ) -> dict[str, Any]:
        on = await self.registry.package_enabled(self.db)
        rows = {r.id: r for r in (await self.db.scalars(select(Dataset))).all()}
        items = [
            await dataset_out(
                self.db, e, rows.get(e.id), package_on=on[e.spec.package],
                datasets_on=self.datasets_on,
            )
            for e in self.registry
        ]  # fmt: skip
        sources = []
        for pkg, info in sorted(package_info.items()):
            if not packages_on.get(pkg, False):
                continue
            for raw in info.get("source_meta", {}).values():
                src = source_from_manifest(pkg, raw)
                if src.needs_contact:
                    sources.append({"id": src.key, "name": str(raw.get("name") or src.key)})
        return {
            "items": items,
            "datasets_enabled": self.datasets_on,
            "contact_email": {
                "set": self.contact_email is not None,
                "invalid": False,
                "sources": sources,
            },
        }

    async def get(self, dataset_id: str) -> dict[str, Any]:
        entry = self.entry(dataset_id)
        row = await self._row(dataset_id)
        on = await self.registry.package_enabled(self.db)
        await self.db.commit()
        return await dataset_out(
            self.db, entry, row, package_on=on[entry.spec.package], datasets_on=self.datasets_on
        )

    async def refresh(self, dataset_id: str, user: User, redis: Redis, arq: ArqRedis) -> None:
        entry = self.entry(dataset_id)
        row = await self._row(dataset_id)
        on = await self.registry.package_enabled(self.db)
        reason = off_reason(
            entry, row, package_on=on[entry.spec.package], datasets_on=self.datasets_on
        )
        if reason:
            raise AdminError(409, "dataset_off", reason=reason)
        if row is not None and row.status == "running":
            raise AdminError(409, "dataset_running")
        if entry.source.needs_contact and not self.contact_email:
            raise AdminError(409, "contact_email_missing")
        key = f"dataset:refresh_requested:{dataset_id}"
        if not await redis.set(key, "1", ex=REFRESH_EVERY, nx=True):
            ttl = int(await redis.ttl(key))
            raise AdminError(429, "refresh_too_soon", retry_after=max(1, ttl))
        job = await arq.enqueue_job(JOB_NAME, dataset_id, True, _job_id=job_id(dataset_id))
        if job is None:  # ya está en la cola
            raise AdminError(409, "dataset_running")
        record(self.db, actor=user.username, action="dataset.refresh_requested",
               target=dataset_id, details={"manual": True})  # fmt: skip
        await self.db.commit()

    async def clear(self, dataset_id: str, user: User) -> int:
        self.entry(dataset_id)
        row = await self._row(dataset_id, lock=True)
        assert row is not None
        if row.status == "running":
            raise AdminError(409, "dataset_running")
        n = int(
            await self.db.scalar(
                select(func.count()).select_from(DatasetRecordRow)
                .where(DatasetRecordRow.dataset_id == dataset_id)
            ) or 0
        )  # fmt: skip
        await self.db.execute(delete(DatasetName).where(DatasetName.dataset_id == dataset_id))
        await self.db.execute(
            delete(DatasetRecordRow).where(DatasetRecordRow.dataset_id == dataset_id)
        )
        await self.db.execute(
            delete(DatasetPartition).where(DatasetPartition.dataset_id == dataset_id)
        )
        row.generation_at, row.records, row.etag, row.last_modified = None, 0, None, None
        if row.status == "failed":
            row.status = "idle"
        record(self.db, actor=user.username, action="dataset.cleared", target=dataset_id,
               details={"records": n})  # fmt: skip
        await self.db.commit()
        return n

    async def patch(
        self, dataset_id: str, user: User, enabled: bool | None, settings: dict[str, Any] | None
    ) -> dict[str, Any]:
        entry = self.entry(dataset_id)
        if enabled is not None and entry.spec.enabled_by_default:
            raise AdminError(422, "not_switchable")
        clean: dict[str, Any] = {}
        for name, value in (settings or {}).items():
            decl = entry.spec.settings.get(name)
            if decl is None or not _type_ok(decl["type"], value):
                raise AdminError(422, "invalid_setting", setting=name)
            clean[name] = value
        row = await self._row(dataset_id, lock=True)
        assert row is not None
        if enabled is not None:
            before = own_enabled(entry, row)
            row.enabled = enabled
            if before != enabled:
                record(self.db, actor=user.username, action="dataset.enabled_changed",
                       target=dataset_id, details={"from": before, "to": enabled})  # fmt: skip
                if enabled and row.next_refresh_at is None:
                    row.next_refresh_at = datetime.now(UTC) - timedelta(seconds=1)
        if clean:
            changed = sorted(k for k, v in clean.items() if (row.settings or {}).get(k) != v)
            row.settings = {**(row.settings or {}), **clean}
            if changed:
                record(self.db, actor=user.username, action="dataset.settings_changed",
                       target=dataset_id, details={"settings": changed})  # fmt: skip
        await self.db.commit()
        return await self.get(dataset_id)


def _type_ok(kind: str, value: Any) -> bool:
    if kind != "boolean" and isinstance(value, bool):
        return False
    if isinstance(value, float) and not math.isfinite(value):
        return False
    if isinstance(value, str) and len(value) > 2000:
        return False
    return isinstance(value, SETTING_TYPES.get(kind, ()))
