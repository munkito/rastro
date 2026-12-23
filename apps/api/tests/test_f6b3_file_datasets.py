"""Conjuntos en modo `file` con la clave de su fuente (F6b-3 D3, ADR 0017): Basic con la clave de
la organización, `HEAD` antes de descargar, validación del MMDB, cambio de generación con borrado
del fichero anterior, lectura con `lookup` y borrado a los 30 días (EULA de GeoLite2)."""

import base64
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
import yaml
from mmdb_writer import MMDBWriter
from netaddr import IPSet
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.datasets import files
from rastro_api.core.datasets.file_expire import expire_files
from rastro_api.core.datasets.reader import DbDatasets
from rastro_api.core.datasets.refresh import refresh
from rastro_api.core.datasets.registry import DatasetRegistry, load_dataset_registry
from rastro_api.core.secrets import keys
from rastro_api.db.base import get_engine
from rastro_api.db.dataset_models import Dataset
from rastro_api.db.models import AuditEntry
from rastro_api.routers.common import master_key
from rastro_sdk.datasets import DatasetNotReady
from tests.dataset_fixtures import deps, wipe_datasets

URL = "https://mm.example/db/download?suffix=mmdb"
STORE = "https://store.example/presigned/db.mmdb"
SECRET = "123456:Lic3nseKeyDePrueba"
DS = "ftest.city"
EXTRACT = """
import shutil


def extract(files, settings, out):
    (src,) = files.values()
    shutil.copyfile(src, out)
"""


def _mmdb(path: Path, country: str = "ES") -> bytes:
    w = MMDBWriter(ip_version=6, database_type="GeoLite2-City", ipv4_compatible=True)
    w.insert_network(IPSet(["81.2.69.0/24"]), {"country": {"iso_code": country}})
    w.to_db_file(str(path))
    return path.read_bytes()


def _package(root: Path) -> DatasetRegistry:
    path = root / "ftest"
    for sub in ("datasets", "tests"):
        (path / sub).mkdir(parents=True)
    (path / "datasets" / "mm.py").write_text(EXTRACT)
    manifest: dict[str, Any] = {
        "id": "ftest", "version": "0.1.0", "contract": 1, "name": "Prueba", "author": "Rastro",
        "license": "MIT", "depends": [{"id": "core", "version": ">=1.0.0"}],
        "sources": [{"id": "mm", "auth": "api_key", "docs_url": "https://mm.example",
                     "license": "EULA", "test_call": "ftest.mm.ip"}],
        "datasets": [{"id": "city", "display_name": "Ciudad", "source": "mm", "mode": "file",
                      "format": "mmdb", "auth": "source_key", "urls": [URL],
                      "hosts": ["mm.example"], "refresh": "1d", "max_bytes": 1_048_576,
                      "max_records": 1, "parser": "datasets/mm.py:extract"}],
    }  # fmt: skip
    (path / "package.yaml").write_text(yaml.safe_dump(manifest, allow_unicode=True))
    return load_dataset_registry(root)


@pytest.fixture(autouse=True)
async def _wipe(clean: None) -> AsyncIterator[None]:
    await wipe_datasets()
    await _drop_key()
    yield
    await _drop_key()


@pytest.fixture
async def registry(tmp_path: Path) -> DatasetRegistry:
    reg = _package(tmp_path / "plugins")
    async with AsyncSession(get_engine()) as db:
        await reg.sync_rows(db)
        await db.commit()
    return reg


async def _drop_key() -> None:
    async with AsyncSession(get_engine()) as db:
        await db.execute(text("DELETE FROM api_keys WHERE source_id = 'mm'"))
        await db.commit()


async def _store_key(secret: str = SECRET) -> None:
    async with AsyncSession(get_engine()) as db:
        uid = (await db.execute(text("SELECT id FROM users WHERE username = 'root'"))).scalar_one()
        await keys.store_key(db, master_key(), source_id="mm", secret=secret, created_by=uid)
        await db.commit()


async def _row() -> Dataset:
    async with AsyncSession(get_engine()) as db:
        row = await db.get(Dataset, DS)
        assert row is not None
        return row


async def _set(**values: object) -> None:
    async with AsyncSession(get_engine()) as db:
        row = await db.get(Dataset, DS)
        assert row is not None
        for k, v in values.items():
            setattr(row, k, v)
        await db.commit()


def _deps(registry: DatasetRegistry, tmp: Path) -> Any:
    return deps(registry, tmp, master_key=master_key(), files_root=str(tmp / "files"))


