"""Dirección Ethereum (y cadenas EVM gratuitas): saldo, transacciones y contrapartes (Etherscan V2).

API v2 multicadena de Etherscan, con la clave del usuario en el parámetro `apikey`. La clave solo
viaja en la petición: a `ctx.raw` se le pasa la URL **sin** ella, y los errores de la fuente se
sustituyen por textos propios (Etherscan responde 200 con el error dentro del JSON). Dos
peticiones por consulta (saldo y lista de transacciones), porque son dos acciones distintas.
"""

import json
import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlencode

import httpx

from rastro_sdk import transform
from rastro_sdk.errors import QuotaExhausted

from ._esplora import SourceError

URL = "https://api.etherscan.io/v2/api"
SOURCE = "crypto.etherscan"
MAX_TXS = 25
MAX_BYTES = 4 * 1024 * 1024
WEI = 10**18
ADDR_RE = re.compile(r"^0x[0-9a-fA-F]{40}\Z")
TXID_RE = re.compile(r"^0x[0-9a-fA-F]{64}\Z")
DIGITS_RE = re.compile(r"^[0-9]{1,80}\Z")
# Cadenas del plan gratuito de Etherscan V2 (sin verificar la lista completa, 23/12/2026).
# Las de pago (Base, BNB, OP, Avalanche…) quedan fuera: Etherscan las rechaza con la clave gratuita.
CHAINS = {"ethereum": 1, "polygon": 137, "arbitrum": 42161, "linea": 59144, "scroll": 534352}
DISCLAIMER = (
    "Etherscan V2 gratuito permite 3 peticiones por segundo y 100.000 al día con tu clave; "
    "las cadenas de pago no se incluyen. La dirección consultada sale a Etherscan y las "
    "consultas pueden quedar registradas allí."
)
SETTINGS = {
    "chain": {
        "type": "string",
        "default": "ethereum",
        "description": "Cadena a consultar: " + ", ".join(CHAINS),
    }
}


def _paid_chain(text: str) -> bool:
    low = text.lower()
    return "not supported" in low or "upgrade" in low or "api pro" in low


async def _call(ctx: Any, params: dict[str, str]) -> Any:
    """Una acción de Etherscan: devuelve `result`, o `None` si no hay datos."""
    shown = urlencode({k: v for k, v in params.items() if k != "apikey"})
    try:
        resp = await ctx.http.get(URL, params=params)
    except httpx.HTTPError:
        raise SourceError("no se pudo contactar con Etherscan") from None
    ctx.raw(resp.content, f"{URL}?{shown}")
    code = resp.status_code
    if code == 429:
        raise QuotaExhausted(SOURCE, None)
    if code in (401, 403):
        raise SourceError("clave de Etherscan rechazada")
    if code != 200:
        raise SourceError(f"Etherscan respondió {code}")
    if len(resp.content) > MAX_BYTES:
        raise SourceError("Etherscan devolvió una respuesta demasiado grande")
    try:
        data = json.loads(resp.content)
    except (ValueError, RecursionError):
        raise SourceError("Etherscan no devolvió JSON válido") from None
    if not isinstance(data, dict):
        raise SourceError("Etherscan devolvió una respuesta inesperada")
    if str(data.get("status")) == "1":
        return data.get("result")
    message, result = str(data.get("message") or ""), data.get("result")
    detail = f"{message} {result}" if isinstance(result, str) else message
    if "no transactions found" in message.lower() or "no records found" in message.lower():
        return None
    low = detail.lower()
    if "api key" in low:
        raise SourceError("clave de Etherscan rechazada")
    if "rate limit" in low:
        raise QuotaExhausted(SOURCE, 1.0)
    if _paid_chain(detail):
        raise SourceError("esa cadena exige un plan de pago de Etherscan")
    raise SourceError("Etherscan no pudo atender la consulta")


def _eth(value: Any) -> float | None:
    return int(value) / WEI if isinstance(value, str) and DIGITS_RE.match(value) else None


