"""Profundidad de JSON sin recursión y anclas `$` de las expresiones del catálogo (sin BD)."""

import json

import pytest

from rastro_api.core.graph.typeinfo import compile_validation
from rastro_api.core.graph.validate import PROP_NAME
from rastro_api.core.jsonlimits import DepthScanner, TooDeep, value_depth


def _scan(body: bytes, limit: int = 3, chunk: int = 1) -> None:
    scanner = DepthScanner(limit)
    for i in range(0, len(body), chunk):
        scanner.feed(body[i : i + chunk])


@pytest.mark.parametrize("chunk", [1, 2, 3, 7, 1000])
def test_scanner_counts_only_structure_outside_strings(chunk: int) -> None:
    ok = json.dumps({"a": [[{"b": "[[[[{{{{"}]], "c": 'x\\"[[[[ \\\\'}).encode()
    _scan(ok, limit=4, chunk=chunk)
    with pytest.raises(TooDeep):
        _scan(ok, limit=3, chunk=chunk)


@pytest.mark.parametrize("chunk", [1, 2, 5])
def test_scanner_handles_escapes_split_between_chunks(chunk: int) -> None:
    # La cadena contiene `\"` y `\\`: ninguna comilla escapada cierra la cadena.
    body = b'["\\\\", "\\"[[[[[[", ["x"]]'
    _scan(body, limit=2, chunk=chunk)


def test_scanner_stops_early_on_huge_bodies() -> None:
    scanner = DepthScanner(32)
    with pytest.raises(TooDeep):
        scanner.feed(b"[" * 100_000)
    with pytest.raises(TooDeep):
        DepthScanner(32).feed(b'{"a":' * 50_000)


def test_value_depth_is_iterative() -> None:
    deep: object = 1
    for _ in range(100_000):
        deep = [deep]
    assert value_depth(deep) == 100_000
    assert value_depth("x") == 0 and value_depth([]) == 1 and value_depth({"a": {"b": []}}) == 3


@pytest.mark.parametrize("name", ["a\n", "ab\n"])
def test_property_name_rejects_trailing_newline(name: str) -> None:
    assert PROP_NAME.fullmatch(name) is None


@pytest.mark.parametrize(
    ("pattern", "good", "bad"),
    [
        (r"^[A-Z]{2}$", "ES", "ES\n"),
        (r"^a[$]b$", "a$b", "a$b\n"),
        (r"^\$x$", "$x", "$x\n"),
        (r"^[]$]$", "$", "$\n"),
        (r"^(?=.{1,3}$)ab$|^c$", "c", "ab\n"),
    ],
)
def test_catalog_dollar_means_end_of_text(pattern: str, good: str, bad: str) -> None:
    rx = compile_validation(pattern)
    assert rx.search(good) and not rx.search(bad)


def test_scanner_is_linear_on_unclosed_strings() -> None:
    """Una cadena sin cerrar llena de `\\"` no provoca reintentos cuadráticos."""
    import time

    # Referencia de la misma ejecución: los mismos trozos de 64 KiB, sin comillas escapadas.
    start = time.perf_counter()
    benign = DepthScanner(32)
    for _ in range(80):
        benign.feed(b"x" * 65_537)
    ref = time.perf_counter() - start
    start = time.perf_counter()
    scanner = DepthScanner(32)
    for _ in range(80):  # 80 trozos de 64 KiB: el máximo de POST /ops
        scanner.feed(b'"' + b'\\"' * 32_768)
    assert time.perf_counter() - start < 20 * ref + 0.5
