"""Descarga de conjuntos de datos (F6b-1 D2; ADR 0015 punto 4): solo https, hosts declarados,
redirecciones solo a https y públicas, tope contado al leer (también comprimido) y User-Agent con
contacto (D4). Con respx, sin red ni BD."""

import gzip
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import respx

from rastro_api.core.datasets.fetch import FetchError, download, make_client
from rastro_api.core.datasets.registry import DatasetRegistry
from rastro_api.core.transforms.source_limits import ContactEmailMissing
from tests.dataset_fixtures import CONTACT_URL, URL, registry_in


@pytest.fixture(autouse=True)
async def clean() -> AsyncIterator[None]:
    """Sin Postgres ni Redis."""
    yield


@pytest.fixture
def registry(tmp_path: Path) -> DatasetRegistry:
    return registry_in(tmp_path / "plugins")


HOSTS = ("lista.example",)


async def _get(registry: DatasetRegistry, tmp: Path, **kw: object) -> tuple[Path, object]:
    entry = registry.get("dtest.lista")
    assert entry is not None
    dest = tmp / "f"
    async with make_client(entry, contact_email=None) as client:
        res = await download(client, URL, HOSTS, dest, **kw)  # type: ignore[arg-type]
    return dest, res


async def test_download_streams_to_file(registry: DatasetRegistry, tmp_path: Path) -> None:
    with respx.mock() as mock:
        mock.get(URL).respond(200, content=b"a;b\n", headers={"ETag": '"v1"'})
        dest, res = await _get(registry, tmp_path)
    assert dest.read_bytes() == b"a;b\n"
    assert res.unchanged is False and res.etag == '"v1"'  # type: ignore[attr-defined]


async def test_body_over_cap_counted_while_reading(
    registry: DatasetRegistry, tmp_path: Path
) -> None:
    def chunks():  # sin Content-Length
        for _ in range(10):
            yield b"x" * 1000

    with respx.mock() as mock:
        mock.get(URL).respond(200, stream=httpx.ByteStream(b"".join(chunks())))
        with pytest.raises(FetchError, match="tope de 4096"):
            await _get(registry, tmp_path)


async def test_gzip_bomb_counted_decompressed(registry: DatasetRegistry, tmp_path: Path) -> None:
    body = gzip.compress(b"0" * 200_000)
    assert len(body) < 4096
    with respx.mock() as mock:
        mock.get(URL).respond(200, content=body, headers={"Content-Encoding": "gzip"})
        with pytest.raises(FetchError, match="tope"):
            await _get(registry, tmp_path)


async def test_declared_length_over_cap(registry: DatasetRegistry, tmp_path: Path) -> None:
    with respx.mock() as mock:
        mock.get(URL).respond(200, content=b"x", headers={"Content-Length": "999999"})
        with pytest.raises(FetchError):
            await _get(registry, tmp_path)


async def test_host_not_declared_makes_no_request(
    registry: DatasetRegistry, tmp_path: Path
) -> None:
    entry = registry.get("dtest.lista")
    assert entry is not None
    with respx.mock(assert_all_called=False) as mock:
        route = mock.get("https://otro.example/x").respond(200)
        async with make_client(entry, contact_email=None) as client:
            with pytest.raises(FetchError, match="no está en los hosts"):
                await download(client, "https://otro.example/x", HOSTS, tmp_path / "f")
            with pytest.raises(FetchError, match="solo https"):
                await download(client, "http://lista.example/l.csv", HOSTS, tmp_path / "f")
    assert route.call_count == 0


@pytest.mark.parametrize(
    "target", ["http://lista.example/l.csv", "https://10.0.0.1/l.csv", "https://[::1]/l.csv"]
)
async def test_redirect_to_http_or_private_is_blocked(
    registry: DatasetRegistry, tmp_path: Path, target: str
) -> None:
    with respx.mock() as mock:
        mock.get(URL).respond(302, headers={"Location": target})
        with pytest.raises(FetchError, match="bloqueado"):
            await _get(registry, tmp_path)


