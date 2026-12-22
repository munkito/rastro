"""Límites por fuente (F6b-1 D4 y D6): User-Agent con contacto, cubos compartidos, cuota diaria y
peticiones a la vez, y `QuotaExhausted` cuando la fuente dice 429 o 402.

Una fuente (`sources[]` de `package.yaml`) puede declarar `rate_limits`, `daily_quota`,
`concurrency` y `user_agent: contact`. Todos los transforms con ese `source_id` (y sus conjuntos
de datos) comparten la clave `source:<paquete>.<id>`: el cubo y el semáforo son del proceso (un
worker por despliegue, ARCHITECTURE §5) y la cuota diaria va en Redis (como las de F2).

Decisión de Claude; revisable.
"""

import asyncio
import json
import math
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from redis.asyncio import Redis

from rastro_api.core.transforms import quota
from rastro_api.core.transforms.http_rate import RateLimitBusy, TokenBucket, parse_rate
from rastro_sdk import TransformSpec
from rastro_sdk.errors import QuotaExhausted

PROJECT_URL = "https://github.com/munkito/Rastro"
QUOTA_STATUSES = frozenset({402, 429})
MAX_RETRY_AFTER = 7 * 86400
MAX_QUOTA_BODY = 64 * 1024  # solo se busca `millisUntilResourcesAvailable` en cuerpos pequeños


class ContactEmailMissing(Exception):
    """La fuente exige un User-Agent con contacto y falta `RASTRO_CONTACT_EMAIL` (D4)."""

    def __init__(self, source: str) -> None:
        self.source = source
        super().__init__(
            f"falta RASTRO_CONTACT_EMAIL: la fuente {source} exige un User-Agent con contacto"
        )


class DailyQuotaExhausted(QuotaExhausted):
    """La cuota diaria propia de la fuente se agotó: hasta las 00:00 UTC."""


@dataclass(frozen=True)
class SourceInfo:
    """Una entrada de `sources` de un paquete de `plugins/`, con su id completo."""

    key: str  # <paquete>.<id>
    id: str
    package: str
    license: str = ""
    attribution: str | None = None
    user_agent: str = "default"
    rate_limits: tuple[str, ...] = ()
    daily_quota: int | None = None
    concurrency: int | None = None

    @property
    def needs_contact(self) -> bool:
        return self.user_agent == "contact"

    @property
    def scope(self) -> str:
        return f"source:{self.key}"


def source_from_manifest(package: str, raw: Mapping[str, Any]) -> SourceInfo:
    sid = str(raw["id"])
    return SourceInfo(
        key=f"{package}.{sid}",
        id=sid,
        package=package,
        license=str(raw.get("license", "")),
        attribution=raw.get("attribution"),
        user_agent=str(raw.get("user_agent", "default")),
        rate_limits=tuple(raw.get("rate_limits", ())),
        daily_quota=raw.get("daily_quota"),
        concurrency=raw.get("concurrency"),
    )


def contact_user_agent(email: str, version: str = "0.1") -> str:
    """`Rastro/<versión> (+<proyecto>; <correo>)` (D4). El correo ya viene validado."""
    return f"Rastro/{version} (+{PROJECT_URL}; {email})"


def user_agent_for(source: SourceInfo | None, email: str | None) -> str | None:
    """User-Agent con contacto si la fuente lo pide; None: el genérico. Sin correo válido,
    `ContactEmailMissing` (se falla antes de la petición)."""
    if source is None or not source.needs_contact:
        return None
    if not email:
        raise ContactEmailMissing(source.key)
    return contact_user_agent(email)


def spec_source(
    package_info: Mapping[str, Any], package: str, spec: TransformSpec
) -> SourceInfo | None:
    """La fuente de un transform (`source_id`) en el manifiesto de su paquete."""
    if not spec.source_id:
        return None
    meta = package_info.get(package, {}).get("source_meta", {})
    raw = meta.get(spec.source_id)
    return source_from_manifest(package, raw) if raw is not None else None


# ---------------------------------------------------------------- tiempos de espera


def seconds_to_midnight(now: datetime | None = None) -> int:
    now = (now or datetime.now(UTC)).astimezone(UTC)
    midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return max(1, int((midnight - now).total_seconds()))


def _millis(body: Any) -> float | None:
    """`millisUntilResourcesAvailable` de mnemonic, arriba o un nivel por debajo."""
    if not isinstance(body, dict):
        return None
    for item in (body, *[v for v in body.values() if isinstance(v, dict)]):
        value = item.get("millisUntilResourcesAvailable")
        if isinstance(value, int | float) and not isinstance(value, bool) and value >= 0:
            return float(value) / 1000
    return None


