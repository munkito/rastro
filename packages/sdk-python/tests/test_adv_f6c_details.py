"""Pruebas adversariales a ciegas de `entity_details` (F6c-04, ADR 0018): el verificador del SDK
tiene que rechazar, nombrando el dato, lo que el contrato prohíbe."""

from pathlib import Path
from typing import Any

import pytest
import yaml

from rastro_sdk.verify import verify_package

PLUGINS = Path(__file__).resolve().parents[3] / "plugins"
CORE = PLUGINS / "core"

TRANSFORM = """
from rastro_sdk import transform


@transform(id="demo.x.ip_info", input="rastro.IPv4Address", version="1.0.0", active=False,
           outputs=["rastro.Phrase"])
async def ip_info(entity, ctx):
    return []


@transform(id="demo.x.dom_info", input="rastro.Domain", version="1.0.0", active=False,
           outputs=["rastro.Phrase"])
async def dom_info(entity, ctx):
    return []
"""


def fact(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "f1",
        "label": "Dato",
        "label_en": "Fact",
        "property": ["country"],
        "format": "text",
        "from": ["demo.x.ip_info"],
    }
    base.update(over)
    return {k: v for k, v in base.items() if v is not None}


def nfact(**nb: Any) -> dict[str, Any]:
    neighbors = {"types": ["rastro.Phrase"], "show": "exists"}
    neighbors.update(nb)
    return fact(property=None, neighbors=neighbors)


def entry(*facts: dict[str, Any], type_id: str = "rastro.IPv4Address") -> dict[str, Any]:
    return {"type": type_id, "facts": list(facts)}


def package(root: Path, details: Any, depends: Any = None) -> Path:
    path = root / f"run{len(list(root.iterdir()))}" / "demo"
    (path / "tests").mkdir(parents=True)
    (path / "transforms").mkdir()
    (path / "transforms" / "x.py").write_text(TRANSFORM)
    manifest: dict[str, Any] = {
        "id": "demo",
        "version": "0.1.0",
        "contract": 1,
        "name": "Demo",
        "author": "Rastro",
        "license": "MIT",
        "depends": depends if depends is not None else [{"id": "core", "version": ">=1.0.0"}],
        "transforms": ["transforms/x.py"],
        "entity_details": details,
    }
    (path / "package.yaml").write_text(yaml.safe_dump(manifest, allow_unicode=True))
    return path


def problems(tmp_path: Path, details: Any, **kw: Any) -> list[str]:
    return verify_package(package(tmp_path, details, **kw), [CORE]).problems


def assert_rejected(tmp_path: Path, details: Any, needle: str = "") -> None:
    found = problems(tmp_path, details)
    assert found, "el verificador aceptó un manifiesto inválido"
    assert any(needle in p for p in found), found


def assert_ok(tmp_path: Path, details: Any) -> None:
    assert problems(tmp_path, details) == []


def test_baseline_valid(tmp_path: Path) -> None:
    assert_ok(tmp_path, [entry(fact(), nfact(show="count") | {"id": "f2"})])


# ---- match: subconjunto seguro -------------------------------------------------------------

NESTED = [
    "(a+)+", "(a*)*", "(a|a)*", "(a|aa)+", "(.*)*", "(.+)+", "((a+))+", "(a+){2,}",
    "(a{1,5}){1,5}", "(?:a+)+", "(a?)+", "(a+|b)*", "([a-z]+)*", "(\\d+\\.?)+", "^(a|b|ab)*$",
    "(.*a){10}", "(a+)+$", "^(([a-z])+.)+[A-Z]([a-z])+$", "(x+x+)+y", "((a)|(b))+",
    "(a|b)+", "(?:a|b){2,}", "(\\w+\\s?)*",
]  # fmt: skip
LOOK = ["(?=a)", "(?!a)", "(?<=a)b", "(?<!a)b", "a(?=b)", "^(?=.*x)", "(?=a)*"]
BACKREF = ["(a)\\1", "\\1", "(a)(b)\\2", "(?P<n>a)(?P=n)", "(a)\\g<1>", "(?P<n>a)\\k<n>", "\\0"]
NAMED_FLAGS = [
    "(?P<n>a)", "(?i)a", "(?i:a)", "(?s).", "(?x)a", "(?a)a", "(?m)^a", "(?-i:a)", "(?#c)a",
    "(?(1)a|b)", "(?>a+)", "(?<n>a)",
]  # fmt: skip
POSSESSIVE = ["a++", "a*+", "a?+", "a{1,2}+", "a**", "a+*", "a{1,2}{3}", "a+?+", "a???"]
BAD_SYNTAX = ["(", ")", "[a", "a{2,1}", "*a", "+", "?", "\\", "(?", "[z-a]", "a{", "\\p{L}"]


