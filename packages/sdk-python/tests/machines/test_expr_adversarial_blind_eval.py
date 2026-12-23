"""Pruebas adversariales a ciegas del evaluador (F5-04): semántica, coste, tiempos e `ip_scope`."""

# ruff: noqa: RUF001, SIM105

import math
import threading
import time
from types import MappingProxyType

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from rastro_sdk.machines import MAX_COST, EntityView, ExprError, evaluate, parse
from rastro_sdk.machines.expr_lex import ExprCostExceeded


def _best(fn, n: int = 5) -> float:
    """Mejor de n medidas de `fn`: la referencia de la misma ejecución (sin umbrales absolutos)."""
    best = float("inf")
    for _ in range(n):
        t0 = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - t0)
    return best


def _ref_eval() -> float:
    """Coste de evaluar una expresión lineal y benigna sobre 8192 caracteres."""
    expr = parse("value contains 'zz'")
    view = EntityView("t", "a" * 8192)
    return _best(lambda: evaluate(expr, view))


def _ref_parse() -> float:
    return _best(lambda: parse("value contains 'zz' or value == 'a'"))


def _bound(ref: float) -> float:
    """Un coste patológico (ReDoS, cuadrático) son segundos o minutos, no un múltiplo de `ref`."""
    return 50 * ref + 0.5


def ev(text: str, value: str = "v", props=None, type_id: str = "t", bookmark=None) -> bool:
    return evaluate(parse(text), EntityView(type_id, value, props or {}, bookmark))


def props_ev(text: str, **props) -> bool:
    return ev(text, props=props)


# ------------------------------------------------------------- tipos y literales


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("true", True),
        ("false", False),
        ("null", False),
        ("1", False),
        ("'true'", False),
        ("(true)", True),
        ("not 1", True),
        ("not null", True),
        ("not true", False),
        ("not not true", True),
        ("1 == 1.0", True),
        ("1.0 == 1", True),
        ("-0 == 0", True),
        ("-0.0 == 0", True),
        ("true == 1", False),
        ("false == 0", False),
        ("1 == true", False),
        ("null == false", False),
        ("null == null", True),
        ("'1' == 1", False),
        ("[1, 2] == [1.0, 2]", True),
        ("[true] == [1]", False),
        ("[1] == [1, 2]", False),
        ("1 != 'a'", True),
        ("1 != 1.0", False),
        ("null != null", False),
        ("true < 2", False),
        ("true < false", False),
        ("null < 1", False),
        ("1 < null", False),
        ("'a' < 1", False),
        ("1 <= 'a'", False),
        ("null >= null", False),
        ("1 < 2", True),
        ("-1 < 0", True),
        ("2.5 >= 2.5", True),
        ("'a' < 'b'", True),
        ("'a' in 'abc'", True),
        ("1 in 'abc'", False),
        ("1 in [1.0]", True),
        ("true in [1]", False),
        ("1 in [true]", False),
        ("null in [null]", True),
        ("'a' contains 1", False),
        ("1 contains 'a'", False),
        ("null contains 'a'", False),
        ("'a' startswith 1", False),
        ("null endswith 'a'", False),
        ("true or 1 < 'a'", True),
        ("false and 1 < 'a'", False),
        ("not true or true", True),
        ("true or false and false", True),
        ("not false and false", False),
        ("1 == 1 and 2 == 2 or false", True),
    ],
)
def test_truth_table_for_mixed_types(text, expected):
    assert ev(text) is expected


def test_not_equal_is_always_the_negation_of_equal():
    nan, inf = float("nan"), float("inf")
    values = [
        None,
        True,
        False,
        0,
        1,
        1.0,
        -0.0,
        2**64,
        10**400,
        nan,
        inf,
        -inf,
        "",
        "a",
        "1",
        [],
        [1],
        [1.0],
        [True],
        [[1]],
        {},
        {"a": 1},
        b"a",
        b"",
        object(),
    ]
    for a in values:
        for b in values:
            p = {"a": a, "b": b}
            eq = props_ev("properties.a == properties.b", **p)
            ne = props_ev("properties.a != properties.b", **p)
            assert eq is not ne, (a, b)


