"""Expresiones del catálogo con motor lineal (RE2): sin retroceso catastrófico (CWE-1333)."""

import time
from pathlib import Path
from typing import Any

import pytest
from test_catalog_loader import base_types, make_pkg, problems_of, tp

from rastro_sdk.catalog_regex import (
    MAX_MATCH_CHARS,
    RegexUnsupported,
    compile_catalog_regex,
    unsupported_patterns,
)
from rastro_sdk.loader import load_catalog

HOSTILE = "^(a+)+$"
HOSTILE_VALUE = "a" * 2047 + "!"


def test_nested_quantifier_is_linear() -> None:
    rx = compile_catalog_regex(HOSTILE)
    # Referencia de la misma ejecución: un patrón lineal y benigno sobre el mismo texto.
    benign = compile_catalog_regex("^a+$")
    start = time.perf_counter()
    benign.search(HOSTILE_VALUE)
    ref = time.perf_counter() - start
    start = time.perf_counter()
    assert not rx.search(HOSTILE_VALUE)
    assert rx.search("a" * 2048)
    assert time.perf_counter() - start < 20 * ref + 0.5


@pytest.mark.parametrize(
    "pattern", [r"^(a)\1$", r"^(?<=a)b$", r"^(?!x)y$", r"^a(?=b)", "^x(?=.{1,3}$)y$"]
)
def test_backtracking_only_syntax_is_unsupported(pattern: str) -> None:
    with pytest.raises(RegexUnsupported):
        compile_catalog_regex(pattern)


def test_invalid_pattern_is_value_error_not_unsupported() -> None:
    with pytest.raises(ValueError) as exc:
        compile_catalog_regex("^(abc$")
    assert not isinstance(exc.value, RegexUnsupported)


@pytest.mark.parametrize(
    ("pattern", "good", "bad"),
    [
        (r"^[A-Z]{2}$", "ES", "ES\n"),
        (r"^a[$]b$", "a$b", "a$b\n"),
        (r"^\$x$", "$x", "$x\n"),
        (r"^(?=.{1,3}$)ab$|^c$", "c", "ab\n"),
        (r"^(?=.{1,3}$)ab$|^c$", "ab", "abc"),
        (r"^(?=.{2}$)a.$", "ab", "a\n"),
        (r"^(?=.{3,}$)a+$", "aaa", "aa"),
    ],
)
def test_dollar_and_length_lookahead(pattern: str, good: str, bad: str) -> None:
    rx = compile_catalog_regex(pattern)
    assert rx.search(good) and not rx.search(bad)


def test_input_longer_than_cap_never_matches() -> None:
    rx = compile_catalog_regex("^a*$")
    assert rx.search("a" * MAX_MATCH_CHARS)
    assert not rx.search("a" * (MAX_MATCH_CHARS + 1))


def test_unsupported_patterns_of_a_raw_type() -> None:
    bad = tp("acme.Z", regex_detect=r"^(x)\1$", detect_priority=7)
    bad["properties"][0]["validation"] = "^(?<=a)b$"
    found = unsupported_patterns(bad)
    assert found == ["acme.Z.value.validation", "acme.Z.regex_detect"]
    assert unsupported_patterns(tp("acme.Y", regex_detect=HOSTILE)) == []
    assert unsupported_patterns({"id": 3, "properties": "x"}) == []  # lo malformado es del schema


def test_build_rejects_unsupported_and_keeps_hostile_harmless(tmp_path: Path) -> None:
    out = problems_of(tmp_path, [*base_types(), tp("rastro.Z", regex_detect=r"^(x)\1$")])
    assert "rastro.Z.regex_detect" in out and "RE2" in out
    hostile = tp("rastro.H", regex_detect=HOSTILE, detect_priority=9, sample_value="a" * 2048)
    hostile["properties"][0]["validation"] = HOSTILE
    # Referencia de la misma ejecución: el mismo catálogo con un patrón lineal y benigno.
    good = tp("rastro.H", regex_detect="^a+$", detect_priority=9, sample_value="a" * 2048)
    good["properties"][0]["validation"] = "^a+$"
    start = time.perf_counter()
    ref_cat = load_catalog([make_pkg(tmp_path / "g", [*base_types(), good])])
    ref_cat.detect(HOSTILE_VALUE)
    ref = time.perf_counter() - start
    start = time.perf_counter()
    cat = load_catalog([make_pkg(tmp_path / "h", [*base_types(), hostile])])
    assert cat.detect(HOSTILE_VALUE) is None
    assert cat.detect("aaaa") == "rastro.H"
    assert time.perf_counter() - start < 10 * ref + 0.5


def test_hostile_sample_value_cannot_hang_the_build(tmp_path: Path) -> None:
    hostile = tp("rastro.H", regex_detect=HOSTILE, detect_priority=9, sample_value=HOSTILE_VALUE)
    good = tp("rastro.H", regex_detect="^a+$", detect_priority=9, sample_value="a" * 2048)
    start = time.perf_counter()
    load_catalog([make_pkg(tmp_path / "g", [*base_types(), good])])
    ref = time.perf_counter() - start
    start = time.perf_counter()
    out = problems_of(tmp_path, [*base_types(), hostile])
    assert time.perf_counter() - start < 10 * ref + 0.5
    assert "sample_value no cumple regex_detect" in out


def test_detect_ignores_text_over_the_cap(tmp_path: Path) -> None:
    types: list[dict[str, Any]] = [*base_types(), tp("rastro.H", regex_detect="^a+$")]
    types[-1]["sample_value"] = "a"
    cat = load_catalog([make_pkg(tmp_path / "p", types)])
    assert cat.detect("a" * 10) == "rastro.H"
    assert cat.detect("a" * (MAX_MATCH_CHARS + 1)) is None


def test_whitespace_class_is_the_javascript_one() -> None:
    url = compile_catalog_regex(r"^(?:https?|ftp)://[^\s/?#]+(?:[/?#]\S*)?$")
    assert url.search("https://a.example/x")
    assert not url.search("https://a\u00a0b.example/")
    assert not url.search("https://a.example/x\u3000y")
    assert compile_catalog_regex(r"^\s$").search("\ufeff")
