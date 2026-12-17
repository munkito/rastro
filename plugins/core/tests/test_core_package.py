"""Tests del paquete core: contrato, catálogo mínimo, herencia, iconos y detección."""

import ipaddress
import random
import re
from pathlib import Path

import pytest

from rastro_sdk.catalog import CATEGORIES, Catalog
from rastro_sdk.loader import load_catalog, load_manifest
from rastro_sdk.verify import verify_package

PKG = Path(__file__).resolve().parents[1]

# Tipos del catálogo mínimo de docs/PROMPT.md §3.1, por categoría.
MINIMUM = {
    "infrastructure": "Unknown Phrase Domain DNSName Website MXRecord NSRecord IPv4Address "
    "IPv6Address Netblock AS URL Port Service Certificate Banner",
    "security": "Hash File CVE Malware ThreatActor Indicator Campaign",
    "personal": "Person Alias EmailAddress PhoneNumber Username Image Document",
    "organization": "Organization Company Brand",
    "location": "Location Address Country",
    "social": "SocialProfile Post",
    "finance": "CryptoWallet CryptoTransaction IBAN BankEntity",
    "device": "Device Computer MobilePhone",
}


@pytest.fixture(scope="module")
def catalog() -> Catalog:
    return load_catalog([PKG])


def test_contract_verifier_passes() -> None:
    report = verify_package(PKG)
    assert report.ok, report.problems
    assert report.types >= 43


def test_manifest() -> None:
    pkg = load_manifest(PKG)
    assert pkg.id == "core" and pkg.manifest["contract"] == 1


def test_minimum_catalog_by_category(catalog: Catalog) -> None:
    assert set(MINIMUM) == set(CATEGORIES)
    for category, names in MINIMUM.items():
        for name in names.split():
            t = catalog.get(f"rastro.{name}")
            assert t is not None, f"falta rastro.{name}"
            assert t.data["category"] == category, name
    assert len(catalog) >= 43


def test_every_type_has_icon_files_and_names(catalog: Catalog) -> None:
    for type_id in catalog.ids():
        t = catalog.get(type_id)
        assert t is not None and t.icon_path.is_file(), type_id
        assert t.data["display_name"] and t.data["display_name_en"]
    assert (PKG / "icons" / "LICENSE-lucide.txt").read_text().startswith("ISC License")


def test_no_unused_icons() -> None:
    cat = load_catalog([PKG])
    used = {t.icon_path.name for i in cat.ids() if (t := cat.get(i))}
    on_disk = {p.name for p in (PKG / "icons").glob("*.svg")}
    assert on_disk == used


def test_unknown_is_root_of_everything(catalog: Catalog) -> None:
    assert catalog.ancestors("rastro.Unknown") == []
    for type_id in catalog.ids():
        if type_id != "rastro.Unknown":
            assert catalog.ancestors(type_id)[-1] == "rastro.Unknown"


def test_hierarchy(catalog: Catalog) -> None:
    assert catalog.ancestors("rastro.MXRecord") == ["rastro.DNSName", "rastro.Unknown"]
    assert catalog.ancestors("rastro.NSRecord") == ["rastro.DNSName", "rastro.Unknown"]
    assert catalog.ancestors("rastro.Domain") == ["rastro.DNSName", "rastro.Unknown"]
    assert catalog.ancestors("rastro.Company")[0] == "rastro.Organization"
    assert catalog.ancestors("rastro.SHA256Hash")[0] == "rastro.Hash"
    assert catalog.ancestors("rastro.Image")[0] == "rastro.File"
    assert catalog.ancestors("rastro.Computer")[0] == "rastro.Device"


def test_f1_03_transform_inheritance(catalog: Catalog) -> None:
    """Un transform sobre DNSName aplica a MXRecord; uno sobre Unknown, a todos."""
    assert catalog.applies_to("rastro.DNSName", "rastro.MXRecord")
    assert "rastro.MXRecord" in catalog.applicable_types("rastro.DNSName")
    assert not catalog.applies_to("rastro.MXRecord", "rastro.DNSName")
    assert not catalog.applies_to("rastro.DNSName", "rastro.IPv4Address")
    assert set(catalog.applicable_types("rastro.Unknown")) == set(catalog.ids())


def test_inherited_properties(catalog: Catalog) -> None:
    names = {p["name"] for p in catalog.get("rastro.MXRecord").data["properties"]}  # type: ignore[union-attr]
    assert {"fqdn", "priority"} <= names
    img = {p["name"] for p in catalog.get("rastro.Image").data["properties"]}  # type: ignore[union-attr]
    assert {"name", "sha256", "width"} <= img


def test_every_type_has_a_strict_required_value_property(catalog: Catalog) -> None:
    for type_id in catalog.ids():
        data = catalog.get(type_id).data  # type: ignore[union-attr]
        value = next(p for p in data["properties"] if p["name"] == data["value_property"])
        assert value["required"] and value["matching"] == "strict", type_id


def test_sample_values_pass_own_validation(catalog: Catalog) -> None:
    for type_id in catalog.ids():
        data = catalog.get(type_id).data  # type: ignore[union-attr]
        prop = next(p for p in data["properties"] if p["name"] == data["value_property"])
        if prop["validation"]:
            assert re.search(prop["validation"], data["sample_value"]), type_id


