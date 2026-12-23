"""Datos hostiles de las fuentes: tipos raros, listas enormes, textos gigantes y de control."""

import httpx
import respx
from threatintel_tests_helpers import KEY, SHA256, blob, run

BIG = "x" * 10_000


@respx.mock
async def test_threatfox_huge_list_is_capped_and_texts_clipped() -> None:
    rows = [
        {
            "ioc": f"{i}.example",
            "malware_printable": f"Fam{i}",
            "tags": [BIG] * 100,
            "ioc_type": BIG,
        }
        for i in range(500)
    ]
    respx.post("https://threatfox-api.abuse.ch/api/v1/").mock(
        return_value=httpx.Response(200, json={"query_status": "ok", "data": rows})
    )
    out, ctx = await run("threatintel.threatfox.ioc", "rastro.Domain", "x.example", limit=10_000)
    assert len(out) == 50
    for o in out:
        for v in o.properties.values():
            assert len(repr(v)) < 1500
    assert KEY not in blob(out, ctx)


@respx.mock
async def test_urlhaus_huge_url_list_is_capped_and_huge_urls_dropped() -> None:
    urls = [{"url": f"http://a.example/{i}"} for i in range(300)]
    urls.append({"url": "http://a.example/" + BIG})
    respx.post("https://urlhaus-api.abuse.ch/v1/host/").mock(
        return_value=httpx.Response(200, json={"query_status": "ok", "urls": urls})
    )
    out, _ = await run("threatintel.urlhaus.host", "rastro.Domain", "a.example")
    assert len(out) == 50 and all(len(o.value) < 100 for o in out)


@respx.mock
async def test_otx_pulses_with_control_chars_and_wrong_types() -> None:
    respx.get("https://otx.alienvault.com/api/v1/indicators/domain/a.example/general").mock(
        return_value=httpx.Response(
            200,
            json={
                "pulse_info": {"count": True, "pulses": [{"name": "a\x00b\nc" + BIG}] * 3},
                "reputation": "mala",
                "country_name": ["ES"],
                "validation": "no",
            },
        )
    )
    out, _ = await run("threatintel.otx.indicator", "rastro.Domain", "a.example")
    assert len(out) == 1  # sin propiedades válidas no se enriquece la entrada; un solo pulso
    camp = out[0]
    assert "\x00" not in camp.value and "\n" not in camp.value and len(camp.value) <= 255


@respx.mock
async def test_otx_pulse_info_wrong_type() -> None:
    respx.get("https://otx.alienvault.com/api/v1/indicators/file/" + SHA256 + "/general").mock(
        return_value=httpx.Response(200, json={"pulse_info": [1, 2], "validation": [None]})
    )
    out, _ = await run("threatintel.otx.indicator", "rastro.SHA256Hash", SHA256)
    assert out == []


@respx.mock
async def test_passive_dns_huge_response_is_capped() -> None:
    rows = [{"address": f"10.0.{i // 250}.{i % 250}", "record_type": "A"} for i in range(2000)]
    respx.get("https://otx.alienvault.com/api/v1/indicators/domain/a.example/passive_dns").mock(
        return_value=httpx.Response(200, json={"passive_dns": rows})
    )
    out, _ = await run("threatintel.otx.passive_dns", "rastro.Domain", "a.example", limit=10_000)
    assert len(out) == 50


@respx.mock
async def test_hybrid_and_pulsedive_wrong_types() -> None:
    respx.get(f"https://hybrid-analysis.com/api/v2/overview/{SHA256}").mock(
        return_value=httpx.Response(
            200,
            json={
                "verdict": 5,
                "threat_score": "alto",
                "vx_family": ["x"],
                "tags": "no",
                "size": -1,
            },
        )
    )
    out, _ = await run("threatintel.hybrid.hash", "rastro.SHA256Hash", SHA256)
    assert out == []
    respx.get("https://pulsedive.com/api/info.php").mock(
        return_value=httpx.Response(
            200,
            json={"indicator": "x", "risk": 5, "threats": "no", "feeds": [1], "riskfactors": {}},
        )
    )
    out, _ = await run("threatintel.pulsedive.indicator", "rastro.Domain", "a.example")
    assert out == []


@respx.mock
async def test_urlscan_results_not_a_list() -> None:
    respx.get("https://urlscan.io/api/v1/search/").mock(
        return_value=httpx.Response(200, json={"results": {"a": 1}})
    )
    out, _ = await run("threatintel.urlscan.search", "rastro.Domain", "a.example")
    assert out == []