@pytest.mark.parametrize("pattern", NESTED + LOOK + BACKREF + NAMED_FLAGS + POSSESSIVE)
def test_unsafe_match_rejected(tmp_path: Path, pattern: str) -> None:
    assert_rejected(tmp_path, [entry(nfact(match=pattern))])


@pytest.mark.parametrize("pattern", BAD_SYNTAX)
def test_uncompilable_match_rejected(tmp_path: Path, pattern: str) -> None:
    assert_rejected(tmp_path, [entry(nfact(match=pattern))])


@pytest.mark.parametrize(
    "pattern",
    [
        "x{513}", "x{0,513}", "x{1,100000}", "x{1000}", "x{512,513}", "^a{1,99999999999}$",
        "a+b+c+d+", "a*b*c*d*", ".*.*.*.*", "a+b*c*d{1,2}", "\\d+\\w+\\s+\\d+",
    ],
)  # fmt: skip
def test_repetition_limits(tmp_path: Path, pattern: str) -> None:
    assert_rejected(tmp_path, [entry(nfact(match=pattern))])


def test_match_length_boundaries(tmp_path: Path) -> None:
    assert_ok(tmp_path, [entry(nfact(match="^" + "a" * 199))])
    assert_rejected(tmp_path, [entry(nfact(match="^" + "a" * 200))])
    assert_rejected(tmp_path, [entry(nfact(match="a" * 5000))])


def test_match_unicode_length_counts_characters(tmp_path: Path) -> None:
    assert_ok(tmp_path, [entry(nfact(match="é" * 200))])
    assert_rejected(tmp_path, [entry(nfact(match="é" * 201))])
    assert_rejected(tmp_path, [entry(nfact(match="\U0001f600" * 201))])


@pytest.mark.parametrize(
    "pattern",
    [
        "^v=spf1", "^v=DMARC1;", "^(a|b)$", "^[a-z]+@example\\.com$", "(?:foo|bar)",
        "\\bfoo\\b", "^a{1,5}$", "^\\d{3}-\\d+$", "a+b+c+", "^(?:ab){1,3}$", "(ab)+", "^\\S+$",
        "^[^@\\s]+@[^@\\s]+$", "a|b", "\\.", "\\$", "^$", "x{512}", "é+", "[\\d\\s]+", "(foo)",
    ],
)  # fmt: skip
def test_safe_match_accepted(tmp_path: Path, pattern: str) -> None:
    assert_ok(tmp_path, [entry(nfact(match=pattern))])


def test_match_wrong_types(tmp_path: Path) -> None:
    for bad in ("", 5, None, ["^a"], {"a": 1}, True):
        found = problems(tmp_path, [entry(nfact(match=bad))])
        assert found, repr(bad)


def test_match_null_byte_does_not_crash(tmp_path: Path) -> None:
    assert isinstance(problems(tmp_path, [entry(nfact(match="a\x00b"))]), list)


# ---- property / neighbors ------------------------------------------------------------------


def test_both_property_and_neighbors(tmp_path: Path) -> None:
    both = fact(neighbors={"types": ["rastro.Phrase"], "show": "count"})
    assert_rejected(tmp_path, [entry(both)])


def test_neither_property_nor_neighbors(tmp_path: Path) -> None:
    assert_rejected(tmp_path, [entry(fact(property=None))])


@pytest.mark.parametrize(
    "value", [[], "country", None, [1], [""], ["Bad-Name"], ["a"] * 2, ["x"] * 11]
)
def test_property_list_shapes(tmp_path: Path, value: Any) -> None:
    if value is None:
        details = [entry(fact(property=None, **{"neighbors": None}))]
        assert_rejected(tmp_path, details)
    else:
        assert_rejected(tmp_path, [entry(fact(property=value))])


def test_property_names_valid_and_ten(tmp_path: Path) -> None:
    assert_ok(tmp_path, [entry(fact(property=[f"p{i}" for i in range(10)]))])


@pytest.mark.parametrize(
    "types", [[], ["rastro.Nope"], ["nope"], "rastro.Phrase", [5], ["rastro.Phrase"] * 2]
)
def test_neighbor_types_shapes(tmp_path: Path, types: Any) -> None:
    assert_rejected(tmp_path, [entry(nfact(types=types))])


def test_neighbor_types_missing(tmp_path: Path) -> None:
    f = nfact()
    del f["neighbors"]["types"]
    assert_rejected(tmp_path, [entry(f)])


def test_neighbor_show_missing_or_unknown(tmp_path: Path) -> None:
    f = nfact()
    del f["neighbors"]["show"]
    assert_rejected(tmp_path, [entry(f)])
    for bad in ("sum", "COUNT", "", None, 1):
        assert_rejected(tmp_path, [entry(nfact(show=bad))])


