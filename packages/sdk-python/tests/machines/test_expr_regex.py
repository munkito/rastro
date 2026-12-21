"""`matches`: tamaño acotado de los patrones RE2 para que analizar y buscar sea rápido (F5 · E1).

RE2 es lineal en el texto, pero su coste también crece con el tamaño del programa: `\\w{1000}`
repetido tarda ~100 ms en compilarse y ~600 ms en buscar en 8.192 caracteres. Por eso el
analizador estima el tamaño desplegado de cada patrón y limita la suma por expresión.
"""

import random

import pytest
from machines_timing import FACTOR, best_of, reference

from rastro_sdk.machines.expr_eval import EntityView, evaluate
from rastro_sdk.machines.expr_lex import MAX_PATTERN_COST, ExprError, pattern_cost
from rastro_sdk.machines.expr_parse import parse

# buscar con RE2 en 8.192 caracteres cuesta hasta unas 600 veces una expresión corriente (lineal,
# pero con un programa grande); 2.000 deja margen y una explosión real son segundos
SEARCH_FACTOR = 2_000


@pytest.mark.parametrize(
    ("pattern", "cost"),
    [
        ("", 0),
        ("abc", 3),
        (".", 8),
        ("[^a]", 8),
        ("[]a]", 8),
        ("[^]a]", 8),
        ("[a\\]]x", 9),
        ("\\w", 8),
        ("\\d\\s", 16),
        ("\\.", 1),
        ("\\x{41}", 1),
        ("\\p{L}", 8),
        ("a{10}", 10),
        ("a{2,}", 3),
        ("a{2,5}", 5),
        ("a{,5}", 5),
        ("a{0}", 1),
        ("(ab){3}", 6),
        ("((a{10}){10}){10}", 1_000),
        ("a|bc", 3),
        ("(a|bc)d", 4),
        ("a*", 2),
        ("a+?", 2),
        ("(?:a)", 1),
        ("(?i)a", 1),
        ("(?P<n>a)", 1),
        ("a{x}", 4),
        ("a{1,x}", 6),
        ("{", 1),
        ("(a", 1),
        ("a)", 1),
        ("[abc", 8),
        ("\\", 1),
        ("*a", 1),
    ],
)
def test_pattern_cost(pattern: str, cost: int) -> None:
    assert pattern_cost(pattern) == cost


def test_huge_repetition_counts_do_not_overflow_work() -> None:
    assert pattern_cost("a{" + "9" * 400 + "}") > MAX_PATTERN_COST


def err(text: str) -> ExprError:
    with pytest.raises(ExprError) as info:
        parse(text)
    return info.value


def test_pattern_cost_at_limit_and_above() -> None:
    parse("value matches '.{250}'")
    e = err("value matches '.{251}'")
    assert (e.code, e.pos) == ("regex_too_complex", 14)
    assert "complejo" in e.message


def test_pattern_cost_adds_up_across_the_expression() -> None:
    parse("value matches '.{125}' or value matches '.{125}'")
    e = err("value matches '.{125}' or value matches '.{126}'")
    assert (e.code, e.pos) == ("regex_too_complex", 40)


def test_cost_is_checked_before_re2() -> None:
    assert err("value matches '.{1000}'").code == "regex_too_complex"
    assert err("value matches 'a{1001}'").code == "regex_unsupported"  # tope de RE2
    assert err("value matches '(?=a)'").code == "regex_unsupported"


ACCEPTED_WORST_CASES = [
    "[ab]*a[ab]{240}c",
    "(a|b)*a(a|b){240}c",
    ".*a.{245}c",
    "(?i)(\\w*a\\w{120})+c",
    "[^b]{249}x",
    "^(a+)+$",
    "(a|aa|aaa|aaaa|aaaaa)*b",
]


@pytest.mark.parametrize("pattern", ACCEPTED_WORST_CASES)
def test_accepted_patterns_parse_and_search_8192_chars_fast(pattern: str) -> None:
    """Sin umbrales absolutos (fallaban con la máquina cargada): relativo a una referencia de la
    misma ejecución y con la mejor de varias medidas (ver `machines_timing`)."""
    rng = random.Random(5)  # noqa: S311 - datos de prueba
    ref = reference()
    assert best_of(lambda: parse(f"value matches '{pattern}'")) < FACTOR * ref
    expr = parse(f"value matches '{pattern}'")
    texts = ["a" * 8_191 + "!", "".join(rng.choice("ab") for _ in range(8_192))]
    for view in (EntityView("t", t) for t in texts):
        took = best_of(lambda v=view: evaluate(expr, v))
        assert took < SEARCH_FACTOR * ref, (pattern, took, ref)
