"""OTX y urlscan.io: rutas, consulta enviada, mapeo y que urlscan nunca envía un escaneo."""

import httpx
import pytest
import respx
from threatintel_tests_helpers import KEY, SHA256, blob, run

OTX = "https://otx.alienvault.com/api/v1/indicators"
SEARCH = "https://urlscan.io/api/v1/search/"
SCAN = "https://urlscan.io/api/v1/scan/"
UUID = "0f0f0f0f-1111-2222-3333-444444444444"


@respx.mock
async def test_otx_indicator_maps_pulses_and_reputation() -> None:
    r = respx.get(f"{OTX}/IPv4/203.0.113.5/general").mock(
        return_value=httpx.Response(
            200,
            json={
                "reputation": -3,
                "country_name": "Spain",
                "asn": "AS64500 Ejemplo",
                "validation": [{"name": "Falso positivo"}, {"message": "m"}, {"x": 1}, 5],
                "pulse_info": {
                    "count": 2,
                    "pulses": [
                        {"name": "Campaña X", "created": "2026-05-01T10:00:00", "tags": ["a", 3]},
                        {"name": "campaña x"},
                        {"name": None},
                        {"name": "Otra", "created": "ayer", "adversary": "APT1"},
                        "no",
                    ],
                },
            },
        )
    )
    out, ctx = await run("threatintel.otx.indicator", "rastro.IPv4Address", "203.0.113.5")
    assert r.calls.last.request.headers["X-OTX-API-KEY"] == KEY
    assert [(o.type_id, o.value) for o in out] == [
        ("rastro.IPv4Address", "203.0.113.5"),
        ("rastro.Campaign", "Campaña X"),
        ("rastro.Campaign", "Otra"),
    ]
    assert out[0].properties["otx_pulse_count"] == 2
    assert out[0].properties["otx_reputation"] == -3
    assert out[0].properties["otx_validation"] == ["Falso positivo", "m"]
    assert out[1].properties["start_date"] == "2026-05-01"
    assert "start_date" not in out[2].properties
    assert KEY not in blob(out, ctx)


@respx.mock
@pytest.mark.parametrize(
    ("type_id", "value", "path"),
    [
        ("rastro.IPv6Address", "2001:db8::1", "IPv6/2001%3Adb8%3A%3A1"),
        ("rastro.SHA256Hash", SHA256, f"file/{SHA256}"),
        ("rastro.URL", "http://a.example/x?y=1#z", "url/http%3A%2F%2Fa.example%2Fx%3Fy%3D1%23z"),
        ("rastro.Domain", "BÜCHER.example", "domain/xn--bcher-kva.example"),
    ],
)
async def test_otx_indicator_paths(type_id: str, value: str, path: str) -> None:
    r = respx.get(f"{OTX}/{path}/general").mock(
        return_value=httpx.Response(200, json={"pulse_info": {"count": 0, "pulses": []}})
    )
    out, _ = await run("threatintel.otx.indicator", type_id, value)
    assert r.call_count == 1
    assert out[0].properties == {"otx_pulse_count": 0}


@respx.mock
async def test_otx_404_is_no_data() -> None:
    respx.get(f"{OTX}/domain/nuevo.example/general").mock(return_value=httpx.Response(404))
    out, ctx = await run("threatintel.otx.indicator", "rastro.Domain", "nuevo.example")
    assert out == [] and ctx.logs


@respx.mock
async def test_otx_passive_dns_domain_merges_dates() -> None:
    respx.get(f"{OTX}/domain/malo.example/passive_dns").mock(
        return_value=httpx.Response(
            200,
            json={
                "passive_dns": [
                    {
                        "address": "203.0.113.5",
                        "record_type": "A",
                        "first": "2026-03-01T00:00:00",
                        "last": "2026-04-01T00:00:00",
                    },
                    {
                        "address": "203.0.113.5",
                        "record_type": "A",
                        "first": "2026-01-01T00:00:00",
                        "last": "2026-02-01T00:00:00",
                    },
                    {
                        "address": "2001:db8::1",
                        "record_type": "AAAA",
                        "first": "2026-05-01",
                        "last": "2026-05-02",
                    },
                    {"address": "ns1.dns.example.", "record_type": "NS"},
                    {"address": "no es ip", "record_type": "A"},
                    {"address": "10.0.0.1", "record_type": "TXT"},
                    {"address": "malo.example", "record_type": "CNAME"},
                    {"address": 5, "record_type": "A"},
                ]
            },
        )
    )
    out, ctx = await run("threatintel.otx.passive_dns", "rastro.Domain", "malo.example")
    got = {(o.type_id, o.value): o.link_label for o in out}
    assert got == {
        ("rastro.IPv6Address", "2001:db8::1"): "AAAA · 2026-05-01 → 2026-05-02",
        ("rastro.IPv4Address", "203.0.113.5"): "A · 2026-01-01 → 2026-04-01",
        ("rastro.DNSName", "ns1.dns.example"): "NS · fechas desconocidas",
    }
    assert KEY not in blob(out, ctx)