def _when(value: Any) -> str | None:
    if isinstance(value, str) and DIGITS_RE.match(value) and 0 < int(value) < 4_102_444_800:
        return datetime.fromtimestamp(int(value), UTC).isoformat()
    return None


def _wallet(ctx: Any, addr: str, chain: str) -> Any:
    return ctx.entity(
        "rastro.CryptoWallet",
        addr,
        link_label="contraparte",
        properties={"chain": chain},
    )


@transform(
    id="crypto.etherscan.address",
    active=False,
    input="rastro.CryptoWallet",
    outputs=["rastro.CryptoWallet", "rastro.CryptoTransaction"],
    version="1.0.0",
    source="Etherscan (API V2)",
    source_id="etherscan",
    requires_api_key="etherscan",
    display_name="Saldo y transacciones de una dirección Ethereum (Etherscan)",
    description=(
        "Saldo, las últimas transacciones (hasta 25) y las direcciones contrarias de una "
        "dirección 0x… de Ethereum u otra cadena EVM gratuita (ajuste «chain»). Necesita clave "
        "de Etherscan; las cadenas de pago no se incluyen."
    ),
    settings=SETTINGS,
    rate_limit="3/s",
    cache_ttl=600,
    timeout=60.0,
    disclaimer=DISCLAIMER,
    transform_set="crypto.etherscan",
)
async def etherscan_address(entity: Any, ctx: Any) -> list[Any]:
    raw = str(entity.value)
    if "\n" in raw or "\r" in raw:
        raise SourceError("no es una dirección Ethereum (0x y 40 hexadecimales)")
    raw = raw.strip()
    if not ADDR_RE.match(raw):
        raise SourceError("no es una dirección Ethereum (0x y 40 hexadecimales)")
    key = str(ctx.api_key or "").strip()  # una clave en blanco es como no tenerla
    if not key:
        raise SourceError("falta la clave de Etherscan: añádela en los ajustes de credenciales")
    chain = str(ctx.settings.get("chain", "ethereum")).strip().lower()
    if chain not in CHAINS:
        raise SourceError(f"cadena {chain!r} no admitida; usa " + ", ".join(CHAINS))
    addr = raw.lower()
    base = {"chainid": str(CHAINS[chain]), "module": "account", "address": addr, "apikey": str(key)}
    wei = await _call(ctx, {**base, "action": "balance", "tag": "latest"})
    props: dict[str, Any] = {"chain": chain}
    if isinstance(wei, str) and DIGITS_RE.match(wei):
        props |= {"balance_wei": wei, "balance_eth": int(wei) / WEI}
    out = [ctx.entity("rastro.CryptoWallet", entity.value, properties=props)]
    want = max(1, min(ctx.limit, MAX_TXS))
    rows = await _call(
        ctx,
        {
            **base,
            "action": "txlist",
            "startblock": "0",
            "endblock": "99999999",
            "page": "1",
            "offset": str(want),
            "sort": "desc",
        },
    )
    seen = {addr}
    for tx in (rows if isinstance(rows, list) else [])[:want]:
        if not isinstance(tx, dict) or not isinstance(tx.get("hash"), str):
            continue
        txid = tx["hash"].strip().lower()
        if not TXID_RE.match(txid):
            continue
        tx_props: dict[str, Any] = {"chain": chain}
        amount, when = _eth(tx.get("value")), _when(tx.get("timeStamp"))
        if amount is not None:
            tx_props["amount"] = amount
        if when:
            tx_props["timestamp"] = when
        out.append(
            ctx.entity(
                "rastro.CryptoTransaction", txid, link_label="transacción", properties=tx_props
            )
        )
        for side in ("from", "to"):
            other = tx.get(side)
            other = other.strip().lower() if isinstance(other, str) else ""
            if ADDR_RE.match(other) and other not in seen:
                seen.add(other)
                out.append(_wallet(ctx, other, chain))
    return out