def test_bool_is_not_a_number_in_properties():
    assert props_ev("properties.n == true", n=1) is False
    assert props_ev("properties.n == false", n=0) is False
    assert props_ev("properties.b == 1", b=True) is False
    assert props_ev("properties.b == 1.0", b=True) is False
    assert props_ev("properties.b < 2", b=True) is False
    assert props_ev("properties.b >= 0", b=False) is False
    assert props_ev("properties.b in [1]", b=True) is False
    assert props_ev("properties.n in [true]", n=1) is False
    assert props_ev("properties.b == true", b=True) is True
    assert props_ev("properties.b", b=True) is True
    assert props_ev("properties.b", b=1) is False
    assert props_ev("properties.b", b="true") is False
    assert props_ev("properties.b", b=[True]) is False
    assert props_ev("properties.n == 1", n=1.0) is True


def test_missing_and_none_properties_are_null():
    assert ev("properties.x == null") is True
    assert ev("properties.x != null") is False
    assert props_ev("properties.x == null", x=None) is True
    assert props_ev("properties.x != null", x=None) is False
    assert ev("not properties.x") is True
    for op in ("<", "<=", ">", ">=", "contains 'a' or", "startswith 'a' or", "matches 'a' or"):
        assert ev(f"properties.x {op} 1") is False if op[0] in "<>" else True
    assert ev("entity.bookmark == null") is True
    assert ev("entity.bookmark == 'b'", bookmark="b") is True
    assert ev("entity.bookmark != null", bookmark="b") is True
    assert ev("entity.ip_scope == null", value="not an ip") is True


def test_weird_property_values_never_raise():
    nan, inf = float("nan"), float("inf")
    weird = [
        [],
        [1, [2]],
        {},
        {"a": {"b": 1}},
        b"abc",
        bytearray(b"x"),
        nan,
        inf,
        -inf,
        10**400,
        -(10**400),
        -0.0,
        "",
        "\x00",
        "😀" * 5000,
        (1, 2),
        {1, 2},
        object(),
        1j,
        [None],
        [[[[]]]],
        list(range(3000)),
    ]
    exprs = [
        "properties.w",
        "not properties.w",
        "properties.w == 1",
        "properties.w != 'a'",
        "properties.w < 1",
        "properties.w >= 'a'",
        "properties.w in [1, 'a', null]",
        "'a' in properties.w",
        "1 in properties.w",
        "properties.w in 'abc'",
        "properties.w contains 'a'",
        "properties.w startswith 'a'",
        "properties.w endswith ''",
        "properties.w matches 'a'",
        "properties.w matches '^.*$'",
        "properties.w == properties.w",
        "properties.w == [1]",
        "properties.w < properties.w",
    ]
    for w in weird:
        for text in exprs:
            expr = parse(text)
            try:
                assert evaluate(expr, EntityView("t", "v", {"w": w})) in (True, False)
            except ExprCostExceeded:
                pass


def test_nan_inf_and_negative_zero_ordering():
    nan, inf = float("nan"), float("inf")
    assert props_ev("properties.x == 1", x=nan) is False
    assert props_ev("properties.x != 1", x=nan) is True
    for op in ("<", "<=", ">", ">="):
        assert props_ev(f"properties.x {op} 1", x=nan) is False
    assert props_ev("properties.x > 1" + "0" * 300, x=inf) is True
    assert props_ev("properties.x < -1" + "0" * 300, x=-inf) is True
    assert props_ev("properties.x == properties.y", x=inf, y=inf) is True
    assert props_ev("properties.x == 0", x=-0.0) is True
    assert props_ev("properties.x == -0", x=0) is True
    assert math.isnan(nan)


