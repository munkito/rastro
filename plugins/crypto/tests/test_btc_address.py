"""`crypto.btc.address`: validación local, adaptador Esplora con respaldo, topes y avisos."""

import httpx
import pytest
import respx
from crypto_tests_helpers import (
    BECH32,
    BLOCKSTREAM,
    MEMPOOL,
    OTHER,
    P2PKH,
    P2SH,
    TAPROOT,
    run,
    spec,
    stats,
    tx,
)

from rastro_sdk.errors import QuotaExhausted


def test_spec() -> None:
    s = spec()
    assert s.source_id == "mempool" and s.personal_data is False and s.active is False
    assert s.inputs == ("rastro.CryptoWallet",) and s.cache_ttl == 600


@pytest.mark.parametrize("addr", [P2PKH, P2SH, BECH32, TAPROOT, BECH32.upper()])
@respx.mock
async def test_valid_formats_reach_the_api(addr: str) -> None:
    key = addr.lower() if addr.lower().startswith("bc1") else addr
    route = respx.get(f"{MEMPOOL}/address/{key}").mock(
        return_value=httpx.Response(200, json=stats(txs=0))
    )
    respx.get(f"{MEMPOOL}/address/{key}/txs").mock(return_value=httpx.Response(200, json=[]))
    out, _ = await run(addr)
    assert route.called and out[0].type_id == "rastro.CryptoWallet"


@pytest.mark.parametrize(
    "addr",
    [
        P2PKH[:-1] + "3",  # suma de control mala (base58)
        BECH32[:-1] + "p",  # suma de control mala (bech32)
        TAPROOT[:-1] + "q",
        "tb1qw508d6qejxtdg4y5r3zarvary0c5xw7kxpjzsx",  # testnet
        "BC1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq",  # mayúsculas y minúsculas mezcladas
        "0x52908400098527886E0F7030069857D2E4169EE7",  # Ethereum
        "11" + P2PKH,
        "",
        "bc1",
    ],
)
@respx.mock
async def test_bad_address_fails_without_request(addr: str) -> None:
    with pytest.raises(Exception, match="no es una dirección Bitcoin válida"):
        await run(addr)
    assert respx.calls.call_count == 0


@respx.mock
async def test_balance_transactions_and_counterparties() -> None:
    respx.get(f"{MEMPOOL}/address/{P2PKH}").mock(return_value=httpx.Response(200, json=stats()))
    respx.get(f"{MEMPOOL}/address/{P2PKH}/txs").mock(
        return_value=httpx.Response(200, json=[tx(1, P2PKH), tx(2, P2PKH, confirmed=False)])
    )
    out, ctx = await run(P2PKH)
    wallet, t1, other, t2 = out
    assert wallet.properties == {
        "chain": "bitcoin",
        "balance_sats": 100_000,
        "tx_count": 3,
        "data_provider": "mempool.space",
    }
    assert (t1.type_id, t1.value, t1.link_label) == (
        "rastro.CryptoTransaction",
        f"{1:064x}",
        "transacción",
    )
    assert t1.properties["amount"] == pytest.approx(0.001)
    assert t1.properties["timestamp"].startswith("2023-11-14")
    assert (other.type_id, other.value, other.link_label) == (
        "rastro.CryptoWallet",
        OTHER,
        "contraparte",
    )
    assert "timestamp" not in t2.properties  # sin confirmar
    assert [o.value for o in out].count(OTHER) == 1  # la contraparte no se repite
    assert len(ctx.raws) == 2


@respx.mock
async def test_counterparties_capped_per_transaction() -> None:
    big = tx(1, P2PKH)
    big["vout"] += [{"scriptpubkey_address": f"1Party{i:028d}", "value": 1} for i in range(60)]
    respx.get(f"{MEMPOOL}/address/{P2PKH}").mock(return_value=httpx.Response(200, json=stats()))
    respx.get(f"{MEMPOOL}/address/{P2PKH}/txs").mock(return_value=httpx.Response(200, json=[big]))
    out, _ = await run(P2PKH)
    assert len([o for o in out if o.link_label == "contraparte"]) == 25


@pytest.mark.parametrize(
    "failure", [httpx.Response(503), httpx.Response(429), httpx.ConnectError("x")]
)
@respx.mock
async def test_fallback_to_blockstream_and_provenance_says_so(failure: object) -> None:
    respx.get(f"{MEMPOOL}/address/{P2PKH}").mock(
        **(
            {"side_effect": failure}
            if isinstance(failure, Exception)
            else {"return_value": failure}
        )
    )
    respx.get(f"{BLOCKSTREAM}/address/{P2PKH}").mock(
        return_value=httpx.Response(200, json=stats(txs=1))
    )
    respx.get(f"{BLOCKSTREAM}/address/{P2PKH}/txs").mock(
        return_value=httpx.Response(200, json=[tx(1, P2PKH)])
    )
    out, ctx = await run(P2PKH)
    assert out[0].properties["data_provider"] == "blockstream.info"
    assert any("blockstream.info" in url for _, url in ctx.raws)
    assert any(lvl == "warning" and "se usa blockstream.info" in msg for lvl, msg in ctx.logs)