@pytest.mark.parametrize("labels", [[], "TXT", [""], ["x" * 65], [5], ["TXT", "TXT"], ["a"] * 11])
def test_labels_shapes(tmp_path: Path, labels: Any) -> None:
    assert_rejected(tmp_path, [entry(nfact(labels=labels))])


def test_labels_ok(tmp_path: Path) -> None:
    assert_ok(tmp_path, [entry(nfact(labels=["TXT", "x" * 64]))])


@pytest.mark.parametrize("value", [0, 51, -1, 100, "5", 5.5, True, None, [], 2**40])
def test_max_out_of_range(tmp_path: Path, value: Any) -> None:
    assert_rejected(tmp_path, [entry(nfact(show="list", max=value))])


@pytest.mark.parametrize("value", [1, 20, 50])
def test_max_in_range(tmp_path: Path, value: int) -> None:
    assert_ok(tmp_path, [entry(nfact(show="list", max=value))])


def test_min_max_without_property(tmp_path: Path) -> None:
    assert_rejected(tmp_path, [entry(nfact(show="min_max"))])


def test_min_max_with_property(tmp_path: Path) -> None:
    assert_ok(tmp_path, [entry(nfact(show="min_max", property="first_seen"))])
    assert_ok(
        tmp_path,
        [entry(nfact(show="min_max", property="first_seen", property_max="last_seen"))],
    )


@pytest.mark.parametrize("show", ["list", "count", "exists"])
def test_property_max_needs_min_max(tmp_path: Path, show: str) -> None:
    assert_rejected(tmp_path, [entry(nfact(show=show, property_max="last_seen"))])
    assert_rejected(
        tmp_path, [entry(nfact(show=show, property="first_seen", property_max="last_seen"))]
    )


def test_property_max_with_list_and_max(tmp_path: Path) -> None:
    assert_rejected(tmp_path, [entry(nfact(show="list", max=5, property_max="x"))])


@pytest.mark.parametrize("name", ["Bad", "1a", "a-b", "", "x" * 65, 5])
def test_min_max_property_names(tmp_path: Path, name: Any) -> None:
    assert_rejected(tmp_path, [entry(nfact(show="min_max", property=name))])


# ---- identidad, tipos, forma ---------------------------------------------------------------


def test_duplicate_id_same_type(tmp_path: Path) -> None:
    assert_rejected(tmp_path, [entry(fact(), fact(property=["asn"]))])


def test_duplicate_id_across_entries_of_same_type(tmp_path: Path) -> None:
    assert_rejected(tmp_path, [entry(fact()), entry(fact(property=["asn"]))])


def test_same_id_in_different_types_is_ok(tmp_path: Path) -> None:
    other = entry(fact(**{"from": ["demo.x.dom_info"]}), type_id="rastro.Domain")
    assert_ok(tmp_path, [entry(fact()), other])


@pytest.mark.parametrize("type_id", ["rastro.Nope", "nope", "", "rastro.", "RASTRO.IPv4Address", 5])
def test_unknown_type(tmp_path: Path, type_id: Any) -> None:
    assert_rejected(tmp_path, [entry(fact(), type_id=type_id)])
    if (
        isinstance(type_id, str)
        and "." in type_id
        and type_id.startswith("rastro.")
        and len(type_id) > 7
    ):
        assert any(type_id in p for p in problems(tmp_path, [entry(fact(), type_id=type_id)]))


@pytest.mark.parametrize("bad_id", ["Bad", "1a", "a-b", "", "x" * 65, "a b", "é", None, 5, "A"])
def test_fact_id_pattern(tmp_path: Path, bad_id: Any) -> None:
    f = fact()
    f["id"] = bad_id
    assert_rejected(tmp_path, [entry(f)], needle="id")


def test_fact_id_64_ok(tmp_path: Path) -> None:
    assert_ok(tmp_path, [entry(fact(id="a" * 64))])


@pytest.mark.parametrize("key", ["id", "label", "label_en", "format", "from"])
def test_required_keys(tmp_path: Path, key: str) -> None:
    f = fact()
    del f[key]
    assert_rejected(tmp_path, [entry(f)], needle=key if key != "id" else "")


@pytest.mark.parametrize("key", ["label", "label_en"])
@pytest.mark.parametrize("value", ["", "x" * 129, None, 5])
def test_label_bounds(tmp_path: Path, key: str, value: Any) -> None:
    f = fact()
    f[key] = value
    assert_rejected(tmp_path, [entry(f)])


def test_long_labels_boundary(tmp_path: Path) -> None:
    assert_ok(tmp_path, [entry(fact(label="x" * 128, label_en="é" * 128))])