def test_huge_numbers_do_not_overflow_or_lose_precision():
    big = "1" + "0" * 400
    assert ev(f"{big} == 1.0") is False
    assert ev(f"{big} > 1.5") is True
    assert ev(f"1.5 < {big}") is True
    assert props_ev("properties.n > 1.5", n=10**400) is True
    assert props_ev("properties.n == 1.0", n=10**400) is False
    assert props_ev("properties.n < properties.m", n=10**400, m=10**400 + 1) is True
    assert props_ev("properties.n == 9007199254740993", n=9007199254740992) is False
    assert props_ev("properties.n == 9007199254740993", n=9007199254740993) is True
    assert props_ev("properties.n == 1.5", n=10**400) is False
    assert props_ev("properties.n < 1", n=float("-inf")) is True


def test_unicode_case_behaviour_is_plain_and_does_not_crash():
    def v(text, value):
        return evaluate(parse(text), EntityView("t", value))

    assert v("value contains 'a'", "A") is False
    assert v("value startswith 'k'", "K") is False  # signo Kelvin no es «k»
    assert v("value endswith 'k'", "K") is False
    assert v("value contains 'ss'", "STRASSE") is False
    assert v("value contains 'ß'", "straße") is True
    assert v("value matches 'k'", "K") is False
    assert v("value matches '^.$'", "😀") is True
    assert v("value matches '^..$'", "😀") is False
    assert v("value startswith '😀'", "😀x") is True
    assert v("value contains 'é'", "café") is False  # sin normalización oculta
    assert v("value == 'é'", "é") is False
    assert v("value matches 'a'", "\x00a") is True
    assert v("value matches '^a$'", "a\n") is False
    assert v("value matches '^a.b$'", "a\nb") is False
    assert v("value matches '^[α-ω]+$'", "αβγ") is True


@pytest.mark.parametrize("where", ["value", "property"])
def test_lone_surrogate_does_not_crash_matches(where):
    view = (
        EntityView("t", "\ud800a") if where == "value" else EntityView("t", "v", {"w": "\ud800a"})
    )
    text = "value matches 'a'" if where == "value" else "properties.w matches 'a'"
    assert evaluate(parse(text), view) in (True, False)


def test_properties_not_mutated_and_default_not_shared():
    props = {"a": [1, 2], "b": {"c": 1}}
    snap = {"a": [1, 2], "b": {"c": 1}}
    evaluate(
        parse("properties.a == properties.b or properties.a contains 'x'"),
        EntityView("t", "v", props),
    )
    assert props == snap
    assert EntityView("t", "v").properties == {}
    view = EntityView("t", "v", MappingProxyType({"a": 1}))
    assert evaluate(parse("properties.a == 1"), view) is True


# ------------------------------------------------------------- coste y tiempo


def test_cost_budget_and_limits():
    terms = " and ".join(["true"] * 100)
    expr = parse(terms)
    assert evaluate(expr, EntityView("t", "v")) is True
    with pytest.raises(ExprCostExceeded) as info:
        evaluate(expr, EntityView("t", "v"), budget=5)
    assert info.value.code == "expr_cost"
    with pytest.raises(ExprCostExceeded):
        evaluate(parse("true"), EntityView("t", "v"), budget=0)
    assert MAX_COST == 2000
    big = list(range(5000))
    ref = _ref_eval()
    t0 = time.perf_counter()
    with pytest.raises(ExprCostExceeded):
        evaluate(parse("properties.a == properties.b"), EntityView("t", "v", {"a": big, "b": big}))
    assert time.perf_counter() - t0 < _bound(ref)


def test_scanning_a_huge_list_property_is_bounded():
    big = list(range(1_000_000))
    ref = _ref_eval()
    t0 = time.perf_counter()
    try:
        r = evaluate(parse("'a' in properties.b"), EntityView("t", "v", {"b": big}))
        assert r is False
    except ExprCostExceeded:
        pass
    assert time.perf_counter() - t0 < _bound(ref)


REDOS = [
    "^(a+)+$",
    "(a|aa)+$",
    "(a*)*b",
    "(.*)(.*)(.*)(.*)(.*)x",
    "(x+x+)+y",
    "^(a|a?)+$",
    "(a+)+\\d",
    "\\w{250}",
    "[a-q][^u-z]{13}x",
    "(?:a?){200}a{200}",
    "\\w{100}\\w{100}",
    "(?s).*.*.*.*.*b",
    "(\\w+\\s?)*$",
    "^(([a-z])+.)+[A-Z]([a-z])+$",
]