def _basic() -> str:
    return "Basic " + base64.b64encode(SECRET.encode()).decode()


async def _audit_text() -> str:
    async with AsyncSession(get_engine()) as db:
        rows = (await db.scalars(select(AuditEntry).where(AuditEntry.target == DS))).all()
    return " ".join(f"{r.action} {r.details}" for r in rows)


async def _load(
    registry: DatasetRegistry, tmp: Path, body: bytes, lm: str = "Mon, 01 Dec 2026"
) -> str:
    with respx.mock() as mock:
        get = mock.get(URL).respond(200, content=body, headers={"Last-Modified": lm})
        out = await refresh(_deps(registry, tmp), DS, package_on=True)
    if out.status == "ok":
        assert get.calls.last.request.headers["Authorization"] == _basic()
    return out.status


async def test_without_key_fails_with_what_to_do(registry: DatasetRegistry, tmp_path: Path) -> None:
    with respx.mock(assert_all_called=False) as mock:
        route = mock.get(URL).respond(200, content=b"x")
        out = await refresh(_deps(registry, tmp_path), DS, package_on=True)
    assert out.status == "failed" and not route.called
    row = await _row()
    assert "falta la clave de mm" in str(row.last_error)


async def test_malformed_key_is_rejected_without_echo(
    registry: DatasetRegistry, tmp_path: Path
) -> None:
    await _store_key("sololaclavesinidcuenta")
    with respx.mock(assert_all_called=False) as mock:
        route = mock.get(URL).respond(200, content=b"x")
        out = await refresh(_deps(registry, tmp_path), DS, package_on=True)
    assert out.status == "failed" and not route.called
    row = await _row()
    assert "id_de_cuenta:clave" in str(row.last_error)
    assert "sololaclave" not in str(row.last_error) + await _audit_text()


async def test_download_installs_generation_and_lookup_reads_it(
    registry: DatasetRegistry, tmp_path: Path
) -> None:
    await _store_key()
    assert await _load(registry, tmp_path, _mmdb(tmp_path / "a.mmdb")) == "ok"
    row = await _row()
    assert row.generation == 1 and row.generation_at is not None and row.records > 0
    gen1 = files.gen_path(tmp_path / "files", DS, 1)
    assert gen1.is_file()
    reader = DbDatasets(get_engine(), registry, [DS], [DS], files_root=str(tmp_path / "files"))
    assert await reader.lookup(DS, "81.2.69.160") == {"country": {"iso_code": "ES"}}
    assert await reader.lookup(DS, "8.8.8.8") is None
    with pytest.raises(ValueError):
        await reader.lookup(DS, "81.2.69.1%eth0")
    assert SECRET not in await _audit_text()


async def test_unchanged_head_skips_the_download(registry: DatasetRegistry, tmp_path: Path) -> None:
    await _store_key()
    assert await _load(registry, tmp_path, _mmdb(tmp_path / "a.mmdb"), lm="L1") == "ok"
    with respx.mock(assert_all_called=False) as mock:
        head = mock.head(URL).respond(200, headers={"Last-Modified": "L1"})
        get = mock.get(URL).respond(200, content=b"no se pide")
        out = await refresh(_deps(registry, tmp_path), DS, package_on=True)
    assert out.status == "unchanged" and head.called and not get.called
    assert head.calls.last.request.headers["Authorization"] == _basic()


async def test_new_release_replaces_and_deletes_the_old_file(
    registry: DatasetRegistry, tmp_path: Path
) -> None:
    await _store_key()
    assert await _load(registry, tmp_path, _mmdb(tmp_path / "a.mmdb"), lm="L1") == "ok"
    body = _mmdb(tmp_path / "b.mmdb", country="PT")
    with respx.mock() as mock:
        mock.head(URL).respond(200, headers={"Last-Modified": "L2"})
        mock.get(URL).respond(200, content=body, headers={"Last-Modified": "L2"})
        out = await refresh(_deps(registry, tmp_path), DS, package_on=True)
    assert out.status == "ok" and out.generation == 2
    root = tmp_path / "files"
    assert files.gen_path(root, DS, 2).is_file() and not files.gen_path(root, DS, 1).exists()
    reader = DbDatasets(get_engine(), registry, [DS], [DS], files_root=str(root))
    assert await reader.lookup(DS, "81.2.69.1") == {"country": {"iso_code": "PT"}}


