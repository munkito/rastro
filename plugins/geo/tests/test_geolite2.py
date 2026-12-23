"""GeoLite2 (F6b-3 D2 y D3): el extractor del `tar.gz` de MaxMind y el transform `geo.geolite2.ip`
con el lector en memoria (`load_networks`), sin red."""

import io
import tarfile
from pathlib import Path
from typing import Any

import pytest
from geo_tests_helpers import PKG, spec

from rastro_sdk import InEntity
from rastro_sdk.datasets_spec import dataset_specs
from rastro_sdk.loader import load_manifest
from rastro_sdk.testing import FakeContext, FakeDatasets

TID = "geo.geolite2.ip"
CITY, ASN = "geo.geolite2_city", "geo.geolite2_asn"
MADRID = {
    "country": {"iso_code": "ES", "names": {"en": "Spain", "es": "España"}},
    "city": {"names": {"en": "Madrid"}},
    "location": {"latitude": 40.416512, "longitude": -3.702561, "accuracy_radius": 20},
}
GOOGLE = {"autonomous_system_number": 15169, "autonomous_system_organization": "GOOGLE"}


def _extract() -> Any:
    import importlib.util

    loc = importlib.util.spec_from_file_location("geolite2_ds", PKG / "datasets" / "geolite2.py")
    assert loc and loc.loader
    mod = importlib.util.module_from_spec(loc)
    loc.loader.exec_module(mod)
    return mod


def _tar(path: Path, members: list[tuple[str, bytes | None, bytes]]) -> Path:
    """members: (nombre, contenido o None para enlace, tipo de tarfile)."""
    with tarfile.open(path, "w:gz") as tar:
        for name, data, kind in members:
            info = tarfile.TarInfo(name)
            info.type = kind
            if kind == tarfile.SYMTYPE:
                info.linkname = "/etc/passwd"
                tar.addfile(info)
            else:
                assert data is not None
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
    return path


def _run_extract(tmp_path: Path, members: list[tuple[str, bytes | None, bytes]]) -> Path:
    src = _tar(tmp_path / "db.tar.gz", members)
    out = tmp_path / "out.mmdb"
    _extract().extract({"https://x": src}, {}, out)
    return out


def test_extracts_the_single_mmdb(tmp_path: Path) -> None:
    out = _run_extract(
        tmp_path,
        [
            ("GeoLite2-City_20261222/", b"", tarfile.DIRTYPE),
            ("GeoLite2-City_20261222/COPYRIGHT.txt", b"MaxMind", tarfile.REGTYPE),
            ("GeoLite2-City_20261222/GeoLite2-City.mmdb", b"MMDB-BYTES", tarfile.REGTYPE),
        ],
    )
    assert out.read_bytes() == b"MMDB-BYTES"


@pytest.mark.parametrize(
    "members",
    [
        [("a/LICENSE.txt", b"x", tarfile.REGTYPE)],
        [("a/a.mmdb", b"1", tarfile.REGTYPE), ("b/b.mmdb", b"2", tarfile.REGTYPE)],
        [("a/link.mmdb", None, tarfile.SYMTYPE)],
    ],
)
def test_rejects_archives_without_exactly_one_regular_mmdb(
    tmp_path: Path, members: list[tuple[str, bytes | None, bytes]]
) -> None:
    with pytest.raises(ValueError):
        _run_extract(tmp_path, members)
    assert not (tmp_path / "out.mmdb").exists()


def test_traversal_names_never_write_outside(tmp_path: Path) -> None:
    out = _run_extract(tmp_path, [("../../evil.mmdb", b"DATA", tarfile.REGTYPE)])
    assert out.read_bytes() == b"DATA"  # se copia a `out`, nunca a la ruta del archivo
    assert not (tmp_path.parent.parent / "evil.mmdb").exists()


def test_rejects_too_many_members(tmp_path: Path) -> None:
    members = [(f"f{i}.txt", b"x", tarfile.REGTYPE) for i in range(60)]
    with pytest.raises(ValueError, match="demasiados"):
        _run_extract(tmp_path, members)


def test_manifest_datasets_are_off_and_keyed() -> None:
    specs = {s.id: s for s in dataset_specs(load_manifest(PKG))}
    for dataset_id in (CITY, ASN):
        s = specs[dataset_id]
        assert (s.mode, s.format, s.auth, s.enabled_by_default) == (
            "file", "mmdb", "source_key", False,
        )  # fmt: skip
        assert s.hosts == ("download.maxmind.com",)


def _ctx(city: dict[str, Any] | None = None, asn: dict[str, Any] | None = None) -> FakeContext:
    ds = FakeDatasets(allowed={CITY, ASN})
    if city is not None:
        ds.load_networks(CITY, city)
    if asn is not None:
        ds.load_networks(ASN, asn)
    return FakeContext(datasets=ds)


async def _run(ctx: FakeContext, value: str, type_id: str = "rastro.IPv4Address") -> list[Any]:
    return list(await spec(TID).func(InEntity(type_id, value, {}), ctx))


def test_spec_flags() -> None:
    s = spec(TID)
    assert s.active is False and s.personal_data is False
    assert set(s.datasets) == {CITY, ASN}


async def test_country_city_and_as() -> None:
    ctx = _ctx({"81.2.69.0/24": MADRID}, {"81.2.69.0/24": GOOGLE})
    out = await _run(ctx, "81.2.69.160")
    by = {e.type_id: e for e in out}
    assert by["rastro.IPv4Address"].properties == {
        "country_code": "ES", "country": "España", "asn": "AS15169",
    }  # fmt: skip
    assert by["rastro.Country"].value == "España"
    loc = by["rastro.Location"]
    assert loc.properties["latitude"] == 40.42 and loc.properties["longitude"] == -3.7
    assert loc.properties["accuracy_radius_km"] == 20 and loc.properties["city"] == "Madrid"
    assert by["rastro.AS"].value == "AS15169" and by["rastro.AS"].properties == {"name": "GOOGLE"}


async def test_only_asn_ready_still_answers() -> None:
    out = await _run(_ctx(None, {"2a00::/12": GOOGLE}), "2a00:1450::1", "rastro.IPv6Address")
    assert [e.type_id for e in out] == ["rastro.IPv6Address", "rastro.AS"]


async def test_nothing_downloaded_says_what_to_do() -> None:
    with pytest.raises(Exception, match="clave de MaxMind"):
        await _run(_ctx(), "81.2.69.1")


async def test_unknown_ip_returns_nothing() -> None:
    ctx = _ctx({"81.2.69.0/24": MADRID}, {})
    assert await _run(ctx, "8.8.8.8") == []
    assert ctx.logs and "no tiene datos" in ctx.logs[-1][1]


@pytest.mark.parametrize(
    "value", ["10.0.0.1", "127.0.0.1", "::1", "1.2.3.4%eth0", "x", "1.2.3.4\n"]
)
async def test_rejects_private_and_malformed(value: str) -> None:
    with pytest.raises(Exception):  # noqa: B017 - SourceError del paquete
        await _run(_ctx({"0.0.0.0/0": MADRID}), value)


async def test_ignores_malformed_records() -> None:
    bad = {
        "country": {"iso_code": "españa", "names": "no es un dict"},
        "location": {"latitude": 999, "longitude": True, "accuracy_radius": -5},
    }
    out = await _run(
        _ctx({"81.2.69.0/24": bad}, {"81.2.69.0/24": {"autonomous_system_number": True}}),
        "81.2.69.1",
    )
    assert out == []
