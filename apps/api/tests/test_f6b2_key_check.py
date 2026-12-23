"""F6b-2 (ADR 0016, F6b2-05/06): comprobar una clave con el `key_check` del manifiesto.

Sin red: respx simula la fuente. abuse.ch y VirusTotal son el criterio de aceptación de la fase.
"""

import base64
from typing import Any

import httpx
import pytest
import respx

from rastro_api.core.secrets.key_check import KeyCheckError, check_key, parse_key_check

SECRET = "s3cr3t-KEY-0123456789"
ABUSE = {
    "method": "POST",
    "url": "https://mb-api.abuse.ch/api/v1/",
    "auth": {"in": "header", "name": "Auth-Key"},
    "form": {"query": "get_info", "hash": "0" * 64},
    "ok": [200],
    "rejected": [401],
}
VT = {
    "url": "https://www.virustotal.com/api/v3/ip_addresses/8.8.8.8",
    "auth": {"in": "header", "name": "x-apikey"},
    "rejected": [401, 403],
    "cost": "quota",
}


async def run(raw: dict[str, Any], secret: str = SECRET) -> str:
    return await check_key(parse_key_check(raw), secret)


@pytest.mark.parametrize(("status", "expected"), [(200, "valid"), (401, "rejected")])
async def test_abusech(status: int, expected: str) -> None:
    with respx.mock() as mock:
        route = mock.post(ABUSE["url"]).mock(
            return_value=httpx.Response(status, json={"query_status": "hash_not_found"})
        )
        assert await run(ABUSE) == expected
    sent = route.calls.last.request
    assert sent.headers["Auth-Key"] == SECRET
    assert b"query=get_info" in sent.content


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (200, "valid"),
        (401, "rejected"),
        (403, "rejected"),
        (429, "quota"),
        (503, "unreachable"),
        (418, "unknown"),
        (302, "unknown"),
    ],
)
async def test_virustotal(status: int, expected: str) -> None:
    with respx.mock() as mock:
        mock.get(VT["url"]).mock(
            return_value=httpx.Response(status, headers={"location": "https://evil.example/"})
        )
        assert await run(VT) == expected


async def test_no_sigue_redirecciones() -> None:
    with respx.mock(assert_all_called=False) as mock:
        mock.get(VT["url"]).mock(
            return_value=httpx.Response(302, headers={"location": "https://evil.example/x"})
        )
        evil = mock.get("https://evil.example/x").mock(return_value=httpx.Response(200))
        assert await run(VT) == "unknown"
        assert not evil.called


async def test_red_caida_es_unreachable() -> None:
    with respx.mock() as mock:
        mock.get(VT["url"]).mock(side_effect=httpx.ConnectError("boom"))
        assert await run(VT) == "unreachable"


@pytest.mark.parametrize(
    ("auth", "check"),
    [
        ({"in": "query", "name": "key"}, lambda r: r.url.params["key"] == SECRET),
        ({"in": "bearer"}, lambda r: r.headers["Authorization"] == f"Bearer {SECRET}"),
        (
            {"in": "header", "name": "Authorization", "prefix": "Api-Key "},
            lambda r: r.headers["Authorization"] == f"Api-Key {SECRET}",
        ),
        (
            {"in": "basic"},
            lambda r: (
                r.headers["Authorization"]
                == "Basic " + base64.b64encode(f"{SECRET}:".encode()).decode()
            ),
        ),
        (
            {"in": "basic", "username": "1234"},
            lambda r: (
                r.headers["Authorization"]
                == "Basic " + base64.b64encode(f"1234:{SECRET}".encode()).decode()
            ),
        ),
    ],
)
async def test_donde_va_la_clave(auth: dict[str, str], check: Any) -> None:
    url = "https://api.example.org/check"
    with respx.mock() as mock:
        route = mock.get(url__startswith=url).mock(return_value=httpx.Response(200))
        assert await run({"url": url, "auth": auth}) == "valid"
    assert check(route.calls.last.request)


async def test_error_en_el_json_con_200_es_rechazada() -> None:
    raw = {
        "url": "https://api.etherscan.io/v2/api",
        "params": {"chainid": "1", "module": "stats", "action": "ethprice"},
        "auth": {"in": "query", "name": "apikey"},
        "json_error": {"path": "result", "value": "Invalid API Key"},
    }
    with respx.mock() as mock:
        mock.get(url__startswith=raw["url"]).mock(
            side_effect=[
                httpx.Response(200, json={"status": "0", "result": "Invalid API Key"}),
                httpx.Response(200, json={"status": "1", "result": {"ethusd": "3000"}}),
                httpx.Response(200, content=b"no es json"),
            ]
        )
        assert await run(raw) == "rejected"
        assert await run(raw) == "valid"
        assert await run(raw) == "valid"


@pytest.mark.parametrize("bad", ["", "a\nb", "a\rb", "x" * 4097, "con espacio\t", "ñ" * 3])
async def test_clave_mal_formada_no_sale(bad: str) -> None:
    with respx.mock(assert_all_called=False) as mock:
        route = mock.get(VT["url"]).mock(return_value=httpx.Response(200))
        with pytest.raises(KeyCheckError):
            await run(VT, bad)
        assert not route.called


@pytest.mark.parametrize(
    "url", ["http://www.virustotal.com/x", "https://127.0.0.1/x", "https://localhost/x"]
)
def test_url_peligrosa_no_se_acepta(url: str) -> None:
    with pytest.raises(KeyCheckError):
        parse_key_check({**VT, "url": url})


async def test_ip_interna_resuelta_es_unreachable() -> None:
    """Sin respx: el nombre resuelve a una IP privada y el cliente anti-SSRF la bloquea."""
    from rastro_api.core.secrets import key_check

    async def resolver(host: str, port: int) -> list[str]:
        return ["10.0.0.5"]

    check = parse_key_check({**VT, "url": "https://keys.example.org/x"})
    assert await key_check.check_key(check, SECRET, resolver=resolver) == "unreachable"
