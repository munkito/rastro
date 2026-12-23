"""Adaptador común de la API Esplora (mempool.space y Blockstream hablan igual).

mempool.space va primero; si falla (5xx, 429, tiempo agotado o error de red) se repite todo el
recorrido en Blockstream y el resultado dice cuál respondió. Un 4xx que no sea 429 es un error de
la petición y no se repite: otro servidor diría lo mismo.
"""

import json
import math
from dataclasses import dataclass, field
from typing import Any

import httpx

from rastro_sdk.errors import QuotaExhausted

PROVIDERS: tuple[tuple[str, str], ...] = (
    ("mempool.space", "https://mempool.space/api"),
    ("blockstream.info", "https://blockstream.info/api"),
)
SOURCE = "crypto.mempool"
PAGE = 25  # transacciones confirmadas por página
MAX_PAGES = 8  # tope duro de peticiones de listado: 200 transacciones
MAX_JSON_BYTES = 8 * 1024 * 1024
MAX_RETRY_AFTER = 86_400.0


class SourceError(Exception):
    """Error de la fuente que se muestra tal cual en el panel de salida."""


class _Retry(Exception):
    """Este servidor no sirve ahora: probar con el siguiente."""

    def __init__(self, why: str, retry_after: float | None = None, quota: bool = False) -> None:
        super().__init__(why)
        self.retry_after, self.quota = retry_after, quota


@dataclass
class AddressData:
    provider: str
    stats: dict[str, Any]
    txs: list[dict[str, Any]] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)  # servidores que fallaron antes


def status_of(tx: dict[str, Any]) -> dict[str, Any]:
    status = tx.get("status")
    return status if isinstance(status, dict) else {}


def _retry_after(resp: httpx.Response) -> float | None:
    try:
        seconds = float(resp.headers.get("retry-after", ""))
    except ValueError:
        return None
    return min(max(0.0, seconds), MAX_RETRY_AFTER) if math.isfinite(seconds) else None


async def _get(ctx: Any, host: str, url: str) -> Any:
    try:
        resp = await ctx.http.get(url)
    except httpx.HTTPError as exc:
        raise _Retry(f"{host}: {type(exc).__name__}") from None
    ctx.raw(resp.content, str(resp.url))
    if resp.status_code == 429:
        raise _Retry(f"{host} respondió 429", _retry_after(resp), quota=True)
    if resp.status_code >= 500:
        raise _Retry(f"{host} respondió {resp.status_code}")
    if resp.status_code != 200:
        raise SourceError(f"{host} respondió {resp.status_code}")
    if len(resp.content) > MAX_JSON_BYTES:
        raise SourceError(f"{host} devolvió una respuesta demasiado grande")
    try:
        return json.loads(resp.content)
    except (ValueError, RecursionError):
        raise _Retry(f"{host} no devolvió JSON válido") from None


async def _from(ctx: Any, host: str, base: str, addr: str, want: int) -> AddressData:
    stats = await _get(ctx, host, f"{base}/address/{addr}")
    if not isinstance(stats, dict):
        raise _Retry(f"{host} devolvió un formato inesperado")
    data = AddressData(host, stats)
    if want <= 0:
        return data
    url = f"{base}/address/{addr}/txs"
    for _ in range(MAX_PAGES):
        page = await _get(ctx, host, url)
        if not isinstance(page, list):
            raise _Retry(f"{host} devolvió un formato inesperado")
        rows = [t for t in page if isinstance(t, dict) and isinstance(t.get("txid"), str)]
        known = {t["txid"] for t in data.txs}
        data.txs += [t for t in rows if t["txid"] not in known]
        confirmed = [t for t in rows if status_of(t).get("confirmed")]
        if len(data.txs) >= want or len(confirmed) < PAGE:
            break
        url = f"{base}/address/{addr}/txs/chain/{confirmed[-1]['txid']}"
    return data


async def fetch_address(ctx: Any, addr: str, want: int) -> AddressData:
    """Estadísticas y hasta `want` transacciones recientes de la dirección (con respaldo)."""
    failed: list[str] = []
    last: _Retry | None = None
    for host, base in PROVIDERS:
        try:
            data = await _from(ctx, host, base, addr, want)
        except _Retry as exc:
            failed.append(str(exc))
            last = exc
            continue
        data.failed = failed
        return data
    assert last is not None
    if all("429" in f for f in failed):
        raise QuotaExhausted(SOURCE, last.retry_after)
    raise SourceError("mempool.space y Blockstream no responden: " + "; ".join(failed))