async def test_redirect_to_other_host_drops_the_key(
    registry: DatasetRegistry, tmp_path: Path
) -> None:
    await _store_key()
    body = _mmdb(tmp_path / "a.mmdb")
    with respx.mock() as mock:
        mock.get(URL).respond(302, headers={"Location": STORE})
        store = mock.get(STORE).respond(200, content=body)
        out = await refresh(_deps(registry, tmp_path), DS, package_on=True)
    assert out.status == "ok"
    assert "Authorization" not in store.calls.last.request.headers


async def test_not_an_mmdb_keeps_the_previous_generation(
    registry: DatasetRegistry, tmp_path: Path
) -> None:
    await _store_key()
    assert await _load(registry, tmp_path, _mmdb(tmp_path / "a.mmdb"), lm="L1") == "ok"
    with respx.mock() as mock:
        mock.head(URL).respond(200, headers={"Last-Modified": "L2"})
        mock.get(URL).respond(200, content=b"<html>no es una base</html>")
        out = await refresh(_deps(registry, tmp_path), DS, package_on=True)
    assert out.status == "failed"
    row = await _row()
    assert row.generation == 1 and "MMDB" in str(row.last_error)
    folder = files.dataset_dir(tmp_path / "files", DS)
    assert sorted(f.name for f in folder.iterdir()) == ["gen-1.mmdb"]


@pytest.mark.parametrize("status", [401, 403])
async def test_rejected_key_is_explained(
    registry: DatasetRegistry, tmp_path: Path, status: int
) -> None:
    await _store_key()
    with respx.mock() as mock:
        mock.get(URL).respond(status, content=b"Invalid license key " + SECRET.encode())
        out = await refresh(_deps(registry, tmp_path), DS, package_on=True)
    assert out.status == "failed"
    row = await _row()
    assert "rechazó la clave" in str(row.last_error)
    assert SECRET not in str(row.last_error) + await _audit_text()


async def test_missing_file_marks_the_dataset_for_download(
    registry: DatasetRegistry, tmp_path: Path
) -> None:
    await _store_key()
    assert await _load(registry, tmp_path, _mmdb(tmp_path / "a.mmdb")) == "ok"
    root = tmp_path / "files"
    files.remove_except(root, DS, None)  # el volumen se recreó
    reader = DbDatasets(get_engine(), registry, [DS], [DS], files_root=str(root))
    with pytest.raises(DatasetNotReady):
        await reader.lookup(DS, "81.2.69.1")
    row = await _row()
    assert row.generation_at is None and row.next_refresh_at is None and row.last_modified is None
    # la siguiente actualización descarga de nuevo, sin HEAD
    assert await _load(registry, tmp_path, _mmdb(tmp_path / "c.mmdb")) == "ok"


async def test_files_expire_after_thirty_days(registry: DatasetRegistry, tmp_path: Path) -> None:
    await _store_key()
    assert await _load(registry, tmp_path, _mmdb(tmp_path / "a.mmdb")) == "ok"
    root = tmp_path / "files"
    now = datetime.now(UTC)
    await _set(last_success_at=now - timedelta(days=29))
    assert await expire_files(get_engine(), registry, root, now) == []
    assert files.gen_path(root, DS, 1).is_file()
    await _set(last_success_at=now - timedelta(days=31))
    assert await expire_files(get_engine(), registry, root, now) == [DS]
    assert not files.gen_path(root, DS, 1).exists()
    row = await _row()
    assert row.generation_at is None and "30 días" in str(row.last_error)
    assert "dataset.expired" in await _audit_text()
    reader = DbDatasets(get_engine(), registry, [DS], [DS], files_root=str(root))
    with pytest.raises(DatasetNotReady):
        await reader.lookup(DS, "81.2.69.1")


async def test_head_error_keeps_data_and_counts_towards_expiry(
    registry: DatasetRegistry, tmp_path: Path
) -> None:
    await _store_key()
    assert await _load(registry, tmp_path, _mmdb(tmp_path / "a.mmdb"), lm="L1") == "ok"
    before = (await _row()).last_success_at
    with respx.mock() as mock:
        mock.head(URL).mock(side_effect=httpx.ConnectError("caído"))
        out = await refresh(_deps(registry, tmp_path), DS, package_on=True)
    assert out.status == "failed"
    row = await _row()
    assert row.generation == 1 and row.last_success_at == before  # el plazo de 30 días sigue
    assert files.gen_path(tmp_path / "files", DS, 1).is_file()
