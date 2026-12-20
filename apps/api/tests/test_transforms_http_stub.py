"""`SafeClient` con fuentes simuladas (`RASTRO_SOURCE_STUB`, solo para el E2E): sin BD ni red."""

from collections.abc import AsyncIterator

import httpx
import pytest
import respx

from rastro_api.core.transforms.http import BlockedAddress, SafeClient

STUB = "http://sources-stub.test:8080"


@pytest.fixture(autouse=True)
async def clean() -> AsyncIterator[None]:
    """Anula la fixture `clean` de conftest: estas pruebas no usan Postgres ni Redis."""
    yield


async def test_stub_redirects_every_source_with_host_as_first_segment() -> None:
    with respx.mock(assert_all_called=True) as mock:
        route = mock.get(f"{STUB}/stat.ripe.net/data/network-info/data.json").mock(
            return_value=httpx.Response(200, json={"status": "ok"})
        )
        async with SafeClient(source_stub=STUB) as client:
            resp = await client.get(
                "https://stat.ripe.net/data/network-info/data.json", params={"resource": "1.2.3.4"}
            )
    assert resp.status_code == 200
    assert route.calls.last.request.url.params["resource"] == "1.2.3.4"


async def test_stub_keeps_the_port_of_the_original_url() -> None:
    with respx.mock(assert_all_called=True) as mock:
        mock.get(f"{STUB}/api.example.org:8443/x").mock(return_value=httpx.Response(204))
        async with SafeClient(source_stub=STUB) as client:
            assert (await client.get("https://api.example.org:8443/x")).status_code == 204


async def test_without_stub_the_url_is_untouched() -> None:
    with respx.mock(assert_all_called=True) as mock:
        mock.get("https://stat.ripe.net/x").mock(return_value=httpx.Response(200))
        async with SafeClient() as client:
            assert (await client.get("https://stat.ripe.net/x")).status_code == 200


async def test_stub_is_still_subject_to_ssrf_rules() -> None:
    async with SafeClient(source_stub="http://10.0.0.5:8080") as client:
        with pytest.raises(BlockedAddress):
            await client.get("https://stat.ripe.net/x")


@pytest.mark.parametrize("bad", ["file:///etc", "sources-stub:8080", "http://", "ftp://x"])
def test_bad_stub_url_is_rejected(bad: str) -> None:
    with pytest.raises(ValueError):
        SafeClient(source_stub=bad)
