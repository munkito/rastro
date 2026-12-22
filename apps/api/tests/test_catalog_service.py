"""Servicio de catálogo: carga de paquetes, herencia de transforms (F1-03) y errores."""

import shutil
from pathlib import Path

import pytest

from rastro_api.core.catalog import CatalogService, default_plugins_dir, load_catalog_service
from rastro_api.settings import Settings
from rastro_sdk.errors import CatalogError

CATEGORIES = {
    "infrastructure", "security", "personal", "organization",
    "location", "social", "finance", "device",
}  # fmt: skip


@pytest.fixture(scope="module")
def service() -> CatalogService:
    return load_catalog_service()


def test_default_dir_is_repo_plugins() -> None:
    assert (default_plugins_dir() / "core" / "package.yaml").is_file()


def test_loads_core_with_at_least_40_types_in_8_categories(service: CatalogService) -> None:
    # core y los paquetes de fuentes de plugins/ (F6b-1), que no traen tipos propios
    assert "core" in service.packages
    assert len(service) >= 40
    cats = {service.get(i)["category"] for i in service.type_ids()}  # type: ignore[index]
    assert cats == CATEGORIES


def test_ancestors_and_is_ancestor(service: CatalogService) -> None:
    assert service.ancestors("rastro.MXRecord") == ["rastro.DNSName", "rastro.Unknown"]
    assert service.is_ancestor("rastro.DNSName", "rastro.MXRecord")
    assert service.is_ancestor("rastro.Unknown", "rastro.MXRecord")
    assert not service.is_ancestor("rastro.MXRecord", "rastro.DNSName")
    assert not service.is_ancestor("rastro.MXRecord", "rastro.MXRecord")
    assert not service.is_ancestor("rastro.Nada", "rastro.MXRecord")
    assert service.ancestors("rastro.Nada") == []


def test_f1_03_transform_on_dnsname_applies_to_mxrecord(service: CatalogService) -> None:
    assert service.transform_applies("rastro.DNSName", "rastro.MXRecord")
    assert service.transform_applies("rastro.DNSName", "rastro.NSRecord")
    assert service.transform_applies("rastro.DNSName", "rastro.Domain")
    assert service.transform_applies("rastro.DNSName", "rastro.DNSName")
    assert not service.transform_applies("rastro.DNSName", "rastro.IPv4Address")
    assert not service.transform_applies("rastro.MXRecord", "rastro.DNSName")
    applicable = service.applicable_types("rastro.DNSName")
    expected = {"rastro.DNSName", "rastro.MXRecord", "rastro.NSRecord", "rastro.Domain"}
    assert expected <= set(applicable)


def test_f1_03_transform_on_unknown_applies_to_all(service: CatalogService) -> None:
    assert set(service.applicable_types("rastro.Unknown")) == set(service.type_ids())
    assert all(service.transform_applies("rastro.Unknown", i) for i in service.type_ids())


def test_unknown_ids_apply_to_nothing(service: CatalogService) -> None:
    assert service.applicable_types("rastro.Nada") == []
    assert not service.transform_applies("rastro.Unknown", "rastro.Nada")
    assert not service.transform_applies("rastro.Nada", "rastro.Nada")


def test_payload_and_etag_are_stable(service: CatalogService) -> None:
    again = load_catalog_service()
    assert again.etag == service.etag == f'"{service.version}"'
    assert again.payload == service.payload


def test_icon_for_every_type(service: CatalogService) -> None:
    for type_id in service.type_ids():
        svg = service.icon_svg(type_id)
        assert svg is not None and b"<svg" in svg, type_id
    assert service.icon_svg("rastro.Nada") is None
    assert service.icon_svg("../../etc/passwd") is None


def test_env_override_and_extra_package(tmp_path: Path) -> None:
    plugins = tmp_path / "plugins"
    ignore = shutil.ignore_patterns("tests")
    shutil.copytree(default_plugins_dir() / "core", plugins / "core", ignore=ignore)
    settings = Settings(  # type: ignore[call-arg]
        DATABASE_URL="x", REDIS_URL="y", RASTRO_MASTER_KEY="z", RASTRO_PLUGINS_DIR=str(plugins)
    )
    assert settings.plugins_dir == str(plugins)
    ext = plugins / "ext"
    (ext / "entities").mkdir(parents=True)
    (ext / "icons").mkdir()
    shutil.copy(plugins / "core" / "icons" / "cog.svg", ext / "icons" / "cog.svg")
    (ext / "package.yaml").write_text(
        "id: ext\nversion: 0.1.0\ncontract: 1\nname: E\nauthor: a\nlicense: MIT\n", encoding="utf-8"
    )
    (ext / "entities" / "e.yaml").write_text(
        "- id: ext.Widget\n  display_name: W\n  display_name_en: W\n  category: device\n"
        "  base: rastro.Device\n  icon: icons/cog.svg\n  value_property: name\n"
        "  display_property: name\n  normalizer: lower\n  properties: []\n  sample_value: w\n",
        encoding="utf-8",
    )
    service = load_catalog_service(settings.plugins_dir)
    assert service.packages == ["core", "ext"]
    assert service.ancestors("ext.Widget") == ["rastro.Device", "rastro.Unknown"]
    assert service.transform_applies("rastro.Device", "ext.Widget")
    assert service.version != load_catalog_service().version


def test_invalid_or_empty_plugins_dir_fails(tmp_path: Path) -> None:
    with pytest.raises(CatalogError, match="no hay ningún paquete"):
        load_catalog_service(tmp_path)
    bad = tmp_path / "bad"
    shutil.copytree(default_plugins_dir() / "core", bad / "core")
    (bad / "core" / "entities" / "device.yaml").write_text(
        "- id: rastro.Device\n", encoding="utf-8"
    )
    with pytest.raises(CatalogError):
        load_catalog_service(bad)
