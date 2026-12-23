"""GeoLite2 de punta a punta (F6b-3 D3): el paquete `geo` real descarga el `tar.gz` con la clave
de maxmind (respx), el extractor saca el MMDB en el proceso hijo y `geo.geolite2.ip` lo lee con
el lector del worker."""

import io
import tarfile
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import respx
from mmdb_writer import MMDBWriter
from netaddr import IPSet
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.catalog.service import default_plugins_dir
from rastro_api.core.datasets.refresh import refresh
from rastro_api.core.datasets.registry import DatasetRegistry, load_dataset_registry
from rastro_api.core.secrets import keys
from rastro_api.db.base import get_engine
from rastro_api.routers.common import master_key
from rastro_sdk import InEntity
from tests.dataset_fixtures import deps, wipe_datasets
from tests.dataset_plugins import enable, run_transform

CITY = "geo.geolite2_city"
URL = "https://download.maxmind.com/geoip/databases/GeoLite2-City/download?suffix=tar.gz"


@pytest.fixture(autouse=True)
async def _wipe(clean: None) -> AsyncIterator[None]:
    await wipe_datasets()
    yield
    async with AsyncSession(get_engine()) as db:
        await db.execute(text("DELETE FROM api_keys WHERE source_id = 'maxmind'"))
        await db.commit()


def _targz(tmp: Path) -> bytes:
    w = MMDBWriter(ip_version=6, database_type="GeoLite2-City", ipv4_compatible=True)
    w.insert_network(
        IPSet(["81.2.69.0/24"]),
        {"country": {"iso_code": "GB", "names": {"en": "United Kingdom"}},
         "location": {"latitude": 51.5142, "longitude": -0.0931, "accuracy_radius": 10}},
    )  # fmt: skip
    w.to_db_file(str(tmp / "c.mmdb"))
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        tar.add(tmp / "c.mmdb", arcname="GeoLite2-City_20261222/GeoLite2-City.mmdb")
    return buf.getvalue()


async def test_download_extract_and_lookup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    registry: DatasetRegistry = load_dataset_registry(default_plugins_dir())
    async with AsyncSession(get_engine()) as db:
        await registry.sync_rows(db)
        uid = (await db.execute(text("SELECT id FROM users WHERE username = 'root'"))).scalar_one()
        await keys.store_key(
            db, master_key(), source_id="maxmind", secret="42:clave", created_by=uid
        )
        await db.commit()
    await enable(CITY)
    files_root = tmp_path / "files"
    with respx.mock() as mock:
        mock.get(URL).respond(200, content=_targz(tmp_path))
        out = await refresh(
            deps(registry, tmp_path, master_key=master_key(), files_root=str(files_root)),
            CITY,
            package_on=True,
        )
    assert out.status == "ok", out
    monkeypatch.setenv("RASTRO_DATASET_FILES_DIR", str(files_root))
    from rastro_api.settings import get_settings

    get_settings.cache_clear()
    try:
        found, _ = await run_transform(
            registry, "geo", "geo.geolite2.ip", InEntity("rastro.IPv4Address", "81.2.69.160", {})
        )
    finally:
        get_settings.cache_clear()
    by = {e.type_id: e for e in found}
    assert by["rastro.Country"].value == "United Kingdom"
    assert by["rastro.Location"].properties["latitude"] == 51.51
