"""Transforms de mnemonic PassiveDNS con respuestas grabadas."""

import httpx
import pytest
import respx
from infra_tests_helpers import run

from rastro_sdk.errors import QuotaExhausted

BASE = "https://api.mnemonic.no/pdns/v3"
T0, T1 = 1389113520000, 1659945600000  # 2014-01-07 y 2022-08-08


def rec(query: str, answer: str, rrtype: str, first: int = T0, last: int = T1) -> dict[str, object]:
    return {
        "query": query,
        "answer": answer,
        "rrtype": rrtype,
        "firstSeenTimestamp": first,
        "lastSeenTimestamp": last,
        "times": 3,
        "tlp": "white",
    }


def body(*rows: dict[str, object], **extra: object) -> dict[str, object]:
    return {"responseCode": 200, "count": len(rows), "data": list(rows), **extra}


@respx.mock
async def test_dns_history_ip_y_nombres_con_fechas_y_tipo() -> None:
    route = respx.get(f"{BASE}/ejemplo.com").mock(
        return_value=httpx.Response(
            200,
            json=body(
                rec("ejemplo.com", "192.0.2.1", "a"),
                rec("ejemplo.com", "192.0.2.1", "a", first=T1 - 86400000 * 5),
                rec("ejemplo.com", "2001:db8::1", "aaaa"),
                rec("ejemplo.com", "ns1.Ejemplo.net.", "ns"),
                rec("ejemplo.com", "v=spf1 -all", "txt"),
                rec("ejemplo.com", "no-es-ip", "a"),
            ),
        )
    )
    out, ctx = await run("infra.mnemonic.dns_history", "rastro.Domain", "Ejemplo.com.")
    assert ("rastro.IPv4Address", "192.0.2.1", "A · 2014-01-07 → 2022-08-08") in out
    assert ("rastro.IPv6Address", "2001:db8::1", "AAAA · 2014-01-07 → 2022-08-08") in out
    assert ("rastro.DNSName", "ns1.ejemplo.net", "NS · 2014-01-07 → 2022-08-08") in out
    assert len(out) == 3  # sin duplicados, TXT ni IP inválida
    assert route.calls.last.request.url.params["limit"] == "500"
    assert len(ctx.raws) == 1


@respx.mock
async def test_ip_history_nombres() -> None:
    respx.get(f"{BASE}/192.0.2.1").mock(
        return_value=httpx.Response(
            200,
            json=body(
                rec("www.ejemplo.com", "192.0.2.1", "a"),
                rec("otro.ejemplo.org.", "192.0.2.1", "a", first=0, last=0),
                rec("x.ejemplo.com", "192.0.2.1", "cname"),
            ),
        )
    )
    out, _ = await run("infra.mnemonic.ip_history", "rastro.IPv4Address", "192.0.2.1")
    assert out == [
        ("rastro.DNSName", "www.ejemplo.com", "A · 2014-01-07 → 2022-08-08"),
        ("rastro.DNSName", "otro.ejemplo.org", "A · fechas desconocidas"),
    ]


@respx.mock
async def test_resultado_parcial_avisa_y_no_inventa_fechas() -> None:
    respx.get(f"{BASE}/ejemplo.com").mock(
        return_value=httpx.Response(
            200,
            json=body(rec("ejemplo.com", "192.0.2.1", "a", first=0, last=0), partialResult=True),
        )
    )
    out, ctx = await run("infra.mnemonic.dns_history", "rastro.Domain", "ejemplo.com")
    assert out == [("rastro.IPv4Address", "192.0.2.1", "A · fechas desconocidas")]
    assert any(lvl == "warning" and "parcial" in m for lvl, m in ctx.logs)


@respx.mock
async def test_resultado_parcial_en_metadata() -> None:
    respx.get(f"{BASE}/ejemplo.com").mock(
        return_value=httpx.Response(200, json=body(metaData={"partialResult": True}))
    )
    _, ctx = await run("infra.mnemonic.dns_history", "rastro.Domain", "ejemplo.com")
    assert any("parcial" in m for _, m in ctx.logs)


