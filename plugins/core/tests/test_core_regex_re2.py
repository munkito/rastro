"""Los patrones del núcleo dan lo mismo con RE2 que con `re` de Python (CWE-1333)."""

import re
from pathlib import Path

import pytest

from rastro_sdk.catalog import Catalog
from rastro_sdk.catalog_regex import compile_catalog_regex
from rastro_sdk.loader import load_catalog

PKG = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def catalog() -> Catalog:
    return load_catalog([PKG])


def _patterns(catalog: Catalog) -> list[str]:
    out: set[str] = set()
    for t in catalog.entity_types():
        out.update(p["validation"] for p in t["properties"] if p["validation"])
        if t["regex_detect"]:
            out.add(t["regex_detect"])
    return sorted(out)


def _corpus(catalog: Catalog) -> list[str]:
    """Muestras de todos los tipos y variaciones cerca del borde (sin `\\n`: ahí `$` difiere)."""
    base = [str(t["sample_value"]) for t in catalog.entity_types()]
    base += ["a" * 63 + ".com", "a" * 64 + ".com", ("a" * 60 + ".") * 4 + "com", "x" * 300]
    base += ["90.0,180.0", "90.1,0", "AS4294967295", "65535", "65536", "::", "1::", "256.1.1.1"]
    out: set[str] = set()
    for s in base:
        out.update({s, s[:-1], s + "x", s + ".", " " + s, s.upper(), s.lower(), s + "\u00a0"})
        out.update({s.replace(".", "\u3000", 1), s.replace(":", "\u2028", 1), s + "0"})
    return sorted(out)


def test_all_core_patterns_compile_with_re2(catalog: Catalog) -> None:
    for pattern in _patterns(catalog):
        compile_catalog_regex(pattern)  # no lanza


def test_core_patterns_behave_as_before(catalog: Catalog) -> None:
    corpus = _corpus(catalog)
    for pattern in _patterns(catalog):
        old, new = re.compile(pattern), compile_catalog_regex(pattern)
        for s in corpus:
            assert bool(old.search(s)) == new.search(s), (pattern, s)


def test_core_detection_is_unchanged(catalog: Catalog) -> None:
    for t in catalog.entity_types():
        if t["regex_detect"]:
            assert catalog.detect(str(t["sample_value"])) is not None, t["id"]
