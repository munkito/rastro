"""Conjuntos de datos en fichero y con clave (F6b-3 D3, ADR 0017): `mode: file`, `format: mmdb`,
`auth: source_key`, el extractor del paquete y `lookup` del lector en memoria."""

from pathlib import Path
from typing import Any

import pytest
import yaml

from rastro_sdk.datasets import DatasetAccessError, DatasetNotReady, NoDatasets
from rastro_sdk.datasets_spec import FILE_MAX_BYTES_CEILING, dataset_specs, function_problem
from rastro_sdk.errors import CatalogError
from rastro_sdk.loader import load_manifest
from rastro_sdk.testing import FakeDatasets
from rastro_sdk.verify import verify_package

CORE = Path(__file__).resolve().parents[3] / "plugins" / "core"
EXTRACT = """
def extract(files, settings, out):
    out.write_bytes(b"")
"""
SOURCE = {
    "id": "maxmind",
    "auth": "api_key",
    "docs_url": "https://dev.maxmind.com/",
    "license": "EULA de GeoLite2",
    "attribution": "GeoLite Data de MaxMind",
    "attribution_required": True,
    "test_call": "demo.maxmind.ip",
}


def _dataset(**over: Any) -> dict[str, Any]:
    base = {
        "id": "city",
        "display_name": "GeoLite2 City",
        "source": "maxmind",
        "mode": "file",
        "format": "mmdb",
        "auth": "source_key",
        "urls": [
            "https://download.maxmind.com/geoip/databases/GeoLite2-City/download?suffix=tar.gz"
        ],
        "hosts": ["download.maxmind.com"],
        "refresh": "1d",
        "max_bytes": 100 * 1024 * 1024,
        "max_records": 1,
        "parser": "datasets/mm.py:extract",
        "enabled_by_default": False,
    }
    base.update(over)
    return {k: v for k, v in base.items() if v is not None}


def _package(root: Path, ds: dict[str, Any], source: dict[str, Any] | None = None) -> Path:
    path = root / "demo"
    (path / "tests").mkdir(parents=True)
    (path / "datasets").mkdir()
    (path / "datasets" / "mm.py").write_text(EXTRACT)
    manifest = {
        "id": "demo",
        "version": "0.1.0",
        "contract": 1,
        "name": "Demo",
        "author": "Rastro",
        "license": "MIT",
        "depends": [{"id": "core", "version": ">=1.0.0"}],
        "sources": [source or SOURCE],
        "datasets": [ds],
    }
    (path / "package.yaml").write_text(yaml.safe_dump(manifest, allow_unicode=True))
    return path


def _specs(tmp_path: Path, ds: dict[str, Any], source: dict[str, Any] | None = None) -> Any:
    return dataset_specs(load_manifest(_package(tmp_path, ds, source)))


def _problems(tmp_path: Path, ds: dict[str, Any], source: dict[str, Any] | None = None) -> str:
    with pytest.raises(CatalogError) as exc:
        _specs(tmp_path, ds, source)
    return " ".join(exc.value.problems)


def test_file_dataset_with_source_key(tmp_path: Path) -> None:
    spec = _specs(tmp_path, _dataset())[0]
    assert (spec.mode, spec.format, spec.auth) == ("file", "mmdb", "source_key")
    assert spec.id == "demo.city" and spec.enabled_by_default is False


def test_verifier_accepts_file_dataset(tmp_path: Path) -> None:
    report = verify_package(_package(tmp_path, _dataset()), [CORE])
    assert report.ok, report.problems


def test_defaults_are_no_auth_and_no_format(tmp_path: Path) -> None:
    ds = _dataset(mode="snapshot", format=None, auth=None, max_bytes=1_048_576)
    spec = _specs(tmp_path, ds)[0]
    assert spec.auth == "none" and spec.format is None


def test_file_mode_has_its_own_ceiling(tmp_path: Path) -> None:
    assert _specs(tmp_path, _dataset(max_bytes=FILE_MAX_BYTES_CEILING))  # pasa de 64 MiB
    (tmp_path / "demo").rename(tmp_path / "old")
    assert "max_bytes" in _problems(tmp_path, _dataset(max_bytes=FILE_MAX_BYTES_CEILING + 1))


@pytest.mark.parametrize(
    ("over", "needle"),
    [
        ({"format": None}, "format"),
        ({"urls": []}, "urls"),
        (
            {
                "urls": [
                    "https://download.maxmind.com/a",
                    "https://download.maxmind.com/b",
                ]
            },
            "urls",
        ),
        ({"day_urls": "datasets/mm.py:extract"}, "day_urls"),
        ({"mode": "snapshot"}, "format"),
    ],
)
def test_file_mode_rules(tmp_path: Path, over: dict[str, Any], needle: str) -> None:
    assert needle in _problems(tmp_path, _dataset(**over))


def test_source_key_needs_an_api_key_source(tmp_path: Path) -> None:
    problems = _problems(tmp_path, _dataset(), {**SOURCE, "auth": "none"})
    assert "auth" in problems and "api_key" in problems


def test_schema_rejects_unknown_auth_and_format(tmp_path: Path) -> None:
    report = verify_package(_package(tmp_path, _dataset(auth="basic", format="csv")), [CORE])
    assert not report.ok
    joined = " ".join(report.problems)
    assert "auth" in joined and "format" in joined


def test_extractor_shape() -> None:
    def extract(files: Any, settings: Any, out: Any) -> None: ...

    async def bad(files: Any, settings: Any, out: Any) -> None: ...

    def two(files: Any, settings: Any) -> None: ...

    assert function_problem(extract, "datasets/mm.py:extract", kind="extractor") is None
    assert "async" in str(function_problem(bad, "x", kind="extractor"))
    assert "out" in str(function_problem(two, "x", kind="extractor"))


async def test_fake_lookup_by_network() -> None:
    ds = FakeDatasets()
    ds.load_networks("geo.city", {"81.2.69.0/24": {"country": "ES"}, "2a02::/16": {"c": "X"}})
    assert await ds.lookup("geo.city", "81.2.69.160") == {"country": "ES"}
    assert await ds.lookup("geo.city", "2a02:1::1") == {"c": "X"}
    assert await ds.lookup("geo.city", "8.8.8.8") is None
    with pytest.raises(ValueError):
        await ds.lookup("geo.city", "no es una ip")
    with pytest.raises(DatasetNotReady):
        await ds.lookup("geo.otro", "8.8.8.8")


async def test_fake_lookup_respects_allowed() -> None:
    ds = FakeDatasets(allowed={"geo.city"})
    ds.load_networks("geo.asn", {"8.8.8.0/24": {"asn": 15169}})
    with pytest.raises(DatasetAccessError):
        await ds.lookup("geo.asn", "8.8.8.8")


async def test_no_datasets_lookup() -> None:
    with pytest.raises(DatasetAccessError):
        await NoDatasets().lookup("geo.city", "8.8.8.8")