def retry_after_of(response: httpx.Response) -> float | None:
    """Segundos de espera de un 429/402: `Retry-After` (segundos o fecha HTTP) o el cuerpo."""
    raw = response.headers.get("Retry-After", "").strip()
    if raw:
        try:
            seconds = float(raw)
        except ValueError:
            seconds = None
        if seconds is not None and math.isfinite(seconds):
            return min(max(seconds, 0.0), MAX_RETRY_AFTER)
        try:
            from email.utils import parsedate_to_datetime

            when = parsedate_to_datetime(raw)
            delta = (when - datetime.now(UTC)).total_seconds()
            return min(max(delta, 0.0), MAX_RETRY_AFTER)
        except (TypeError, ValueError):
            pass
    content = getattr(response, "_content", None)
    if isinstance(content, bytes) and 0 < len(content) <= MAX_QUOTA_BODY:
        try:
            millis = _millis(json.loads(content))
        except (ValueError, UnicodeDecodeError):
            millis = None
        if millis is not None:
            return min(millis, MAX_RETRY_AFTER)
    return None


def quota_message(exc: QuotaExhausted) -> tuple[str, int | None]:
    """Texto del error `source_quota` y segundos de espera (docs/api/F6b-1.md §4)."""
    wait = None if exc.retry_after is None else max(0, round(exc.retry_after))
    if isinstance(exc, DailyQuotaExhausted):
        return f"cuota agotada en {exc.source}; vuelve a probar mañana", wait
    if wait is None:
        return f"cuota agotada en {exc.source}; vuelve a probar más tarde", None
    minutes = max(1, -(-wait // 60))
    return f"cuota agotada en {exc.source}; vuelve a probar en {minutes} min", wait


# ---------------------------------------------------------------- cubos, cuota y semáforo


_BUCKETS: dict[str, TokenBucket] = {}
_SEMAPHORES: dict[str, tuple[int, asyncio.Semaphore]] = {}


def _bucket(key: str, spec: str, now: float) -> TokenBucket:
    count, period = parse_rate(spec)
    found = _BUCKETS.get(f"{key}|{spec}")
    if found is None:
        found = _BUCKETS[f"{key}|{spec}"] = TokenBucket(count, period, float(count), now)
    return found


def _semaphore(key: str, size: int) -> asyncio.Semaphore:
    found = _SEMAPHORES.get(key)
    if found is None or found[0] != size:
        found = _SEMAPHORES[key] = (size, asyncio.Semaphore(size))
    return found[1]


@dataclass
class SourceGate:
    """Lo que `SafeClient` consulta en cada petición de una fuente con límites propios."""

    source: SourceInfo
    redis: Redis | None = None
    _taken: list[TokenBucket] = field(default_factory=list)

    def reserve(self, now: float) -> float:
        """Toma una ficha de cada cubo de la fuente; la espera es la mayor. Si alguno está
        lleno de más, devuelve lo tomado y lanza `RateLimitBusy`."""
        self._taken = []
        wait = 0.0
        try:
            for spec in self.source.rate_limits:
                bucket = _bucket(self.source.scope, spec, now)
                wait = max(wait, bucket.reserve(now))
                self._taken.append(bucket)
        except RateLimitBusy:
            self.refund()
            raise
        return wait

    def refund(self) -> None:
        for bucket in self._taken:
            bucket.refund()
        self._taken = []

    async def consume(self) -> None:
        """Suma una petición a la cuota diaria (Redis) o lanza `DailyQuotaExhausted`."""
        if self.source.daily_quota is None or self.redis is None:
            return
        try:
            await quota.consume(
                self.redis, self.source.scope, daily=self.source.daily_quota, monthly=None
            )
        except quota.QuotaExceeded:
            raise DailyQuotaExhausted(self.source.key, seconds_to_midnight()) from None

    @asynccontextmanager
    async def slot(self) -> AsyncIterator[None]:
        if not self.source.concurrency:
            yield
            return
        async with _semaphore(self.source.scope, self.source.concurrency):
            yield

    def retries(self, default: int) -> int:
        """Con cuota diaria no se reintenta: cada intento la gasta (F6b-1-PLAN §5.7)."""
        return 0 if self.source.daily_quota else default

    def check(self, response: httpx.Response) -> None:
        if response.status_code in QUOTA_STATUSES:
            raise QuotaExhausted(self.source.key, retry_after_of(response))


def gate_for(source: SourceInfo | None, redis: Redis | None) -> SourceGate | None:
    return None if source is None else SourceGate(source, redis)


def sources_needing_contact(sources: Sequence[SourceInfo]) -> list[SourceInfo]:
    return [s for s in sources if s.needs_contact]
