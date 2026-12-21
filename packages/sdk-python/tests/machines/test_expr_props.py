"""Propiedades del evaluador de expresiones con hypothesis (F5 · E1)."""

from typing import Any

from hypothesis import assume, given, settings
from hypothesis import strategies as st

from rastro_sdk.machines.expr_eval import EntityView, evaluate
from rastro_sdk.machines.expr_lex import ExprError
from rastro_sdk.machines.expr_parse import (
    PATHS,
    And,
    Cmp,
    Expr,
    ListLit,
    Lit,
    Not,
    Or,
    Path,
    parse,
    render,
)

OPS = ["==", "!=", "<", "<=", ">", ">=", "in", "contains", "startswith", "endswith"]
PATTERNS = ["^a", "b$", "[0-9]+", "x|y", "(?i)abc", "\\d{2,3}", "ñ.é"]
VOCAB = [
    *OPS,
    "matches",
    "and",
    "or",
    "not",
    "true",
    "false",
    "null",
    "(",
    ")",
    "[",
    "]",
    ",",
    "value",
    "entity.type",
    "entity.ip_scope",
    "properties.a",
    "properties.",
    "'x'",
    "'^(a+)+$'",
    "'(?=a)'",
    '"y"',
    "'",
    "\\",
    "1",
    "-2.5",
    "=",
    "!",
    "é",
    "1.",
    "",
]

ident = st.from_regex(r"[a-z_][a-z0-9_]{0,8}", fullmatch=True)
literals = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(min_value=-(10**30), max_value=10**30),
    st.floats(min_value=-1e9, max_value=1e9, allow_nan=False),
    st.text(max_size=12),
)
paths = st.one_of(st.sampled_from(sorted(PATHS)), ident.map(lambda n: f"properties.{n}"))
terms = st.one_of(
    literals.map(Lit),
    paths.map(Path),
    st.lists(literals, min_size=1, max_size=5).map(lambda xs: ListLit(tuple(xs))),
)


def _compound(children: st.SearchStrategy[Expr]) -> st.SearchStrategy[Expr]:
    many = st.lists(children, min_size=2, max_size=3).map(tuple)
    return st.one_of(
        st.builds(Cmp, st.sampled_from(OPS), children, children),
        children.map(Not),
        many.map(And),
        many.map(Or),
    )


trees = st.recursive(terms, _compound, max_leaves=10)


@settings(max_examples=400, deadline=None)
@given(st.text(max_size=300))
def test_parse_only_raises_expr_error_on_any_text(text: str) -> None:
    try:
        parse(text)
    except ExprError as exc:
        assert 0 <= exc.pos <= len(text)
        assert exc.message


@settings(max_examples=400, deadline=None)
@given(st.lists(st.sampled_from(VOCAB), max_size=40), st.sampled_from([" ", ""]))
def test_parse_only_raises_expr_error_on_token_soup(words: list[str], sep: str) -> None:
    text = sep.join(words)
    try:
        node = parse(text)
    except ExprError as exc:
        assert 0 <= exc.pos <= len(text)
        return
    assert parse(render(node)) == node


@settings(max_examples=300, deadline=None)
@given(trees)
def test_render_round_trips(tree: Expr) -> None:
    text = render(tree)
    try:
        again = parse(text)
    except ExprError as exc:
        assume(exc.code not in ("expr_too_long", "expr_too_many_tokens", "expr_too_deep"))
        raise
    assert again == tree
    assert render(again) == text


@settings(max_examples=200, deadline=None)
@given(st.sampled_from(PATTERNS), trees)
def test_matches_round_trips(pattern: str, left: Expr) -> None:
    text = render(Cmp("matches", left, Lit(pattern)))
    assume(len(text) <= 1_000)
    node = parse(text)
    assert isinstance(node, Cmp)
    assert node.regex is not None
    assert parse(render(node)) == node


prop_values = st.one_of(literals, st.lists(literals, max_size=4), st.dictionaries(ident, literals))
views = st.builds(
    EntityView,
    st.sampled_from(["core.IPv4Address", "core.Domain"]),
    st.one_of(st.text(max_size=10), st.sampled_from(["10.0.0.1", "8.8.8.8", "::1"])),
    st.dictionaries(ident, prop_values, max_size=4),
    st.one_of(st.none(), st.sampled_from(["red", "blue"])),
)


@settings(max_examples=300, deadline=None)
@given(trees, views)
def test_evaluation_is_total_and_boolean(tree: Expr, view: EntityView) -> None:
    result = evaluate(tree, view)
    assert result is True or result is False
    assert evaluate(Not(tree), view) is (not result)


@settings(max_examples=300, deadline=None)
@given(terms, terms, views)
def test_not_equal_is_the_negation_of_equal(a: Expr, b: Expr, view: EntityView) -> None:
    assert evaluate(Cmp("!=", a, b), view) is not evaluate(Cmp("==", a, b), view)
    assert evaluate(Cmp("==", a, b), view) is evaluate(Cmp("==", b, a), view)


@settings(max_examples=200, deadline=None)
@given(trees, trees, views)
def test_de_morgan(a: Expr, b: Expr, view: EntityView) -> None:
    left = evaluate(Not(And((a, b))), view)
    assert left is evaluate(Or((Not(a), Not(b))), view)


@given(st.integers(min_value=-(2**60), max_value=2**60))
def test_integers_equal_their_float_when_exact(n: int) -> None:
    view = EntityView("t", "v", {"n": n})
    as_float = render(Lit(float(n)))
    assert evaluate(parse(f"properties.n == {as_float}"), view) is (float(n) == n)
    assert evaluate(parse(f"properties.n == {n}"), view)


@given(st.booleans(), st.integers(min_value=-1, max_value=2))
def test_booleans_are_never_numbers(flag: bool, n: int) -> None:
    view = EntityView("t", "v", {"b": flag, "n": n})
    for op in ("==", "<", "<=", ">", ">=", "in"):
        right: Any = f"[{n}]" if op == "in" else n
        assert not evaluate(parse(f"properties.b {op} {right}"), view)