@respx.mock
async def test_402_da_source_quota_con_la_espera_de_mnemonic() -> None:
    respx.get(f"{BASE}/ejemplo.com").mock(
        return_value=httpx.Response(
            402,
            json={
                "responseCode": 402,
                "messages": [{"message": "Quota exceeded"}],
                "metaData": {"millisUntilResourcesAvailable": 45000},
            },
        )
    )
    with pytest.raises(QuotaExhausted) as exc:
        await run("infra.mnemonic.dns_history", "rastro.Domain", "ejemplo.com")
    assert exc.value.source == "infra.mnemonic" and exc.value.retry_after == 45.0


@respx.mock
async def test_429_usa_retry_after_y_402_sin_cuerpo_util_da_none() -> None:
    respx.get(f"{BASE}/a.com").mock(
        return_value=httpx.Response(429, headers={"Retry-After": "120"}, text="slow down")
    )
    respx.get(f"{BASE}/b.com").mock(return_value=httpx.Response(402, text="<html>"))
    with pytest.raises(QuotaExhausted) as one:
        await run("infra.mnemonic.dns_history", "rastro.Domain", "a.com")
    with pytest.raises(QuotaExhausted) as two:
        await run("infra.mnemonic.dns_history", "rastro.Domain", "b.com")
    assert one.value.retry_after == 120.0 and two.value.retry_after is None


@respx.mock
@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, json={"responseCode": 200}),
        httpx.Response(200, json={"data": None}),
        httpx.Response(200, json={"data": [1, "x", None, {"rrtype": "a"}]}),
        httpx.Response(200, json=body({"rrtype": "a", "answer": "192.0.2.1", "query": 5})),
        httpx.Response(404, json={"responseCode": 404}),
    ],
)
async def test_vacias_y_campos_inesperados_dan_lista(response: httpx.Response) -> None:
    respx.get(f"{BASE}/ejemplo.com").mock(return_value=response)
    out, _ = await run("infra.mnemonic.dns_history", "rastro.Domain", "ejemplo.com")
    assert len([o for o in out if o[1] != "192.0.2.1"]) == 0


@respx.mock
async def test_json_roto_y_error_de_servidor() -> None:
    respx.get(f"{BASE}/roto.com").mock(return_value=httpx.Response(200, text="{no json"))
    respx.get(f"{BASE}/caido.com").mock(return_value=httpx.Response(503))
    with pytest.raises(Exception, match="no devolvió JSON válido"):
        await run("infra.mnemonic.dns_history", "rastro.Domain", "roto.com")
    with pytest.raises(Exception, match="respondió 503"):
        await run("infra.mnemonic.dns_history", "rastro.Domain", "caido.com")


@respx.mock
async def test_entradas_invalidas_no_hacen_peticion() -> None:
    route = respx.get(url__startswith=BASE).mock(return_value=httpx.Response(200, json=body()))
    with pytest.raises(Exception, match="no es una IP"):
        await run("infra.mnemonic.ip_history", "rastro.IPv4Address", "no-es-ip")
    for bad in ("", "a/b", "a b"):
        with pytest.raises(Exception, match="no es un nombre DNS"):
            await run("infra.mnemonic.dns_history", "rastro.Domain", bad)
    assert route.call_count == 0


@respx.mock
async def test_limite() -> None:
    rows = [rec("e.com", f"192.0.2.{i}", "a") for i in range(1, 40)]
    respx.get(f"{BASE}/e.com").mock(return_value=httpx.Response(200, json=body(*rows)))
    out, ctx = await run("infra.mnemonic.dns_history", "rastro.Domain", "e.com", limit=5)
    assert len(out) == 5 and any("se muestran 5" in m for _, m in ctx.logs)
