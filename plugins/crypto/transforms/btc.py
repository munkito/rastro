"""Dirección Bitcoin → saldo, transacciones y direcciones contrarias (mempool.space / Blockstream).

Sin clave. La dirección se valida en local (base58check o bech32/bech32m con su suma de control)
y, si es mala, el transform falla sin hacer ninguna petición. La API pública no publica cifras
de uso: se pide poco (2/s, caché de 10 min) y 429 se informa como cuota agotada.
"""

from datetime import UTC, datetime
from typing import Any

from rastro_sdk import transform

from ._btc_addr import is_valid_btc_address, normalize
from ._esplora import SourceError, fetch_address, status_of

COUNTERPARTIES_PER_TX = 25
MAX_SIDE_ITEMS = 3_000  # vin/vout leídos por transacción (una real no pasa de unos miles)
SAT = 100_000_000


def _stat(stats: dict[str, Any], key: str) -> int:
    total = 0
    for part in ("chain_stats", "mempool_stats"):
        value = (stats.get(part) or {}).get(key, 0)
        total += value if isinstance(value, int) and not isinstance(value, bool) else 0
    return total


def _side(items: Any, key: str) -> list[tuple[str, int]]:
    out = []
    for item in items[:MAX_SIDE_ITEMS] if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        box = item.get("prevout") if key == "vin" else item
        if not isinstance(box, dict):
            continue
        addr, value = box.get("scriptpubkey_address"), box.get("value")
        if isinstance(addr, str) and isinstance(value, int) and not isinstance(value, bool):
            out.append((addr, value))
    return out


def _tx_view(tx: dict[str, Any], addr: str) -> tuple[float, list[str]]:
    """Efecto neto en BTC sobre la dirección y las direcciones contrarias (≤ 25), en orden."""
    ins, outs = _side(tx.get("vin"), "vin"), _side(tx.get("vout"), "vout")
    net = sum(v for a, v in outs if a == addr) - sum(v for a, v in ins if a == addr)
    others: list[str] = []
    seen: set[str] = set()
    for a, _ in ins + outs:
        if a != addr and a not in seen:
            seen.add(a)
            others.append(a)
            if len(others) >= COUNTERPARTIES_PER_TX:
                break
    return net / SAT, others


def _when(tx: dict[str, Any]) -> str | None:
    ts = status_of(tx).get("block_time")
    if isinstance(ts, int) and not isinstance(ts, bool) and 0 < ts < 4_102_444_800:
        return datetime.fromtimestamp(ts, UTC).isoformat()
    return None


@transform(
    id="crypto.btc.address",
    active=False,
    input="rastro.CryptoWallet",
    outputs=["rastro.CryptoWallet", "rastro.CryptoTransaction"],
    version="1.0.0",
    source="mempool.space (respaldo: Blockstream)",
    source_id="mempool",
    display_name="Saldo y transacciones de una dirección Bitcoin",
    description=(
        "Saldo en satoshis, número de transacciones, las más recientes (hasta el límite) y las "
        "direcciones contrarias de cada una. Solo Bitcoin: la dirección se valida antes."
    ),
    rate_limit="2/s",
    cache_ttl=600,
    timeout=60.0,
)
async def btc_address(entity: Any, ctx: Any) -> list[Any]:
    raw = entity.value.strip()
    if not is_valid_btc_address(raw):
        raise SourceError("no es una dirección Bitcoin válida (formato o suma de control)")
    addr = normalize(raw)
    data = await fetch_address(ctx, addr, ctx.limit)
    for why in data.failed:
        ctx.log("warning", f"{why}; se usa {data.provider}")
    total = _stat(data.stats, "tx_count")
    props = {
        "chain": "bitcoin",
        "balance_sats": _stat(data.stats, "funded_txo_sum") - _stat(data.stats, "spent_txo_sum"),
        "tx_count": total,
        "data_provider": data.provider,
    }
    out = [ctx.entity("rastro.CryptoWallet", entity.value, properties=props)]
    seen = {addr}
    for tx in data.txs[: ctx.limit]:
        amount, others = _tx_view(tx, addr)
        txid = str(tx["txid"]).lower()
        tx_props: dict[str, Any] = {"chain": "bitcoin", "amount": amount}
        if when := _when(tx):
            tx_props["timestamp"] = when
        out.append(
            ctx.entity(
                "rastro.CryptoTransaction", txid, link_label="transacción", properties=tx_props
            )
        )
        for other in others:
            if other not in seen:
                seen.add(other)
                out.append(
                    ctx.entity(
                        "rastro.CryptoWallet",
                        other,
                        link_label="contraparte",
                        properties={"chain": "bitcoin"},
                    )
                )
    shown = min(len(data.txs), ctx.limit)
    if total > shown:
        ctx.log(
            "warning",
            f"la dirección tiene {total} transacciones; solo se muestran las {shown} más recientes",
        )
    return out
