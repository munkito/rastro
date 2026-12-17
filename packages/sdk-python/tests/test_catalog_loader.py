"""Cargador y validador de catálogo: casos válidos e inválidos con paquetes temporales."""

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml

from rastro_sdk.catalog import Catalog
from rastro_sdk.errors import CatalogError
from rastro_sdk.loader import discover_packages, load_catalog, load_manifest

SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M0 0h24"/></svg>'
MANIFEST = {
    "id": "t",
    "version": "1.0.0",
    "contract": 1,
    "name": "T",
    "author": "a",
    "license": "MIT",
}


def tp(tid: str, base: str | None = "rastro.Unknown", **over: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": tid,
        "display_name": tid,
        "display_name_en": tid,
        "category": "infrastructure",
        "base": base,
        "icon": "icons/x.svg",
        "value_property": "value",
        "display_property": "value",
        "normalizer": "none",
        "properties": [{"name": "value", "type": "string", "required": True, "matching": "strict"}],
        "sample_value": "x",
    }
    data.update(over)
    return data


def make_pkg(
    root: Path, types: list[dict[str, Any]], manifest: dict[str, Any] | None = None
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "package.yaml").write_text(yaml.safe_dump(manifest or MANIFEST), encoding="utf-8")
    (root / "entities").mkdir(exist_ok=True)
    (root / "entities" / "t.yaml").write_text(yaml.safe_dump(types), encoding="utf-8")
    (root / "icons").mkdir(exist_ok=True)
    (root / "icons" / "x.svg").write_text(SVG, encoding="utf-8")
    return root


def base_types() -> list[dict[str, Any]]:
    return [
        tp("rastro.Unknown", None),
        tp("rastro.A", "rastro.Unknown"),
        tp("rastro.B", "rastro.A"),
        tp("rastro.C", "rastro.B"),
    ]


def problems_of(tmp_path: Path, types: list[dict[str, Any]]) -> str:
    with pytest.raises(CatalogError) as exc:
        load_catalog([make_pkg(tmp_path / "p", types)])
    return str(exc.value)


def test_valid_catalog_and_ancestors(tmp_path: Path) -> None:
    cat = load_catalog([make_pkg(tmp_path / "p", base_types())])
    assert isinstance(cat, Catalog)
    assert cat.ancestors("rastro.C") == ["rastro.B", "rastro.A", "rastro.Unknown"]
    assert cat.ancestors("rastro.Unknown") == []
    assert cat.is_ancestor("rastro.A", "rastro.C")
    assert not cat.is_ancestor("rastro.C", "rastro.A")
    assert not cat.is_ancestor("rastro.A", "rastro.A")
    assert cat.applicable_types("rastro.B") == ["rastro.B", "rastro.C"]
    assert cat.descendants("rastro.Unknown") == ["rastro.A", "rastro.B", "rastro.C"]
    assert cat.applicable_types("rastro.Nope") == []
    assert cat.get("rastro.C").data["icon"] == "rastro.C"  # type: ignore[union-attr]


def test_properties_are_inherited_and_redefined(tmp_path: Path) -> None:
    types = base_types()
    types[1]["properties"].append({"name": "extra", "type": "int"})
    types[2]["properties"] = [{"name": "extra", "type": "string", "matching": "strict"}]
    cat = load_catalog([make_pkg(tmp_path / "p", types)])
    props = {p["name"]: p for p in cat.get("rastro.C").data["properties"]}  # type: ignore[union-attr]
    assert set(props) == {"value", "extra"}
    assert props["extra"]["type"] == "string" and props["extra"]["matching"] == "strict"
    assert props["extra"]["required"] is False and props["extra"]["validation"] is None


def test_version_changes_with_content(tmp_path: Path) -> None:
    a = load_catalog([make_pkg(tmp_path / "a", base_types())])
    changed = base_types()
    changed[1]["display_name"] = "otro"
    b = load_catalog([make_pkg(tmp_path / "b", changed)])
    same = load_catalog([make_pkg(tmp_path / "c", base_types())])
    assert a.version == same.version != b.version


def test_missing_base(tmp_path: Path) -> None:
    types = [*base_types(), tp("rastro.Z", "rastro.NoExiste")]
    assert "rastro.NoExiste no existe" in problems_of(tmp_path, types)


def test_circular_inheritance(tmp_path: Path) -> None:
    types = [tp("rastro.Unknown", None), tp("rastro.A", "rastro.B"), tp("rastro.B", "rastro.A")]
    assert "herencia circular" in problems_of(tmp_path, types)


def test_self_base_is_a_cycle(tmp_path: Path) -> None:
    types = [tp("rastro.Unknown", None), tp("rastro.A", "rastro.A")]
    assert "herencia circular" in problems_of(tmp_path, types)


def test_invalid_category(tmp_path: Path) -> None:
    types = [*base_types(), tp("rastro.Z", category="otra")]
    assert "category" in problems_of(tmp_path, types)


def test_broken_regex_detect_and_validation(tmp_path: Path) -> None:
    types = [*base_types(), tp("rastro.Z", regex_detect="^(abc$", detect_priority=5)]
    assert "rastro.Z.regex_detect: expresión regular inválida" in problems_of(tmp_path, types)
    bad = tp("rastro.Y")
    bad["properties"][0]["validation"] = "[a-"
    assert "rastro.Y.value.validation" in problems_of(tmp_path / "2", [*base_types(), bad])


