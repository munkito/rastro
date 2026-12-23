"""abuse.ch (URLhaus, ThreatFox, MalwareBazaar): cuerpos enviados, mapeo y estados de la API."""

import json

import httpx
import pytest
import respx
from threatintel_tests_helpers import KEY, MD5, SHA256, blob, run

HOST = "https://urlhaus-api.abuse.ch/v1/host/"
URL = "https://urlhaus-api.abuse.ch/v1/url/"
FOX = "https://threatfox-api.abuse.ch/api/v1/"
MB = "https://mb-api.abuse.ch/api/v1/"


@respx.mock
async def test_urlhaus_host_maps_urls_and_enriches_host() -> None:
    r = respx.post(HOST).mock(
        return_value=httpx.Response(
            200,
            json={
                "query_status": "ok",
                "url_count": "3",
                "blacklists": {"spamhaus_dbl": "malware_domain", "surbl": "not listed"},
                "urls": [
                    {
                        "url": "http://malo.example/a.exe",
                        "url_status": "online",
                        "threat": "malware_download",
                        "tags": ["Mozi", "Mozi", 7, None],
                        "urlhaus_reference": "https://urlhaus.abuse.ch/url/9/",
                    },
                    {"url": "http://malo.example/a.exe"},
                    {"url": "javascript:alert(1)"},
                    {"url": 5},
                    "x",
                ],
            },
        )
    )
    out, ctx = await run("threatintel.urlhaus.host", "rastro.Domain", "MALO.example.")
    req = r.calls.last.request
    assert req.headers["Auth-Key"] == KEY and req.content == b"host=malo.example"
    assert [(o.type_id, o.value) for o in out] == [
        ("rastro.Domain", "MALO.example."),
        ("rastro.URL", "http://malo.example/a.exe"),
    ]
    assert out[0].properties["urlhaus_url_count"] == 3
    assert out[0].properties["urlhaus_blacklists"] == ["spamhaus_dbl: malware_domain"]
    url = out[1].properties
    assert url["urlhaus_tags"] == ["Mozi"] and url["urlhaus_status"] == "online"
    assert url["urlhaus_reference"] == "https://urlhaus.abuse.ch/url/9/"
    assert KEY not in blob(out, ctx)


@respx.mock
async def test_urlhaus_reference_off_site_is_dropped() -> None:
    respx.post(HOST).mock(
        return_value=httpx.Response(
            200,
            json={
                "query_status": "ok",
                "urls": [{"url": "http://a.example/x", "urlhaus_reference": "https://evil.test/"}],
            },
        )
    )
    out, _ = await run("threatintel.urlhaus.host", "rastro.IPv4Address", "203.0.113.9")
    assert "urlhaus_reference" not in out[0].properties


@respx.mock
@pytest.mark.parametrize("status", ["no_results", "no_result"])
async def test_urlhaus_unknown_host_is_empty(status: str) -> None:
    respx.post(HOST).mock(return_value=httpx.Response(200, json={"query_status": status}))
    out, ctx = await run("threatintel.urlhaus.host", "rastro.Domain", "limpio.example")
    assert out == [] and ctx.logs and KEY not in repr(ctx.logs)


@respx.mock
async def test_urlhaus_invalid_host_uses_own_text() -> None:
    respx.post(HOST).mock(
        return_value=httpx.Response(200, json={"query_status": "invalid_host", "msg": KEY})
    )
    with pytest.raises(Exception, match="no acepta ese host") as exc:
        await run("threatintel.urlhaus.host", "rastro.Domain", "x.example")
    assert KEY not in str(exc.value)


@respx.mock
async def test_urlhaus_status_must_be_a_string() -> None:
    respx.post(HOST).mock(return_value=httpx.Response(200, json={"query_status": ["ok"]}))
    with pytest.raises(Exception, match="inesperada"):
        await run("threatintel.urlhaus.host", "rastro.Domain", "x.example")


@respx.mock
async def test_urlhaus_url_gives_families_without_duplicates() -> None:
    r = respx.post(URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "query_status": "ok",
                "url_status": "offline",
                "payloads": [
                    {"signature": "Mozi"},
                    {"signature": "mozi"},
                    {"signature": None},
                    {"signature": "Gafgyt"},
                    {"signature": {"x": 1}},
                ],
            },
        )
    )
    out, _ = await run("threatintel.urlhaus.url", "rastro.URL", "http://malo.example/a.exe")
    assert r.calls.last.request.content == b"url=http%3A%2F%2Fmalo.example%2Fa.exe"
    assert [(o.type_id, o.value) for o in out] == [
        ("rastro.URL", "http://malo.example/a.exe"),
        ("rastro.Malware", "Mozi"),
        ("rastro.Malware", "Gafgyt"),
    ]
    assert out[0].properties == {"urlhaus_status": "offline"}


@respx.mock
async def test_urlhaus_wrong_input_kind() -> None:
    with pytest.raises(Exception, match="URL"):
        await run("threatintel.urlhaus.host", "rastro.URL", "http://malo.example/")