@respx.mock
async def test_failure_in_second_call_restarts_on_the_other_provider() -> None:
    respx.get(f"{MEMPOOL}/address/{P2PKH}").mock(return_value=httpx.Response(200, json=stats()))
    respx.get(f"{MEMPOOL}/address/{P2PKH}/txs").mock(return_value=httpx.Response(502))
    respx.get(f"{BLOCKSTREAM}/address/{P2PKH}").mock(return_value=httpx.Response(200, json=stats()))
    respx.get(f"{BLOCKSTREAM}/address/{P2PKH}/txs").mock(
        return_value=httpx.Response(200, json=[tx(1, P2PKH)])
    )
    out, _ = await run(P2PKH)
    assert out[0].properties["data_provider"] == "blockstream.info" and len(out) == 3


@respx.mock
async def test_both_providers_down_is_a_clear_error() -> None:
    respx.get(f"{MEMPOOL}/address/{P2PKH}").mock(return_value=httpx.Response(500))
    respx.get(f"{BLOCKSTREAM}/address/{P2PKH}").mock(side_effect=httpx.ReadTimeout("t"))
    with pytest.raises(Exception, match="no responden"):
        await run(P2PKH)


@respx.mock
async def test_both_rate_limited_is_source_quota() -> None:
    for base in (MEMPOOL, BLOCKSTREAM):
        respx.get(f"{base}/address/{P2PKH}").mock(
            return_value=httpx.Response(429, headers={"Retry-After": "120"})
        )
    with pytest.raises(QuotaExhausted) as err:
        await run(P2PKH)
    assert err.value.source == "crypto.mempool" and err.value.retry_after == 120


@respx.mock
async def test_client_error_does_not_fall_back() -> None:
    respx.get(f"{MEMPOOL}/address/{P2PKH}").mock(return_value=httpx.Response(400, text="Invalid"))
    other = respx.get(f"{BLOCKSTREAM}/address/{P2PKH}").mock(
        return_value=httpx.Response(200, json={})
    )
    with pytest.raises(Exception, match="respondió 400"):
        await run(P2PKH)
    assert not other.called


@respx.mock
async def test_ten_thousand_transactions_are_capped_with_a_warning() -> None:
    respx.get(f"{MEMPOOL}/address/{P2PKH}").mock(
        return_value=httpx.Response(200, json=stats(txs=10_000))
    )
    page_1 = [tx(i, P2PKH) for i in range(25)]
    page_2 = [tx(i, P2PKH) for i in range(25, 50)]
    first = respx.get(f"{MEMPOOL}/address/{P2PKH}/txs").mock(
        return_value=httpx.Response(200, json=page_1)
    )
    second = respx.get(f"{MEMPOOL}/address/{P2PKH}/txs/chain/{24:064x}").mock(
        return_value=httpx.Response(200, json=page_2)
    )
    out, ctx = await run(P2PKH, limit=30)
    txs = [o for o in out if o.type_id == "rastro.CryptoTransaction"]
    assert len(txs) == 30 and first.call_count == 1 and second.call_count == 1
    assert out[0].properties["tx_count"] == 10_000
    assert any("10000 transacciones" in m and lvl == "warning" for lvl, m in ctx.logs)
    # con el límite por defecto basta la primera página
    out, _ = await run(P2PKH, limit=12)
    assert len([o for o in out if o.type_id == "rastro.CryptoTransaction"]) == 12


@respx.mock
async def test_pagination_stops_even_if_the_api_keeps_answering() -> None:
    respx.get(f"{MEMPOOL}/address/{P2PKH}").mock(
        return_value=httpx.Response(200, json=stats(txs=10**6))
    )
    route = respx.get(url__startswith=f"{MEMPOOL}/address/{P2PKH}/txs").mock(
        return_value=httpx.Response(200, json=[tx(i, P2PKH) for i in range(25)])
    )
    out, _ = await run(P2PKH, limit=10_000)
    assert route.call_count <= 8 and len(out) <= 1 + 25 * 8 + 1


@respx.mock
async def test_malformed_responses_are_tolerated_or_rejected() -> None:
    respx.get(f"{MEMPOOL}/address/{P2PKH}").mock(return_value=httpx.Response(200, json=stats()))
    respx.get(f"{MEMPOOL}/address/{P2PKH}/txs").mock(
        return_value=httpx.Response(
            200,
            json=[
                "x",
                {"txid": 5},
                {
                    "txid": "AB" * 32,
                    "vin": "no",
                    "vout": [None, {"scriptpubkey_address": 1}],
                    "status": 3,
                },
            ],
        )
    )
    out, _ = await run(P2PKH)
    assert [o.value for o in out[1:]] == ["ab" * 32]
    assert out[1].properties["amount"] == 0