def test_non_portable_and_unanchored_regex(tmp_path: Path) -> None:
    out = problems_of(tmp_path, [*base_types(), tp("rastro.Z", regex_detect="(?i)^x$")])
    assert "JavaScript" in out
    out = problems_of(tmp_path / "2", [*base_types(), tp("rastro.Z", regex_detect="x")])
    assert "empezar por ^" in out


def test_sample_must_match(tmp_path: Path) -> None:
    out = problems_of(tmp_path, [*base_types(), tp("rastro.Z", regex_detect="^[0-9]+$")])
    assert "sample_value no cumple regex_detect" in out


def test_duplicate_ids(tmp_path: Path) -> None:
    assert "id duplicado" in problems_of(tmp_path, [*base_types(), tp("rastro.A")])


def test_duplicate_ids_across_packages(tmp_path: Path) -> None:
    one = make_pkg(tmp_path / "one", base_types())
    two = make_pkg(tmp_path / "two", [tp("rastro.A")], {**MANIFEST, "id": "u"})
    with pytest.raises(CatalogError, match="id duplicado"):
        load_catalog([one, two])


def test_value_property_must_exist(tmp_path: Path) -> None:
    out = problems_of(tmp_path, [*base_types(), tp("rastro.Z", value_property="nada")])
    assert "value_property 'nada' no está en properties" in out


def test_only_unknown_has_null_base(tmp_path: Path) -> None:
    assert "base null" in problems_of(tmp_path, [*base_types(), tp("rastro.Z", None)])


def test_missing_root(tmp_path: Path) -> None:
    assert "falta el tipo raíz" in problems_of(tmp_path, [tp("rastro.A", None)])


def test_equal_detect_priority_is_rejected(tmp_path: Path) -> None:
    a = tp("rastro.P", regex_detect="^x$", detect_priority=10)
    b = tp("rastro.Q", regex_detect="^x$", detect_priority=10)
    assert "detect_priority 10 repetida" in problems_of(tmp_path, [*base_types(), a, b])


def test_missing_icon_and_unsafe_icon(tmp_path: Path) -> None:
    root = make_pkg(tmp_path / "p", [*base_types(), tp("rastro.Z", icon="icons/falta.svg")])
    with pytest.raises(CatalogError, match=r"no existe el icono falta\.svg"):
        load_catalog([root])
    (root / "icons" / "falta.svg").write_text("<svg onload='x()'></svg>", encoding="utf-8")
    with pytest.raises(CatalogError, match="contenido activo"):
        load_catalog([root])
    (root / "icons" / "falta.svg").write_text("<svg><script>1</script></svg>", encoding="utf-8")
    with pytest.raises(CatalogError, match="contenido activo"):
        load_catalog([root])


def test_unknown_field_is_rejected(tmp_path: Path) -> None:
    assert "Additional properties" in problems_of(
        tmp_path, [*base_types(), tp("rastro.Z", color="x")]
    )


def test_bad_id_namespace(tmp_path: Path) -> None:
    assert "id" in problems_of(tmp_path, [*base_types(), tp("SinEspacio")])


def test_yaml_must_be_a_list(tmp_path: Path) -> None:
    root = make_pkg(tmp_path / "p", base_types())
    (root / "entities" / "t.yaml").write_text("id: rastro.A\n", encoding="utf-8")
    with pytest.raises(CatalogError, match="lista de tipos"):
        load_catalog([root])


def test_unreadable_yaml(tmp_path: Path) -> None:
    root = make_pkg(tmp_path / "p", base_types())
    (root / "entities" / "t.yaml").write_text("- [sin cerrar", encoding="utf-8")
    with pytest.raises(CatalogError, match="YAML ilegible"):
        load_catalog([root])


def test_manifest_problems(tmp_path: Path) -> None:
    root = make_pkg(tmp_path / "p", base_types(), {**MANIFEST, "contract": 2})
    with pytest.raises(CatalogError, match="núcleo admite 1"):
        load_manifest(root)
    root = make_pkg(tmp_path / "q", base_types(), {**MANIFEST, "version": "uno"})
    with pytest.raises(CatalogError, match="version"):
        load_manifest(root)
    with pytest.raises(CatalogError, match=r"falta package\.yaml"):
        load_manifest(tmp_path / "no")


def test_detect_uses_priority(tmp_path: Path) -> None:
    types = [
        *base_types(),
        tp("rastro.Low", regex_detect="^[a-z]+$", detect_priority=10, sample_value="abc"),
        tp("rastro.High", regex_detect="^abc$", detect_priority=50, sample_value="abc"),
    ]
    cat = load_catalog([make_pkg(tmp_path / "p", types)])
    assert cat.detect("abc") == "rastro.High"
    assert cat.detect("  abd ") == "rastro.Low"
    assert cat.detect("123") is None


def test_discover_packages(tmp_path: Path) -> None:
    make_pkg(tmp_path / "b", base_types())
    make_pkg(tmp_path / "a", base_types(), {**MANIFEST, "id": "a"})
    (tmp_path / "sin_manifiesto").mkdir()
    assert [p.name for p in discover_packages(tmp_path)] == ["a", "b"]
    assert discover_packages(tmp_path / "no") == []


def test_input_data_not_mutated(tmp_path: Path) -> None:
    types = base_types()
    snapshot = copy.deepcopy(types)
    load_catalog([make_pkg(tmp_path / "p", types)])
    assert types == snapshot