@respx.mock
async def test_otx_passive_dns_ip_gives_names() -> None:
    respx.get(f"{OTX}/IPv4/203.0.113.5/passive_dns").mock(
        return_value=httpx.Response(
            200,
            json={
                "passive_dns": [
                    {"address": "203.0.113.5", "record_type": "A", "hostname": "Web.Malo.example"},
                    {"address": "203.0.113.5", "record_type": "A", "hostname": "no valido!"},
                    {"address": "203.0.113.5", "record_type": "NS", "hostname": "otro.example"},
                ]
            },
        )
    )
    out, _ = await run("threatintel.otx.passive_dns", "rastro.IPv4Address", "203.0.113.5")
    assert [(o.type_id, o.value) for o in out] == [("rastro.DNSName", "web.malo.example")]


@respx.mock
async def test_urlscan_search_query_and_mapping_without_scan() -> None:
    scan = respx.post(SCAN).mock(return_value=httpx.Response(200, json={}))
    r = respx.get(SEARCH).mock(
        return_value=httpx.Response(
            200,
            json={
                "results": [
                    {
                        "_id": UUID,
                        "task": {
                            "url": "https://malo.example/login",
                            "time": "2026-12-01T10:00:00Z",
                        },
                        "page": {"ip": "203.0.113.5", "country": "ES"},
                    },
                    {
                        "_id": "no-uuid",
                        "task": {"url": "https://malo.example/login"},
                        "page": {"ip": "203.0.113.5"},
                    },
                    {"task": {"url": "https://malo.example/b"}, "page": {"ip": "2001:db8::2"}},
                    {"task": {"url": "javascript:x"}, "page": {"ip": "no ip"}},
                    {"task": "x", "page": 7},
                ]
            },
        )
    )
    out, ctx = await run("threatintel.urlscan.search", "rastro.Domain", "malo.example")
    req = r.calls.last.request
    assert req.headers["API-Key"] == KEY and KEY not in str(req.url)
    assert req.url.params["q"] == 'domain:"malo.example"' and req.url.params["size"] == "50"
    assert [(o.type_id, o.value) for o in out] == [
        ("rastro.URL", "https://malo.example/login"),
        ("rastro.URL", "https://malo.example/b"),
        ("rastro.IPv4Address", "203.0.113.5"),
        ("rastro.IPv6Address", "2001:db8::2"),
    ]
    assert out[0].properties["urlscan_result"] == f"https://urlscan.io/result/{UUID}/"
    assert scan.call_count == 0 and KEY not in blob(out, ctx)


@respx.mock
async def test_urlscan_ip_query_skips_the_input_ip_and_caps_at_fifty() -> None:
    results = [
        {"task": {"url": f"https://a{i}.example/"}, "page": {"ip": "203.0.113.5"}}
        for i in range(80)
    ]
    r = respx.get(SEARCH).mock(return_value=httpx.Response(200, json={"results": results}))
    out, ctx = await run("threatintel.urlscan.search", "rastro.IPv4Address", "203.0.113.5")
    assert r.calls.last.request.url.params["q"] == 'ip:"203.0.113.5"'
    assert len(out) == 50 and {o.type_id for o in out} == {"rastro.URL"}
    assert any("se muestran" in m for _, m in ctx.logs)


@respx.mock
async def test_urlscan_keeps_room_for_ips_when_capped() -> None:
    results = [
        {"task": {"url": f"https://a{i}.example/"}, "page": {"ip": f"198.51.100.{i % 20}"}}
        for i in range(80)
    ]
    respx.get(SEARCH).mock(return_value=httpx.Response(200, json={"results": results}))
    out, _ = await run("threatintel.urlscan.search", "rastro.Domain", "a.example")
    assert len(out) == 50
    assert sum(o.type_id == "rastro.IPv4Address" for o in out) == 10


@pytest.mark.parametrize("bad", ['x" OR domain:"y', "a b.example", "", "bad..example"])
async def test_urlscan_rejects_query_injection_before_any_request(bad: str) -> None:
    with pytest.raises(Exception, match="no es"):
        await run("threatintel.urlscan.search", "rastro.Domain", bad)
