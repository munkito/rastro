"""Las operaciones de texto cuestan según la longitud de sus operandos (hallazgo de seguridad F9
del 21/12/2026): una búsqueda de subcadena de cualquier tamaño ya no cuenta como un solo nodo."""

import pytest
from machines_timing import _VIEW, FACTOR, REFERENCE_EXPR, best_of

from rastro_sdk.machines.expr_eval import MAX_COST, EntityView, evaluate, evaluate_counted
from rastro_sdk.machines.expr_lex import ExprCostExceeded
from rastro_sdk.machines.expr_parse import parse

# El caso del informe: un texto de 29.999 «a» y una aguja de 99 caracteres que casi coincide en
# cada posición (la búsqueda ingenua de CPython hace ~3 millones de comparaciones).
HAY = "a" * 29_999
NEEDLE = "a" * 96 + "baa"


def cost(text: str, props: dict[str, object], value: str = "v") -> int:
    return evaluate_counted(parse(text), EntityView("t", value, props), budget=10**12)[1]


@pytest.mark.parametrize(
    "op", ["properties.n in properties.h", "properties.h contains properties.n"]
)
def test_hostile_substring_search_exceeds_the_budget(op: str) -> None:
    with pytest.raises(ExprCostExceeded):
        evaluate(parse(op), EntityView("t", "v", {"h": HAY, "n": NEEDLE}))


def test_substring_cost_grows_with_both_lengths() -> None:
    small = cost("properties.h contains properties.n", {"h": "a" * 300, "n": "a" * 50})
    long_hay = cost("properties.h contains properties.n", {"h": "a" * 20_000, "n": "a" * 50})
    long_both = cost("properties.h contains properties.n", {"h": "a" * 20_000, "n": "a" * 99})
    assert small < long_hay < long_both
    assert long_hay >= 20_000 * 50 // 1024


@pytest.mark.parametrize(
    "text",
    [
        "properties.a == properties.b",
        "properties.a != properties.b",
        "properties.a startswith properties.b",
        "properties.a endswith properties.b",
        "properties.a < properties.b",
    ],
)
def test_long_string_comparisons_charge_by_length(text: str) -> None:
    big = "x" * 60_000
    assert cost(text, {"a": big, "b": big}) >= 60_000 // 1024


def test_ordinary_searches_on_big_texts_still_fit() -> None:
    desc = ("lorem ipsum dolor sit amet " * 2_500)[:64_000]
    view = EntityView("t", "www.example.com", {"desc": desc})
    assert evaluate(parse("value contains '.' and value endswith '.com'"), view)
    assert not evaluate(parse("properties.desc contains 'password'"), view)
    assert evaluate(parse("'dolor' in properties.desc"), view)


def test_costliest_accepted_search_is_not_orders_of_magnitude_slower_per_unit() -> None:
    """La evaluación de texto más cara que cabe en `MAX_COST` cuesta, por unidad, lo mismo en
    orden de magnitud que una expresión corriente (referencia medida en la misma ejecución)."""
    ref_expr = parse(REFERENCE_EXPR)
    ref_cost = evaluate_counted(ref_expr, _VIEW)[1]
    ref = best_of(lambda: [evaluate(ref_expr, _VIEW) for _ in range(50)], 7) / 50 / ref_cost
    # la aguja más larga que todavía cabe: (posiciones x largo) // 1024 < MAX_COST
    m = 99
    while (len(HAY) - m + 1) * m // 1024 + 4 > MAX_COST:
        m -= 1
    expr = parse("properties.n in properties.h")
    view = EntityView("t", "v", {"h": HAY, "n": "a" * (m - 3) + "baa"})
    spent = evaluate_counted(expr, view)[1]
    worst = best_of(lambda: evaluate(expr, view)) / spent
    assert worst <= FACTOR * ref
