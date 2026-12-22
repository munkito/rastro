"""Analizador del catálogo KEV y transform `vulns.kev.cve` (conjunto simulado en memoria)."""

import importlib.util
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from vulns_tests_helpers import PKG, execute, expect_source_error, spec, stub

from rastro_sdk.datasets import DatasetRecordIn
from rastro_sdk.testing import FakeContext

_s = importlib.util.spec_from_file_location("kev_parser", PKG / "datasets" / "kev.py")
assert _s is not None and _s.loader is not None
kev = importlib.util.module_from_spec(_s)
_s.loader.exec_module(kev)

AT = datetime(2099, 1, 2, tzinfo=UTC)


def _file(tmp_path: Path, body: object) -> Path:
    p = tmp_path / "kev.json"
    p.write_bytes(body if isinstance(body, bytes) else json.dumps(body).encode())
    return p


def _parse(tmp_path: Path, body: object) -> list[DatasetRecordIn]:
    return list(kev.parse({"u": _file(tmp_path, body)}, {}, None))


def test_parse_normalizes_and_skips_without_id(tmp_path: Path) -> None:
    recs = _parse(tmp_path, stub("kev"))
    assert [r.key for r in recs] == ["CVE-2099-0001", "CVE-2099-0002"]
    assert recs[0].data["ransomware"] is True and recs[1].data["ransomware"] is False
    assert recs[1].data["added"] == "2099-01-02" and "due" not in recs[1].data


def test_parse_missing_fields_and_duplicates(tmp_path: Path) -> None:
    body = {"vulnerabilities": [{"cveID": "CVE-2099-0009"}, {"cveID": "CVE-2099-0009"}, 5, None]}
    (rec,) = _parse(tmp_path, body)
    assert rec.data == {"ransomware": False}


@pytest.mark.parametrize("body", [b"no json", b"[]", b'{"vulnerabilities": 3}', b"{}"])
def test_parse_other_structure_is_error(tmp_path: Path, body: bytes) -> None:
    with pytest.raises(ValueError):
        _parse(tmp_path, body)


def _loaded() -> FakeContext:
    ctx = FakeContext()
    ctx.datasets.allowed = {"vulns.kev"}
    ctx.datasets.load(
        "vulns.kev",
        [
            DatasetRecordIn(
                key="CVE-2099-0001",
                name="CVE-2099-0001",
                data={"added": "2099-01-01", "due": "2099-01-22", "ransomware": True},
            )
        ],
        generation_at=AT,
    )
    return ctx


async def test_kev_hit_with_normalized_id() -> None:
    out, _ = await execute("vulns.kev.cve", "rastro.CVE", " cve-2099-0001 ", ctx=_loaded())
    (e,) = out
    assert e.value == "CVE-2099-0001"
    assert e.properties["kev"] is True and e.properties["kev_ransomware"] is True
    assert e.properties["kev_added"] == "2099-01-01" and e.properties["kev_due"] == "2099-01-22"


async def test_kev_miss_is_false_with_list_date() -> None:
    out, _ = await execute("vulns.kev.cve", "rastro.CVE", "CVE-2099-0100", ctx=_loaded())
    assert out[0].properties["kev"] is False and out[0].properties["kev_list_at"].startswith("2099")


async def test_kev_not_cve_no_request() -> None:
    await expect_source_error(
        "vulns.kev.cve", "rastro.CVE", "not-a-cve", "no es un identificador CVE", ctx=_loaded()
    )


async def test_kev_dataset_not_downloaded_is_clear_error() -> None:
    ctx = FakeContext()
    ctx.datasets.allowed = {"vulns.kev"}
    await expect_source_error(
        "vulns.kev.cve", "rastro.CVE", "CVE-2099-0001", "aún no se ha descargado", ctx=ctx
    )


def test_spec_declares_dataset_and_source() -> None:
    s = spec("vulns.kev.cve")
    assert s.datasets == ("vulns.kev",) and s.source_id == "kev" and s.cache_ttl == 0
