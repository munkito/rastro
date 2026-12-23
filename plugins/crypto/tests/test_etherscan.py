"""Transform crypto.etherscan.address con respuestas grabadas (sin red)."""

import json
from typing import Any

import httpx
import pytest
import respx
from crypto_tests_helpers import spec

from rastro_sdk import InEntity
from rastro_sdk.errors import QuotaExhausted
from rastro_sdk.testing import FakeContext

API = "https://api.etherscan.io/v2/api"
KEY = "test-key-123"
ME = "0x52908400098527886E0F7030069857D2E4169EE7"
OTHER = "0xde0B295669a9FD93d5F28D9Ec85E40f4cb697BAe"
THIRD = "0x" + "ab" * 20
HASH = "0x" + "12" * 32
TID = "crypto.etherscan.address"


def ok(result: Any) -> httpx.Response:
    return httpx.Response(200, json={"status": "1", "message": "OK", "result": result})


def err(message: str, result: Any) -> httpx.Response:
    return httpx.Response(200, json={"status": "0", "message": message, "result": result})


def tx(n: int, **over: Any) -> dict[str, Any]:
    base = {
        "hash": f"0x{n:064x}",
        "from": OTHER,
        "to": ME.lower(),
        "value": "1500000000000000000",
        "timeStamp": str(1_700_000_000 + n),
        "isError": "0",
    }
    return base | over


def route(balance: httpx.Response, txs: httpx.Response) -> respx.Route:
    def answer(request: httpx.Request) -> httpx.Response:
        return balance if request.url.params["action"] == "balance" else txs

    return respx.get(API).mock(side_effect=answer)


async def run(
    value: str = ME, *, key: str | None = KEY, limit: int = 12, **settings: Any
) -> tuple[list[Any], FakeContext]:
    s = spec(TID)
    async with httpx.AsyncClient() as http:
        ctx = FakeContext(
            limit=limit,
            settings={**s.settings_defaults(), **settings},
            api_key=key,
            http=http,
        )
        out = await s.func(InEntity("rastro.CryptoWallet", value, {}, "e1"), ctx)
    return list(out), ctx


def dump(out: list[Any], ctx: FakeContext) -> str:
    return json.dumps([vars(e) for e in out], default=str) + str(ctx.logs) + str(ctx.raws)


@respx.mock
async def test_exito_saldo_transacciones_y_contrapartes() -> None:
    r = route(ok("2500000000000000000"), ok([tx(1), tx(2, **{"from": THIRD})]))
    out, _ctx = await run()
    own = out[0]
    assert (own.type_id, own.value) == ("rastro.CryptoWallet", ME)
    assert own.properties["balance_wei"] == "2500000000000000000"
    assert own.properties["balance_eth"] == pytest.approx(2.5)
    kinds = [(e.type_id, e.value) for e in out[1:]]
    assert ("rastro.CryptoTransaction", f"0x{1:064x}") in kinds
    wallets = {e.value for e in out if e.type_id == "rastro.CryptoWallet"}
    assert wallets == {ME, OTHER.lower(), THIRD}
    t1 = next(e for e in out if e.value == f"0x{1:064x}")
    assert t1.properties["amount"] == pytest.approx(1.5) and "timestamp" in t1.properties
    assert t1.properties["chain"] == "ethereum"
    assert r.call_count == 2
    sent = r.calls[0].request.url.params
    assert sent["chainid"] == "1" and sent["apikey"] == KEY and sent["address"] == ME.lower()


@respx.mock
async def test_la_clave_no_aparece_en_raw_ni_en_resultados_ni_en_logs() -> None:
    route(ok("1"), ok([tx(1)]))
    out, ctx = await run()
    assert KEY not in dump(out, ctx)
    assert ctx.raws and all("apikey" not in url for _, url in ctx.raws)


@respx.mock
async def test_sin_transacciones_devuelve_solo_la_cartera() -> None:
    route(ok("0"), err("No transactions found", []))
    out, _ = await run()
    assert [e.type_id for e in out] == ["rastro.CryptoWallet"]
    assert out[0].properties["balance_wei"] == "0"


@respx.mock
async def test_limite_de_25_transacciones_y_offset() -> None:
    r = route(ok("1"), ok([tx(n) for n in range(100)]))
    out, _ = await run(limit=500)
    assert sum(e.type_id == "rastro.CryptoTransaction" for e in out) == 25
    assert r.calls[1].request.url.params["offset"] == "25"


