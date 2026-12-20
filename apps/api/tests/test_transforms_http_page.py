"""`SafeClient` para páginas web (F6-07): redirecciones a mano y lectura recortada, sin red."""

from collections.abc import AsyncIterator

import httpx
import pytest
import respx

from rastro_api.core.transforms.http import SafeClient


@pytest.fixture(autouse=True)
async def clean() -> AsyncIterator[None]:
    """Anula la fixture `clean` de conftest: estas pruebas no usan Postgres ni Redis."""
    yield


async def test_sin_seguir_redirecciones_devuelve_la_3xx() -> None:
    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://a.example/").mock(
            return_value=httpx.Response(302, headers={"Location": "https://b.example/"})
        )
        final = mock.get("https://b.example/").mock(return_value=httpx.Response(200))
        async with SafeClient() as client:
            resp = await client.get("https://a.example/", follow_redirects=False)
    assert resp.status_code == 302 and not final.called


async def test_lee_como_mucho_lo_pedido_sin_error() -> None:
    body = b"x" * 100_000
    with respx.mock() as mock:
        mock.get("https://a.example/").mock(return_value=httpx.Response(200, content=body))
        async with SafeClient() as client:
            assert client.supports_read_cap
            resp = await client.get("https://a.example/", read_at_most=1000)
    assert 1000 < len(resp.content) < len(body)


async def test_el_tope_general_sigue_mandando_si_es_menor() -> None:
    with respx.mock() as mock:
        mock.get("https://a.example/").mock(return_value=httpx.Response(200, content=b"x" * 5000))
        async with SafeClient(max_bytes=100) as client:
            with pytest.raises(Exception, match="100"):
                await client.get("https://a.example/", read_at_most=10_000)
