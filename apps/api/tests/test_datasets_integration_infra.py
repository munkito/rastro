"""Integración de `infra.tor_exits` con el núcleo real (F6b-1 · fase 3): descarga con respx,
PostgreSQL, y el transform `infra.tor.ip_exit` leyendo con `DbDatasets`."""

# ruff: noqa: F811, F401 - las fixtures vienen de `dataset_plugins` y se piden por nombre

from pathlib import Path

import pytest
import respx

from rastro_api.core.datasets.reader import DbDatasets
from rastro_api.core.datasets.registry import DatasetRegistry
from rastro_api.db.base import get_engine
from rastro_sdk import InEntity
from tests.dataset_plugins import load, registry, row, run_transform, wiped

pytestmark = pytest.mark.usefixtures("wiped")
ID = "infra.tor_exits"
URL = "https://check.torproject.org/torbulkexitlist"
LIST = b"# comentario\n185.220.101.1\n185.220.101.1\n2001:db8::1\nno-es-ip\n\n10.0.0.9\n"


def ip(value: str) -> InEntity:
    return InEntity("rastro.IPv4Address", value, {}, "e1")


async def test_refresh_and_transform_flags_exit(registry: DatasetRegistry, tmp_path: Path) -> None:
    with respx.mock() as mock:
        mock.get(URL).respond(200, content=LIST, headers={"ETag": '"v1"'})
        out = await load(registry, tmp_path, ID)
    assert (out.status, out.records, out.generation) == ("ok", 2, 1)  # IPv6 y basura fuera
    yes, _ = await run_transform(registry, "infra", "infra.tor.ip_exit", ip("185.220.101.1"))
    assert yes[0].properties["tor_exit"] is True and yes[0].properties["tor_list_at"]
    no, _ = await run_transform(registry, "infra", "infra.tor.ip_exit", ip("8.8.8.8"))
    assert no[0].properties["tor_exit"] is False  # «no es salida» queda registrado con fecha


async def test_ipv6_has_no_data_with_warning(registry: DatasetRegistry, tmp_path: Path) -> None:
    with respx.mock() as mock:
        mock.get(URL).respond(200, content=LIST)
        await load(registry, tmp_path, ID)
    out, logs = await run_transform(
        registry, "infra", "infra.tor.ip_exit",
        InEntity("rastro.IPv6Address", "2001:db8::1", {}, "e2"),
    )  # fmt: skip
    assert out == [] and logs[0][0] == "warning"


async def test_same_etag_is_unchanged(registry: DatasetRegistry, tmp_path: Path) -> None:
    with respx.mock() as mock:
        route = mock.get(URL)
        route.respond(200, content=LIST, headers={"ETag": '"v1"'})
        first = await load(registry, tmp_path, ID)
        route.respond(304, headers={"ETag": '"v1"'})
        second = await load(registry, tmp_path, ID)
        assert route.calls.last.request.headers["If-None-Match"] == '"v1"'
    assert first.status == "ok" and second.status == "unchanged"
    assert (await row(ID)).generation == 1


async def test_same_etag_with_body_is_unchanged(registry: DatasetRegistry, tmp_path: Path) -> None:
    with respx.mock() as mock:
        mock.get(URL).respond(200, content=LIST, headers={"ETag": '"v1"'})
        await load(registry, tmp_path, ID)
        second = await load(registry, tmp_path, ID)  # el servidor ignora If-None-Match
    assert second.status == "unchanged" and (await row(ID)).generation == 1


async def test_malformed_upstream_keeps_current_generation(
    registry: DatasetRegistry, tmp_path: Path
) -> None:
    with respx.mock() as mock:
        mock.get(URL).respond(200, content=LIST, headers={"ETag": '"v1"'})
        await load(registry, tmp_path, ID)
        # lista nueva sin ninguna IPv4 válida (un HTML de error): no hay registros que cargar
        mock.get(URL).respond(
            200, content=b"<html>Service unavailable</html>", headers={"ETag": '"v2"'}
        )
        bad = await load(registry, tmp_path, ID)
    current = await row(ID)
    assert bad.status == "failed" and current.status == "failed" and current.last_error
    assert current.generation == 1 and current.etag == '"v1"' and current.records == 2
    reader = DbDatasets(get_engine(), registry, [ID], [ID])
    assert (await reader.get(ID, "185.220.101.1")) is not None
    assert (await reader.status(ID)).ready
