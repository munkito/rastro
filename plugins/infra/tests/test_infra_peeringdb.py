"""Transform `infra.peeringdb.as_network` con respuestas grabadas."""

import httpx
import pytest
import respx
from infra_tests_helpers import run, run_raw

from rastro_sdk.errors import QuotaExhausted

NET = "https://www.peeringdb.com/api/net"
TID = "infra.peeringdb.as_network"


def net(**extra: object) -> dict[str, object]:
    return {
        "data": [
            {
                "id": 433,
                "asn": 15169,
                "name": "Google",
                "org_id": 1234,
                "netixlan_set": [
                    {"name": "DE-CIX Frankfurt", "speed": 100000},
                    {"name": "AMS-IX", "speed": 10000},
                    {"name": "AMS-IX", "speed": 20000},
                    {"speed": 1},
                    "raro",
                ],
                **extra,
            }
        ],
        "meta": {},
    }


@respx.mock
async def test_organizacion_e_ix_con_kind() -> None:
    route = respx.get(NET).mock(return_value=httpx.Response(200, json=net()))
    org = respx.get("https://www.peeringdb.com/api/org/1234").mock(
        return_value=httpx.Response(200, json={"data": [{"id": 1234, "name": "Google LLC"}]})
    )
    out, ctx = await run_raw(TID, "rastro.AS", "AS15169")
    assert [(e.value, e.link_label, e.properties) for e in out] == [
        ("Google LLC", "titular", {}),
        ("AMS-IX", "presente en el IX", {"kind": "ix"}),
        ("DE-CIX Frankfurt", "presente en el IX", {"kind": "ix"}),
    ]
    assert route.calls.last.request.url.params["asn"] == "15169"
    assert org.call_count == 1 and len(ctx.raws) == 2


@respx.mock
async def test_organizacion_ya_expandida_no_pide_otra_vez() -> None:
    respx.get(NET).mock(return_value=httpx.Response(200, json=net(org={"name": "Google LLC"})))
    other = respx.get("https://www.peeringdb.com/api/org/1234").mock(
        return_value=httpx.Response(500)
    )
    out, _ = await run(TID, "rastro.AS", "15169")
    assert out[0][1] == "Google LLC" and other.call_count == 0


@respx.mock
async def test_si_falla_la_organizacion_usa_el_nombre_de_la_red() -> None:
    respx.get(NET).mock(return_value=httpx.Response(200, json=net()))
    respx.get("https://www.peeringdb.com/api/org/1234").mock(return_value=httpx.Response(404))
    out, _ = await run(TID, "rastro.AS", "AS15169")
    assert out[0] == ("rastro.Organization", "Google", "titular")


@respx.mock
async def test_sin_red_en_peeringdb_da_cero() -> None:
    respx.get(NET).mock(return_value=httpx.Response(200, json={"data": [], "meta": {}}))
    out, ctx = await run(TID, "rastro.AS", "AS64496")
    assert out == [] and any("no tiene la red" in m for _, m in ctx.logs)


@respx.mock
@pytest.mark.parametrize("body", [{}, {"data": None}, {"data": "x"}, [], {"data": [None, 3]}])
async def test_campos_inesperados_dan_cero(body: object) -> None:
    respx.get(NET).mock(return_value=httpx.Response(200, json=body))
    out, _ = await run(TID, "rastro.AS", "AS15169")
    assert out == []


@respx.mock
async def test_429_da_source_quota_con_la_espera_del_detalle() -> None:
    respx.get(NET).mock(
        return_value=httpx.Response(
            429, json={"detail": "Request was throttled. Expected available in 25 seconds."}
        )
    )
    with pytest.raises(QuotaExhausted) as exc:
        await run(TID, "rastro.AS", "AS15169")
    assert exc.value.source == "infra.peeringdb" and exc.value.retry_after == 25.0


@respx.mock
async def test_429_con_retry_after_manda_la_cabecera() -> None:
    respx.get(NET).mock(return_value=httpx.Response(429, headers={"Retry-After": "60"}))
    with pytest.raises(QuotaExhausted) as exc:
        await run(TID, "rastro.AS", "AS15169")
    assert exc.value.retry_after == 60.0


@respx.mock
async def test_json_roto_y_entrada_invalida() -> None:
    route = respx.get(NET).mock(return_value=httpx.Response(200, text="<html>"))
    with pytest.raises(Exception, match="no devolvió JSON válido"):
        await run(TID, "rastro.AS", "AS15169")
    route.reset()
    for bad in ("", "AS", "ASx", "1; drop"):
        with pytest.raises(Exception, match="no es un número de AS"):
            await run(TID, "rastro.AS", bad)
    assert route.call_count == 0


@respx.mock
async def test_limite_de_resultados() -> None:
    rows = [{"name": f"IX-{i}"} for i in range(30)]
    respx.get(NET).mock(
        return_value=httpx.Response(
            200, json={"data": [{"name": "Red", "org": {"name": "O"}, "netixlan_set": rows}]}
        )
    )
    out, _ = await run(TID, "rastro.AS", "AS64496", limit=4)
    assert len(out) == 4 and out[0][1] == "O"