@respx.mock
@pytest.mark.parametrize("message", ["NOTOK", "Error"])
@pytest.mark.parametrize("result", ["Invalid API Key", "Missing/Invalid API Key"])
async def test_clave_invalida_en_json_con_200(message: str, result: str) -> None:
    respx.get(API).mock(return_value=err(message, result))
    with pytest.raises(Exception, match="rechazada") as exc:
        await run()
    assert KEY not in str(exc.value) and result not in str(exc.value)


@respx.mock
@pytest.mark.parametrize("status", [401, 403])
async def test_http_401_403_clave_rechazada(status: int) -> None:
    respx.get(API).mock(return_value=httpx.Response(status, text=f"no {KEY}"))
    with pytest.raises(Exception, match="rechazada") as exc:
        await run()
    assert KEY not in str(exc.value)


@respx.mock
async def test_429_y_limite_en_json_son_cuota() -> None:
    respx.get(API).mock(return_value=httpx.Response(429))
    with pytest.raises(QuotaExhausted):
        await run()
    respx.get(API).mock(return_value=err("NOTOK", "Max rate limit reached"))
    with pytest.raises(QuotaExhausted):
        await run()


@respx.mock
async def test_cadena_de_pago_da_mensaje_propio() -> None:
    respx.get(API).mock(
        return_value=err("NOTOK", "Free API access is not supported for this chain. Upgrade")
    )
    with pytest.raises(Exception, match="plan de pago"):
        await run()


@respx.mock
@pytest.mark.parametrize("body", [b"<html>", b"[1,2]", b"null", b""])
async def test_json_mal_formado_o_inesperado(body: bytes) -> None:
    respx.get(API).mock(return_value=httpx.Response(200, content=body))
    with pytest.raises(Exception, match="Etherscan"):
        await run()


@respx.mock
async def test_error_de_red_no_filtra_la_clave() -> None:
    respx.get(API).mock(side_effect=httpx.ConnectError(f"fallo con {KEY}"))
    with pytest.raises(Exception, match="contactar") as exc:
        await run()
    assert KEY not in str(exc.value)


@respx.mock
async def test_5xx() -> None:
    respx.get(API).mock(return_value=httpx.Response(503))
    with pytest.raises(Exception, match="503"):
        await run()


@respx.mock
async def test_campos_hostiles_se_ignoran() -> None:
    hostile: list[Any] = [
        None,
        "texto",
        7,
        {"hash": 5},
        {"hash": "0xcorto"},
        tx(1, value={"x": 1}, timeStamp=[1], **{"from": 12, "to": None}),
        tx(2, value="-5", timeStamp="99999999999999999999", **{"from": "no", "to": ""}),
        tx(3, value="9" * 400),
    ]
    route(ok(["no", "texto"]), ok(hostile))
    out, _ = await run()
    assert out[0].properties == {"chain": "ethereum"}
    txs = [e for e in out if e.type_id == "rastro.CryptoTransaction"]
    assert len(txs) == 3 and all("amount" not in e.properties for e in txs)
    assert {e.value for e in out[1:] if e.type_id == "rastro.CryptoWallet"} == {OTHER.lower()}


@respx.mock
async def test_resultado_enorme_no_se_recorre_entero() -> None:
    route(ok("1"), ok([tx(n) for n in range(5_000)]))
    out, _ = await run(limit=5)
    assert sum(e.type_id == "rastro.CryptoTransaction" for e in out) == 5


@pytest.mark.parametrize(
    "bad", ["", "0x123", "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq", "0x" + "g" * 40, ME + "00"]
)
async def test_direccion_invalida_no_hace_peticiones(bad: str) -> None:
    with respx.mock(assert_all_called=False) as mock:
        r = mock.get(API).mock(return_value=ok("1"))
        with pytest.raises(Exception, match="dirección Ethereum"):
            await run(bad)
    assert r.call_count == 0


async def test_sin_clave_falla_sin_peticion() -> None:
    with pytest.raises(Exception, match="falta la clave"):
        await run(key=None)


@respx.mock
async def test_cadena_elegida_va_en_chainid_y_las_desconocidas_se_rechazan() -> None:
    r = route(ok("1"), ok([]))
    out, _ = await run(chain="polygon")
    assert r.calls[0].request.url.params["chainid"] == "137"
    assert out[0].properties["chain"] == "polygon"
    with pytest.raises(Exception, match="no admitida"):
        await run(chain="base")


def test_spec_y_manifiesto() -> None:
    s = spec(TID)
    assert s.active is False and s.requires_api_key == "etherscan" and s.source_id == "etherscan"
    assert s.disclaimer and not s.personal_data
