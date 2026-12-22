"""Ayudas de las pruebas del paquete `crypto`: carga del transform y respuestas Esplora grabadas."""

from pathlib import Path
from typing import Any

import httpx

from rastro_sdk import InEntity, TransformSpec
from rastro_sdk.loader import load_manifest
from rastro_sdk.testing import FakeContext
from rastro_sdk.transforms_loader import load_transforms

PKG = Path(__file__).resolve().parents[1]
_SPECS: dict[str, TransformSpec] = {}

# direcciones de los vectores de BIP 13, 173 y 350
P2PKH = "1BvBMSEYstWetqTFn5Au4m4GFg7xJaNVN2"
P2SH = "3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy"
BECH32 = "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq"
TAPROOT = "bc1p0xlxvlhemja6c4dqv22uapctqupfhlxm9h8z3k2e72q4k9hcz7vqzk5jj0"
OTHER = "1111111111111111111114oLvT2"
MEMPOOL = "https://mempool.space/api"
BLOCKSTREAM = "https://blockstream.info/api"


def spec(tid: str = "crypto.btc.address") -> TransformSpec:
    if not _SPECS:
        _SPECS.update({s.id: s for s in load_transforms(load_manifest(PKG))})
    return _SPECS[tid]


async def run(value: str, *, limit: int = 12) -> tuple[list[Any], FakeContext]:
    s = spec()
    async with httpx.AsyncClient() as http:
        ctx = FakeContext(limit=limit, settings=s.settings_defaults(), http=http)
        out = await s.func(InEntity("rastro.CryptoWallet", value, {}, "e1"), ctx)
    return list(out), ctx


def stats(funded: int = 150_000, spent: int = 50_000, txs: int = 3) -> dict[str, Any]:
    return {
        "address": "x",
        "chain_stats": {"funded_txo_sum": funded, "spent_txo_sum": spent, "tx_count": txs},
        "mempool_stats": {"funded_txo_sum": 0, "spent_txo_sum": 0, "tx_count": 0},
    }


def tx(n: int, addr: str, *, confirmed: bool = True, other: str = OTHER) -> dict[str, Any]:
    """Transacción donde `other` paga 100.000 sat a `addr` (y se queda el cambio)."""
    return {
        "txid": f"{n:064x}",
        "vin": [{"prevout": {"scriptpubkey_address": other, "value": 130_000}}, {"is_coinbase": 0}],
        "vout": [
            {"scriptpubkey_address": addr, "value": 100_000},
            {"scriptpubkey_address": other, "value": 20_000},
            {"scriptpubkey_type": "op_return", "value": 0},
        ],
        "status": {
            "confirmed": confirmed,
            **({"block_time": 1_700_000_000 + n} if confirmed else {}),
        },
    }
