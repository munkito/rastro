"""F6b-3: comprobar la clave de MaxMind (`id_de_cuenta:clave`) con un `HEAD` sin seguir la
redirección (`basic_pair`, 302 = válida) y el `key_check` real del paquete `geo`."""

import base64

import httpx
import pytest
import respx

from rastro_api.core.catalog.service import default_plugins_dir
from rastro_api.core.secrets.key_check import KeyCheckError, check_key, parse_key_check
from rastro_sdk.loader import load_manifest

PAIR = "123456:Lic3nse_Key"


async def _public(host: str, port: int) -> list[str]:
    return ["93.184.216.34"]  # sin DNS real en las pruebas


def _maxmind() -> dict:
    pkg = load_manifest(default_plugins_dir() / "geo")
    return next(s for s in pkg.manifest["sources"] if s["id"] == "maxmind")["key_check"]


@pytest.mark.parametrize(
    ("status", "expected"), [(302, "valid"), (200, "valid"), (401, "rejected"), (429, "quota")]
)
async def test_head_with_basic_pair(status: int, expected: str) -> None:
    raw = _maxmind()
    with respx.mock() as mock:
        head = mock.head(raw["url"]).mock(
            return_value=httpx.Response(status, headers={"Location": "https://store.example/x"})
        )
        assert await check_key(parse_key_check(raw), PAIR, resolver=_public) == expected
    sent = head.calls.last.request
    assert sent.method == "HEAD"
    assert sent.headers["Authorization"] == "Basic " + base64.b64encode(PAIR.encode()).decode()
    assert head.call_count == 1  # la 302 no se sigue


@pytest.mark.parametrize("bad", ["sincuenta", ":solo", "solo:", "a b:c"])
async def test_basic_pair_needs_the_pair(bad: str) -> None:
    with respx.mock(assert_all_called=False) as mock:
        route = mock.head(_maxmind()["url"]).respond(302)
        with pytest.raises(KeyCheckError):
            await check_key(parse_key_check(_maxmind()), bad, resolver=_public)
    assert not route.called


async def test_query_of_the_check_url_is_kept() -> None:
    """Regresión: `httpx.URL(url, params=None)` tiraba la query de la URL del manifiesto."""
    raw = _maxmind()
    with respx.mock() as mock:
        route = mock.head(raw["url"]).respond(302)
        await check_key(parse_key_check(raw), PAIR, resolver=_public)
    assert route.calls.last.request.url.params["suffix"] == "tar.gz"