@respx.mock
async def test_threatfox_ioc_search_body_and_mapping() -> None:
    r = respx.post(FOX).mock(
        return_value=httpx.Response(
            200,
            json={
                "query_status": "ok",
                "data": [
                    {
                        "ioc": "1.2.3.4:443",
                        "ioc_type": "ip:port",
                        "malware": "win.cobalt_strike",
                        "malware_printable": "Cobalt Strike",
                        "malware_alias": "Beacon,, Beacon",
                        "confidence_level": 100,
                    },
                    {
                        "ioc": "1.2.3.4:80",
                        "malware_printable": "Cobalt Strike",
                        "confidence_level": 250,
                    },
                    {
                        "ioc": "x",
                        "malware_printable": "Unknown malware",
                        "confidence_level": "alto",
                    },
                    {"ioc": None},
                    {"ioc": "1.2.3.4:443"},
                ],
            },
        )
    )
    out, ctx = await run("threatintel.threatfox.ioc", "rastro.IPv4Address", "1.2.3.4")
    assert json.loads(r.calls.last.request.content) == {
        "query": "search_ioc",
        "search_term": "1.2.3.4",
        "exact_match": True,
    }
    assert r.calls.last.request.headers["Auth-Key"] == KEY
    kinds = [(o.type_id, o.value) for o in out]
    assert kinds == [
        ("rastro.Indicator", "1.2.3.4:443"),
        ("rastro.Indicator", "1.2.3.4:80"),
        ("rastro.Indicator", "x"),
        ("rastro.Malware", "Cobalt Strike"),
    ]
    assert out[0].properties["confidence"] == 100 and out[0].properties["kind"] == "ip:port"
    assert "confidence" not in out[1].properties and "confidence" not in out[2].properties
    assert out[3].properties["aliases"] == ["Beacon"]
    assert out[3].properties["family"] == "win.cobalt_strike"
    assert KEY not in blob(out, ctx)


@respx.mock
async def test_threatfox_hash_uses_search_hash() -> None:
    r = respx.post(FOX).mock(
        return_value=httpx.Response(200, json={"query_status": "no_result", "data": "No results"})
    )
    out, _ = await run("threatintel.threatfox.ioc", "rastro.MD5Hash", MD5.upper())
    assert out == []
    assert json.loads(r.calls.last.request.content) == {"query": "search_hash", "hash": MD5}


@respx.mock
async def test_threatfox_illegal_term() -> None:
    respx.post(FOX).mock(
        return_value=httpx.Response(200, json={"query_status": "illegal_search_term"})
    )
    with pytest.raises(Exception, match="término"):
        await run("threatintel.threatfox.ioc", "rastro.Domain", "x.example")


@respx.mock
async def test_threatfox_data_not_a_list_is_empty() -> None:
    respx.post(FOX).mock(return_value=httpx.Response(200, json={"query_status": "ok", "data": "x"}))
    out, _ = await run("threatintel.threatfox.ioc", "rastro.Domain", "x.example")
    assert out == []


@respx.mock
async def test_malwarebazaar_maps_file_and_family() -> None:
    r = respx.post(MB).mock(
        return_value=httpx.Response(
            200,
            json={
                "query_status": "ok",
                "data": [
                    {
                        "sha256_hash": SHA256.upper(),
                        "file_name": None,
                        "file_size": "grande",
                        "signature": "Emotet",
                        "tags": ["exe", "x" * 500],
                    },
                    {
                        "sha256_hash": "corto",
                        "file_name": "b.dll",
                        "file_size": 10,
                        "signature": "emotet",
                    },
                ],
            },
        )
    )
    out, ctx = await run("threatintel.malwarebazaar.hash", "rastro.Hash", SHA256.upper())
    assert r.calls.last.request.content == f"query=get_info&hash={SHA256}".encode()
    assert [(o.type_id, o.value) for o in out] == [
        ("rastro.File", SHA256),
        ("rastro.File", "b.dll"),
        ("rastro.Malware", "Emotet"),
    ]
    assert "size" not in out[0].properties and out[1].properties["size"] == 10
    assert "sha256" not in out[1].properties
    assert all(len(t) <= 64 for t in out[0].properties["tags"])
    assert KEY not in blob(out, ctx)


@respx.mock
async def test_malwarebazaar_not_found_and_illegal() -> None:
    respx.post(MB).mock(return_value=httpx.Response(200, json={"query_status": "hash_not_found"}))
    out, _ = await run("threatintel.malwarebazaar.hash", "rastro.SHA256Hash", SHA256)
    assert out == []
    respx.post(MB).mock(return_value=httpx.Response(200, json={"query_status": "illegal_hash"}))
    with pytest.raises(Exception, match="no acepta ese hash"):
        await run("threatintel.malwarebazaar.hash", "rastro.SHA256Hash", SHA256)


@pytest.mark.parametrize("bad", ["", "xyz", "a" * 31, "g" * 64, "a" * 65])
async def test_hash_inputs_are_validated_before_any_request(bad: str) -> None:
    with pytest.raises(Exception, match="no es un hash"):
        await run("threatintel.malwarebazaar.hash", "rastro.Hash", bad)