async def test_redirect_to_other_public_https_host_is_followed(
    registry: DatasetRegistry, tmp_path: Path
) -> None:
    with respx.mock() as mock:
        mock.get(URL).respond(302, headers={"Location": "https://firmada.example/x?sig=1"})
        mock.get("https://firmada.example/x?sig=1").respond(200, content=b"ok")
        dest, _ = await _get(registry, tmp_path)
    assert dest.read_bytes() == b"ok"


async def test_too_many_redirects(registry: DatasetRegistry, tmp_path: Path) -> None:
    with respx.mock() as mock:
        mock.get(URL).respond(302, headers={"Location": URL})
        with pytest.raises(FetchError, match="redirecciones"):
            await _get(registry, tmp_path)


async def test_not_modified_is_unchanged(registry: DatasetRegistry, tmp_path: Path) -> None:
    with respx.mock() as mock:
        route = mock.get(URL).respond(304)
        _, res = await _get(registry, tmp_path, etag='"v1"')
    assert res.unchanged is True  # type: ignore[attr-defined]
    assert route.calls[0].request.headers["If-None-Match"] == '"v1"'


async def test_same_etag_is_unchanged(registry: DatasetRegistry, tmp_path: Path) -> None:
    with respx.mock() as mock:
        mock.get(URL).respond(200, content=b"a", headers={"ETag": '"v1"'})
        _, res = await _get(registry, tmp_path, etag='"v1"')
    assert res.unchanged is True  # type: ignore[attr-defined]


async def test_http_error_status(registry: DatasetRegistry, tmp_path: Path) -> None:
    with respx.mock() as mock:
        mock.get(URL).respond(403)
        with pytest.raises(FetchError, match="HTTP 403"):
            await _get(registry, tmp_path)


async def test_contact_user_agent(registry: DatasetRegistry, tmp_path: Path) -> None:
    entry = registry.get("dtest.contacto")
    assert entry is not None
    with respx.mock() as mock:
        route = mock.get(CONTACT_URL).respond(200, content=b"x")
        async with make_client(entry, contact_email="osint@ejemplo.es") as client:
            await download(client, CONTACT_URL, ("sec.example",), tmp_path / "f")
    ua = route.calls[0].request.headers["User-Agent"]
    assert ua.startswith("Rastro/") and "osint@ejemplo.es" in ua


async def test_contact_missing_fails_before_request(registry: DatasetRegistry) -> None:
    entry = registry.get("dtest.contacto")
    assert entry is not None
    with respx.mock(assert_all_called=False) as mock:
        route = mock.get(CONTACT_URL).respond(200)
        with pytest.raises(ContactEmailMissing, match="RASTRO_CONTACT_EMAIL"):
            make_client(entry, contact_email=None)
    assert route.call_count == 0


async def test_generic_user_agent_has_no_email(registry: DatasetRegistry, tmp_path: Path) -> None:
    with respx.mock() as mock:
        route = mock.get(URL).respond(200, content=b"x")
        entry = registry.get("dtest.lista")
        assert entry is not None
        async with make_client(entry, contact_email="osint@ejemplo.es") as client:
            await download(client, URL, HOSTS, tmp_path / "f")
    assert "@" not in route.calls[0].request.headers["User-Agent"]


async def test_daily_fetch_sends_accept_and_returns_404_body(registry: DatasetRegistry) -> None:
    from rastro_api.core.datasets.fetch import DAILY_ACCEPT, fetch_bytes

    entry = registry.get("dtest.dias")
    assert entry is not None
    with respx.mock() as mock:
        ok = mock.get("https://dias.example/a").respond(200, content=b"<x/>")
        mock.get("https://dias.example/b").respond(404, content=b"<error/>")
        mock.get("https://dias.example/c").respond(500)
        async with make_client(entry, contact_email=None) as client:
            assert await fetch_bytes(client, "https://dias.example/a", ("dias.example",)) == b"<x/>"
            assert (
                await fetch_bytes(client, "https://dias.example/b", ("dias.example",))
                == b"<error/>"
            )
            with pytest.raises(FetchError, match="HTTP 500"):
                await fetch_bytes(client, "https://dias.example/c", ("dias.example",))
    assert ok.calls[0].request.headers["Accept"] == DAILY_ACCEPT
