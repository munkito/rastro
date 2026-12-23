"""WHOIS inverso (ViewDNS y WhoisXML): términos, dominios hostiles, clave y límites."""

import json
from typing import Any

import httpx
import pytest
import respx
from contacts_tests_helpers import KEY, dump, pairs, run

from rastro_sdk.errors import QuotaExhausted

VDNS = "contacts.viewdns.reverse_whois"
WXML = "contacts.whoisxml.reverse_whois"
VURL = "https://api.viewdns.info/reversewhois/"
WURL = "https://reverse-whois.whoisxmlapi.com/api/v2"
EMAIL = "ana.ruiz@ejemplo.example"
HOSTILE = [
    "evil..com",
    "ev il.com",
    "http://x.com",
    "x.com/ruta",
    "a‮.com",
    "-a.com",
    "a.com\n",
    "solo",
    "a_b.com",
    "ñandú.es",
    "",
    "x" * 70 + ".com",
]
V_BODY: dict[str, Any] = {
    "query": {"tool": "reversewhois", "q": EMAIL},
    "response": {
        "result_count": "3",
        "total_pages": "1",
        "current_page": "1",
        "matches": [
            {"domain": "Ejemplo.COM.", "created_date": "2020-01-02", "registrar": "GoDaddy"},
            {"domain": "otro.es", "created_date": "x‮", "registrar": "Reg\x00istro"},
            {"domain": "otro.es"},
            *({"domain": d} for d in HOSTILE),
            "basura",
        ],
    },
}
W_BODY = {
    "domainsCount": 4,
    "domainsList": ["Ejemplo.COM.", "otro.es", "otro.es", *HOSTILE, 5, None],
    "nextPageSearchAfter": "tok",
}


def _mock(tid: str, body: Any = None, status: int = 200) -> respx.Route:
    if tid == VDNS:
        return respx.get(VURL).mock(return_value=httpx.Response(status, json=body or V_BODY))
    return respx.post(WURL).mock(return_value=httpx.Response(status, json=body or W_BODY))


@pytest.mark.parametrize("tid", [VDNS, WXML])
@respx.mock
async def test_only_valid_lowercase_domains_come_out(tid: str) -> None:
    _mock(tid)
    out, ctx = await run(tid, "rastro.EmailAddress", EMAIL)
    assert pairs(out) == [("rastro.Domain", "ejemplo.com"), ("rastro.Domain", "otro.es")]
    assert all(e.link_label for e in out)
    assert "‮" not in dump(out, ctx)


@respx.mock
async def test_viewdns_properties_and_request() -> None:
    route = _mock(VDNS)
    out, _ = await run(VDNS, "rastro.EmailAddress", EMAIL)
    assert out[0].properties == {"created_date": "2020-01-02", "registrar": "GoDaddy"}
    assert out[1].properties == {"registrar": "Reg istro"}
    p = route.calls.last.request.url.params
    assert p["apikey"] == KEY and p["q"] == EMAIL and p["output"] == "json"


@respx.mock
async def test_viewdns_key_and_term_never_in_provenance_logs_or_output() -> None:
    _mock(VDNS)
    out, ctx = await run(VDNS, "rastro.EmailAddress", EMAIL)
    everything = dump(out, ctx)
    assert KEY not in everything and EMAIL not in everything and "ruiz" not in everything
    assert ctx.raws and all("apikey" not in u.lower() and "?" in u for _, u in ctx.raws)
    assert ctx.raws[0][1] == "https://api.viewdns.info/reversewhois/?q={termino}&output=json"


@respx.mock
async def test_whoisxml_request_and_privacy() -> None:
    route = _mock(WXML)
    out, ctx = await run(WXML, "rastro.Organization", "Ejemplo S.L.")
    req = route.calls.last.request
    assert req.headers["X-Authentication-Token"] == KEY and KEY not in str(req.url)
    assert json.loads(req.content) == {
        "searchType": "current",
        "mode": "purchase",
        "responseFormat": "json",
        "basicSearchTerms": {"include": ["Ejemplo S.L."]},
    }
    everything = dump(out, ctx)
    assert KEY not in everything and "Ejemplo S.L." not in everything
    assert ctx.raws[0][1] == WURL


@pytest.mark.parametrize("tid", [VDNS, WXML])
@pytest.mark.parametrize("key", [None, "", "  "])
@respx.mock
async def test_missing_key_fails_without_request(tid: str, key: str | None) -> None:
    with pytest.raises(Exception, match="falta la clave de"):
        await run(tid, "rastro.Person", "Ana Ruiz", key=key)
    assert respx.calls.call_count == 0