@pytest.mark.parametrize("fmt", ["html", "TEXT", "", None, "json", 5])
def test_bad_format(tmp_path: Path, fmt: Any) -> None:
    f = fact()
    f["format"] = fmt
    assert_rejected(tmp_path, [entry(f)])


@pytest.mark.parametrize("fmt", ["text", "number", "date", "bool", "url", "list"])
def test_good_formats(tmp_path: Path, fmt: str) -> None:
    assert_ok(tmp_path, [entry(fact(format=fmt))])


def test_extra_keys(tmp_path: Path) -> None:
    assert_rejected(tmp_path, [entry(fact(extra=1))])
    assert_rejected(tmp_path, [entry(nfact(extra=1))])
    top = entry(fact())
    top["extra"] = 1
    assert_rejected(tmp_path, [top], needle="extra")


def test_empty_and_oversized_lists(tmp_path: Path) -> None:
    assert_rejected(tmp_path, [{"type": "rastro.IPv4Address", "facts": []}], needle="facts")
    many = [fact(id=f"f{i}") for i in range(51)]
    assert_rejected(tmp_path, [entry(*many)], needle="facts")
    assert_ok(tmp_path, [entry(*many[:50])])


def test_too_many_entries(tmp_path: Path) -> None:
    types = ["rastro.IPv4Address"] * 101
    assert_rejected(tmp_path, [entry(fact(), type_id=t) for t in types], needle="entity_details")


def test_empty_entity_details_is_fine(tmp_path: Path) -> None:
    assert_ok(tmp_path, [])


@pytest.mark.parametrize("value", [{}, "x", 5, {"type": "rastro.IPv4Address"}, [None], ["x"]])
def test_entity_details_wrong_shape(tmp_path: Path, value: Any) -> None:
    assert_rejected(tmp_path, value, needle="entity_details")


def test_entry_missing_keys(tmp_path: Path) -> None:
    assert_rejected(tmp_path, [{"facts": [fact()]}], needle="type")
    assert_rejected(tmp_path, [{"type": "rastro.IPv4Address"}], needle="facts")


# ---- from -----------------------------------------------------------------------------------


def test_from_unknown_transform_of_own_package(tmp_path: Path) -> None:
    assert_rejected(tmp_path, [entry(fact(**{"from": ["demo.x.nope"]}))], needle="demo.x.nope")


def test_from_other_package_not_in_depends(tmp_path: Path) -> None:
    assert_rejected(tmp_path, [entry(fact(**{"from": ["geo.ipinfo.ip"]}))], needle="geo.ipinfo.ip")


def test_from_dependency_transform_ok(tmp_path: Path) -> None:
    assert_ok(tmp_path, [entry(fact(**{"from": ["core.dns.domain_to_txt", "demo.x.ip_info"]}))])


def test_from_dependency_removed_is_rejected(tmp_path: Path) -> None:
    found = problems(tmp_path, [entry(fact(**{"from": ["core.dns.domain_to_txt"]}))], depends=[])
    assert any("core.dns.domain_to_txt" in p for p in found), found


def test_from_nonexistent_in_dependency(tmp_path: Path) -> None:
    assert_rejected(tmp_path, [entry(fact(**{"from": ["core.dns.nope"]}))], needle="core.dns.nope")


@pytest.mark.parametrize(
    "bad",
    [
        ["ip_info"],
        ["demo.x"],
        ["Demo.x.ip_info"],
        [""],
        [5],
        "demo.x.ip_info",
        ["demo.x.ip_info"] * 2,
    ],
)
def test_from_malformed(tmp_path: Path, bad: Any) -> None:
    assert_rejected(tmp_path, [entry(fact(**{"from": bad}))])


def test_from_empty_list_allowed(tmp_path: Path) -> None:
    assert_ok(tmp_path, [entry(fact(**{"from": []}))])


def test_from_more_than_twenty(tmp_path: Path) -> None:
    many = [f"demo.x.t{i}" for i in range(21)]
    assert_rejected(tmp_path, [entry(fact(**{"from": many}))])


def test_one_bad_fact_among_good_ones_is_named(tmp_path: Path) -> None:
    found = problems(
        tmp_path,
        [entry(fact(id="good"), fact(id="bad_one", **{"from": ["demo.x.nope"]}))],
    )
    assert found and any("bad_one" in p or "demo.x.nope" in p for p in found), found
    assert not any(p.strip() == "good" for p in found)


def test_problems_are_reported_together(tmp_path: Path) -> None:
    details = [entry(fact(id="a1", **{"from": ["demo.x.nope"]}), fact(id="a1", **{"from": []}))]
    found = problems(tmp_path, details)
    assert any("demo.x.nope" in p for p in found) and any("a1" in p for p in found), found
