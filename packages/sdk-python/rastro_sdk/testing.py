"""Contexto falso para probar transforms sin worker ni red (las peticiones se graban con respx)."""

import hashlib
import ipaddress
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from rastro_sdk.context import LogLevel
from rastro_sdk.datasets import (
    DEFAULT_MIN_SCORE,
    DatasetAccessError,
    DatasetHit,
    DatasetNotReady,
    DatasetRecord,
    DatasetRecordError,
    DatasetRecordIn,
    DatasetStatus,
    RecordKind,
    check_record,
    check_search_args,
    name_score,
)
from rastro_sdk.results import OutEntity


@dataclass
class _FakeSet:
    records: dict[str, DatasetRecordIn]
    generation_at: datetime
    refresh_seconds: int
    stale: bool = False


@dataclass
class FakeDatasets:
    """`ctx.datasets` en memoria: misma normalización y puntuación aproximada (trigramas como
    `pg_trgm`) que el lector real. `allowed` imita la declaración del transform (None: todos).

    Uso: `ctx.datasets.load("infra.tor_exits", [DatasetRecordIn(key=ip, name=ip)])`."""

    allowed: set[str] | None = None
    _sets: dict[str, _FakeSet] = field(default_factory=dict)
    _nets: dict[str, list[tuple[Any, dict[str, Any]]]] = field(default_factory=dict)

    def load(
        self,
        dataset_id: str,
        records: Iterable[DatasetRecordIn],
        *,
        generation_at: datetime | None = None,
        refresh_seconds: int = 86400,
    ) -> None:
        """Sustituye la generación del conjunto. Valida cada registro como el núcleo."""
        out: dict[str, DatasetRecordIn] = {}
        for rec in records:
            if problem := check_record(rec):
                raise DatasetRecordError(problem)
            out[rec.key] = rec
        when = generation_at or datetime.now(UTC)
        self._sets[dataset_id] = _FakeSet(out, when, refresh_seconds)

    def load_networks(self, dataset_id: str, networks: Mapping[str, dict[str, Any]]) -> None:
        """Conjunto en fichero (`mode: file`) en memoria: red CIDR → registro (F6b-3)."""
        self._nets[dataset_id] = [(ipaddress.ip_network(n), rec) for n, rec in networks.items()]

    async def lookup(self, dataset_id: str, ip: str) -> dict[str, Any] | None:
        self._check(dataset_id)
        nets = self._nets.get(dataset_id)
        if nets is None:
            raise DatasetNotReady(dataset_id)
        addr = ipaddress.ip_address(ip)  # ValueError si no es una IP, como el lector real
        found = [(net, rec) for net, rec in nets if addr.version == net.version and addr in net]
        return max(found, key=lambda f: f[0].prefixlen)[1] if found else None

    def mark_stale(self, dataset_id: str, stale: bool = True) -> None:
        self._sets[dataset_id].stale = stale

    def _check(self, dataset_id: str) -> None:
        if self.allowed is not None and dataset_id not in self.allowed:
            raise DatasetAccessError(dataset_id)

    def _set(self, dataset_id: str) -> _FakeSet:
        self._check(dataset_id)
        found = self._sets.get(dataset_id)
        if found is None:
            raise DatasetNotReady(dataset_id)
        return found

    async def search(
        self,
        dataset_id: str,
        text: str,
        *,
        kind: RecordKind | None = None,
        limit: int = 10,
        min_score: int = DEFAULT_MIN_SCORE,
    ) -> list[DatasetHit]:
        check_search_args(limit, min_score)
        ds = self._set(dataset_id)
        hits = []
        for rec in ds.records.values():
            if kind is not None and rec.kind != kind:
                continue
            score = name_score(text, [rec.name, *rec.aliases])
            if score >= min_score:
                hits.append(
                    DatasetHit(
                        rec.key, rec.name, score, rec.data, ds.generation_at, rec.kind, rec.aliases
                    )
                )
        hits.sort(key=lambda h: (-h.score, h.key))
        return hits[:limit]

    async def get(self, dataset_id: str, key: str) -> DatasetRecord | None:
        ds = self._set(dataset_id)
        rec = ds.records.get(key)
        if rec is None:
            return None
        return DatasetRecord(
            rec.key, rec.name, rec.kind, rec.aliases, rec.data, ds.generation_at, None
        )

    async def status(self, dataset_id: str) -> DatasetStatus:
        self._check(dataset_id)
        ds = self._sets.get(dataset_id)
        if ds is None:
            return DatasetStatus(dataset_id, "idle", None, 0, 86400)
        return DatasetStatus(
            dataset_id,
            "idle",
            ds.generation_at,
            len(ds.records),
            ds.refresh_seconds,
            stale=ds.stale,
        )


@dataclass
class FakeContext:
    limit: int = 12
    settings: dict[str, Any] = field(default_factory=dict)
    api_key: str | None = None
    http: Any = None
    datasets: FakeDatasets = field(default_factory=FakeDatasets)
    logs: list[tuple[str, str]] = field(default_factory=list)
    progresses: list[tuple[int, int]] = field(default_factory=list)
    raws: list[tuple[str, str]] = field(default_factory=list)
    _cancelled: bool = False

    def log(self, level: LogLevel, message: str) -> None:
        self.logs.append((level, message))

    def progress(self, done: int, total: int) -> None:
        self.progresses.append((done, total))

    def raw(self, body: bytes, url: str) -> str:
        digest = hashlib.sha256(body).hexdigest()
        self.raws.append((digest, url))
        return digest

    def cancel(self) -> None:
        self._cancelled = True

    def cancelled(self) -> bool:
        return self._cancelled

    def entity(
        self,
        type_id: str,
        value: str,
        *,
        link_label: str = "",
        properties: dict[str, Any] | None = None,
    ) -> OutEntity:
        return OutEntity(
            type_id=type_id, value=value, properties=dict(properties or {}), link_label=link_label
        )