@pytest.mark.parametrize("tid", [VDNS, WXML])
@pytest.mark.parametrize(
    "bad",
    ["", "   ", "x" * 201, "a\x00b", "ana‮ruiz", "a​b", "sin@", "a b@c.example", "@x.com"],
)
@respx.mock
async def test_hostile_term_fails_without_request(tid: str, bad: str) -> None:
    with pytest.raises(Exception, match=r"término|correo"):
        await run(tid, "rastro.Person", bad)
    assert respx.calls.call_count == 0


@pytest.mark.parametrize("tid", [VDNS, WXML])
@respx.mock
async def test_term_with_spaces_is_collapsed_and_200_chars_accepted(tid: str) -> None:
    route = _mock(tid, {"response": {"matches": []}, "domainsList": []})
    out, _ = await run(tid, "rastro.Person", "  Ana   Ruiz ")
    assert out == []
    sent = (
        route.calls.last.request.url.params["q"]
        if tid == VDNS
        else json.loads(route.calls.last.request.content)["basicSearchTerms"]["include"][0]
    )
    assert sent == "Ana Ruiz"
    await run(tid, "rastro.Organization", "x" * 200)


@pytest.mark.parametrize("tid", [VDNS, WXML])
@respx.mock
async def test_limit_is_respected(tid: str) -> None:
    doms = [f"d{i}.example.com" for i in range(40)]
    _mock(
        tid,
        {"response": {"matches": [{"domain": d} for d in doms]}, "domainsList": doms},
    )
    out, _ = await run(tid, "rastro.EmailAddress", EMAIL, limit=7)
    assert [e.value for e in out] == doms[:7]


@pytest.mark.parametrize("tid", [VDNS, WXML])
@pytest.mark.parametrize("code", [401, 403])
@respx.mock
async def test_rejected_key(tid: str, code: int) -> None:
    _mock(tid, {"x": 1}, code)
    name = "ViewDNS" if tid == VDNS else "WhoisXML"
    with pytest.raises(Exception, match=f"clave de {name} rechazada") as err:
        await run(tid, "rastro.EmailAddress", EMAIL)
    assert KEY not in str(err.value) and EMAIL not in str(err.value)


@pytest.mark.parametrize("tid", [VDNS, WXML])
@respx.mock
async def test_429_is_quota(tid: str) -> None:
    (respx.get(VURL) if tid == VDNS else respx.post(WURL)).mock(
        return_value=httpx.Response(429, headers={"Retry-After": "10"})
    )
    with pytest.raises(QuotaExhausted) as err:
        await run(tid, "rastro.EmailAddress", EMAIL)
    assert err.value.source == tid.rsplit(".", 1)[0] and err.value.retry_after == 10


@pytest.mark.parametrize("tid", [VDNS, WXML])
@respx.mock
async def test_broken_json_oversized_and_network_errors(tid: str) -> None:
    route = respx.get(VURL) if tid == VDNS else respx.post(WURL)
    route.mock(return_value=httpx.Response(200, text="<html>"))
    with pytest.raises(Exception, match="JSON"):
        await run(tid, "rastro.EmailAddress", EMAIL)
    route.mock(return_value=httpx.Response(200, text="x" * (1024 * 1024 + 1)))
    with pytest.raises(Exception, match="demasiado grande"):
        await run(tid, "rastro.EmailAddress", EMAIL)
    route.mock(side_effect=httpx.ConnectError(f"boom {KEY} {EMAIL}"))
    with pytest.raises(Exception, match="no se pudo contactar") as err:
        await run(tid, "rastro.EmailAddress", EMAIL)
    assert KEY not in str(err.value) and EMAIL not in str(err.value)
    route.mock(return_value=httpx.Response(500))
    with pytest.raises(Exception, match="respondió 500"):
        await run(tid, "rastro.EmailAddress", EMAIL)


@respx.mock
async def test_viewdns_error_inside_a_200() -> None:
    _mock(VDNS, {"response": {"error": "Invalid API key"}})
    with pytest.raises(Exception, match="clave de ViewDNS rechazada"):
        await run(VDNS, "rastro.EmailAddress", EMAIL)
    _mock(VDNS, {"response": {"error": f"algo raro con {KEY}"}})
    with pytest.raises(Exception, match="ViewDNS devolvió un error") as err:
        await run(VDNS, "rastro.EmailAddress", EMAIL)
    assert KEY not in str(err.value)


@pytest.mark.parametrize("tid", [VDNS, WXML])
@respx.mock
@pytest.mark.parametrize("body", [[], "x", {"response": []}, {"domainsList": "x"}, {}])
async def test_unexpected_shapes_give_no_results(tid: str, body: Any) -> None:
    _mock(tid, body or {"z": 1})
    out, _ = await run(tid, "rastro.EmailAddress", EMAIL)
    assert out == []