@pytest.mark.parametrize("pat", REDOS)
@pytest.mark.parametrize("subject", ["a" * 8191 + "b", "a" * 8192, "a b " * 2048, "x" * 8192])
def test_redos_patterns_are_fast_to_parse_and_evaluate(pat, subject):
    text = f"value matches '{pat}'"
    ref_parse, ref = _ref_parse(), _ref_eval()
    t0 = time.perf_counter()
    try:
        expr = parse(text)
    except ExprError as err:
        assert err.code in {"regex_too_complex", "regex_unsupported", "regex_invalid"}
        return
    assert time.perf_counter() - t0 < _bound(ref_parse)
    t0 = time.perf_counter()
    assert evaluate(expr, EntityView("t", subject)) in (True, False)
    assert time.perf_counter() - t0 < _bound(ref), pat


def test_max_cost_expression_on_8192_chars_is_fast():
    text = " or ".join(["value matches '\\w{100}x'"] * 2)
    expr = parse(text)
    ref = _ref_eval()
    t0 = time.perf_counter()
    assert evaluate(expr, EntityView("t", "a" * 8192)) is False
    assert time.perf_counter() - t0 < _bound(ref)
    many = parse(" or ".join(["value contains 'zz'"] * 40))
    t0 = time.perf_counter()
    assert evaluate(many, EntityView("t", "a" * 8192)) is False
    assert time.perf_counter() - t0 < _bound(ref)
    # Desde F9 (21/12/2026) buscar en 2 millones de caracteres cuesta según su longitud y pasa
    # del tope (`expr_cost`) en vez de contar como un nodo; lo que se vigila sigue siendo que
    # termine rápido. (Un `value` real no pasa de 2.048 caracteres.)
    t0 = time.perf_counter()
    with pytest.raises(ExprCostExceeded):
        evaluate(
            parse("value contains 'zz' or value matches 'q'"), EntityView("t", "a" * 2_000_000)
        )
    assert time.perf_counter() - t0 < _bound(ref)


def test_threads_share_parsed_expr_safely():
    expr = parse("value matches '^[a-z]+$' and properties.n > 1 and entity.type == 't'")
    errors: list[object] = []

    def work(i: int) -> None:
        for j in range(300):
            want = (i + j) % 2 == 0
            value = "abc" if want else "ab1"
            got = evaluate(expr, EntityView("t", value, {"n": 2}))
            if got is not want:
                errors.append((i, j, got))

    threads = [threading.Thread(target=work, args=(i,)) for i in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == []


EXPR_PARTS = st.sampled_from(
    [
        "value",
        "entity.type",
        "entity.bookmark",
        "entity.ip_scope",
        "properties.a",
        "properties.b",
        "'x'",
        "'^a'",
        "1",
        "2.5",
        "-1",
        "true",
        "false",
        "null",
        "[1, 'x']",
    ]
)
OPS = st.sampled_from(
    ["==", "!=", "<", "<=", ">", ">=", "in", "contains", "startswith", "endswith"]
)
JSONISH = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats() | st.text(max_size=20) | st.binary(),
    lambda c: st.lists(c, max_size=4) | st.dictionaries(st.text(max_size=3), c, max_size=3),
    max_leaves=8,
)


@settings(max_examples=1500, deadline=None, suppress_health_check=list(HealthCheck))
@given(
    st.lists(st.tuples(EXPR_PARTS, OPS, EXPR_PARTS), min_size=1, max_size=6),
    st.sampled_from([" and ", " or "]),
    st.text(max_size=50),
    st.none() | st.text(max_size=10),
    JSONISH,
    JSONISH,
)
def test_fuzz_evaluate_random_views_only_raises_cost(cmps, glue, value, bookmark, a, b):
    text = glue.join(f"{x} {op} {y}" for x, op, y in cmps)
    try:
        expr = parse(text)
    except ExprError:
        return
    view = EntityView("rastro.X", value, {"a": a, "b": b}, bookmark)
    try:
        assert evaluate(expr, view) in (True, False)
    except ExprCostExceeded:
        pass