DETECT = {
    "https://www.ejemplo.com/ruta?q=1#x": "rastro.URL",
    "ftp://ejemplo.com/f.txt": "rastro.URL",
    "ejemplo.com": "rastro.Domain",
    "sub.dominio.ejemplo.co.uk": "rastro.Domain",
    "xn--espaa-rta.com": "rastro.Domain",
    "persona.apellido+tag@ejemplo.com": "rastro.EmailAddress",
    "persona@mail.ejemplo.com": "rastro.EmailAddress",
    "203.0.113.10": "rastro.IPv4Address",
    "0.0.0.0": "rastro.IPv4Address",  # noqa: S104 - es un valor de prueba, no un bind
    "255.255.255.255": "rastro.IPv4Address",
    "2001:db8::1": "rastro.IPv6Address",
    "::1": "rastro.IPv6Address",
    "fe80:0:0:0:204:61ff:fe9d:f156": "rastro.IPv6Address",
    "203.0.113.0/24": "rastro.Netblock",
    "AS64496": "rastro.AS",
    "CVE-2024-3094": "rastro.CVE",
    "d41d8cd98f00b204e9800998ecf8427e": "rastro.MD5Hash",
    "da39a3ee5e6b4b0d3255bfef95601890afd80709": "rastro.SHA1Hash",
    "E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855": "rastro.SHA256Hash",
    "+34 600 123 456": "rastro.PhoneNumber",
    "600123456": "rastro.PhoneNumber",
    "0x52908400098527886E0F7030069857D2E4169EE7": "rastro.CryptoWallet",
    "1BvBMSEYstWetqTFn5Au4m4GFg7xJaNVN2": "rastro.CryptoWallet",
    "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq": "rastro.CryptoWallet",
    "ES91****************1332": "rastro.IBAN",
    "40.4168, -3.7038": "rastro.Location",
    "-33.8688,151.2093": "rastro.Location",
}
NOT_DETECTED = [
    "hola mundo",
    "",
    "12345",
    "999.1.1.1",
    "256.1.1.1",
    "ejemplo",
    "ES9121000418450200051332",  # un IBAN completo no se detecta: solo se acepta enmascarado
    "persona@",
    "@ejemplo.com",
    "CVE-24-1",
    "AS",
    "1.2.3",
    "http://",
    "91.0, 200.0",
    "dominio con espacios.com",
]


@pytest.mark.parametrize(("text", "expected"), DETECT.items())
def test_detect(catalog: Catalog, text: str, expected: str) -> None:
    assert catalog.detect(text) == expected


@pytest.mark.parametrize("text", NOT_DETECTED)
def test_not_detected(catalog: Catalog, text: str) -> None:
    assert catalog.detect(text) is None


def test_every_type_with_regex_detects_its_sample(catalog: Catalog) -> None:
    detectable = [i for i in catalog.ids() if catalog.get(i).data["regex_detect"]]  # type: ignore[union-attr]
    assert len(detectable) >= 14
    for type_id in detectable:
        sample = catalog.get(type_id).data["sample_value"]  # type: ignore[union-attr]
        assert catalog.detect(sample) == type_id, type_id


def test_priority_specific_before_general(catalog: Catalog) -> None:
    prio = {i: catalog.get(i).data["detect_priority"] for i in catalog.ids()}  # type: ignore[union-attr]
    assert prio["rastro.URL"] > prio["rastro.Domain"]
    assert prio["rastro.EmailAddress"] > prio["rastro.Domain"]
    assert prio["rastro.Netblock"] > prio["rastro.IPv4Address"]
    assert prio["rastro.SHA256Hash"] > prio["rastro.PhoneNumber"]


def test_ipv6_regex_agrees_with_ipaddress(catalog: Catalog) -> None:
    """El regex acepta exactamente lo que `ipaddress` (sin la forma con IPv4 incrustada)."""
    rx = catalog.get("rastro.IPv6Address").detect  # type: ignore[union-attr]
    assert rx is not None
    rng = random.Random(7)  # noqa: S311 - semilla fija: prueba reproducible, sin uso criptográfico
    pieces = ["0", "1", "a", "ff", "db8", "2001", "abcd", "12345", ":", "::", ":", "g"]
    for _ in range(40000):
        s = "".join(rng.choice(pieces) for _ in range(rng.randint(1, 14)))
        try:
            ipaddress.IPv6Address(s)
            valid = True
        except ValueError:
            valid = False
        assert bool(rx.search(s)) == valid, s


def test_ipv4_regex_agrees_with_ipaddress(catalog: Catalog) -> None:
    rx = catalog.get("rastro.IPv4Address").detect  # type: ignore[union-attr]
    assert rx is not None
    rng = random.Random(11)  # noqa: S311 - semilla fija: prueba reproducible
    for _ in range(5000):
        s = ".".join(
            str(rng.choice([0, 1, 9, 10, 99, 100, 199, 200, 249, 255, 256, 300])) for _ in range(4)
        )
        try:
            ipaddress.IPv4Address(s)
            valid = True
        except ValueError:
            valid = False
        assert bool(rx.search(s)) == valid, s


def test_iban_is_only_accepted_masked(catalog: Catalog) -> None:
    prop = next(
        p
        for p in catalog.get("rastro.IBAN").data["properties"]  # type: ignore[union-attr]
        if p["name"] == "iban_masked"
    )
    assert re.search(prop["validation"], "ES91****************1332")
    assert not re.search(prop["validation"], "ES9121000418450200051332")
