"""`crypto.btc.address` frente a una página hostil: topes de contrapartes y de Retry-After."""

import time

import httpx
import pytest
import respx
from crypto_tests_helpers import BLOCKSTREAM, MEMPOOL, P2PKH, run, stats, tx

from rastro_sdk.errors import QuotaExhausted

NON_FINITE = ["nan", "inf", "-inf", "1e309", "NaN", "Infinity"]


@respx.mock
async def test_hostile_page_with_many_distinct_addresses_is_capped_and_fast() -> None:
    benign = tx(1, P2PKH)
    hostile = tx(1, P2PKH)
    hostile["vout"] = [{"scriptpubkey_address": f"a{i:07d}", "value": 1} for i in range(180_000)]
    respx.get(f"{MEMPOOL}/address/{P2PKH}").mock(
        return_value=httpx.Response(200, json=stats(txs=1))
    )
    # Referencia de la misma ejecución (también calienta): la misma página con una tx normal.
    respx.get(f"{MEMPOOL}/address/{P2PKH}/txs").mock(
        return_value=httpx.Response(200, json=[benign])
    )
    start = time.monotonic()
    await run(P2PKH)
    ref = time.monotonic() - start
    respx.get(f"{MEMPOOL}/address/{P2PKH}/txs").mock(
        return_value=httpx.Response(200, json=[hostile])
    )
    start = time.monotonic()
    out, _ = await run(P2PKH)
    assert time.monotonic() - start < 20 * ref + 0.5
    wallets = [e for e in out if e.type_id == "rastro.CryptoWallet"][1:]
    assert 0 < len(wallets) <= 25
    assert "a0000000" in [w.value for w in wallets]  # orden de aparición, sin saltos


@pytest.mark.parametrize("raw", NON_FINITE)
@respx.mock
async def test_non_finite_retry_after_is_ignored(raw: str) -> None:
    for base in (MEMPOOL, BLOCKSTREAM):
        respx.get(f"{base}/address/{P2PKH}").mock(
            return_value=httpx.Response(429, headers={"Retry-After": raw})
        )
    with pytest.raises(QuotaExhausted) as err:
        await run(P2PKH)
    assert err.value.retry_after is None
