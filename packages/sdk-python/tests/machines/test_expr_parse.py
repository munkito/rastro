"""Analizador descendente y `render` del evaluador de expresiones (F5 · E1)."""

import time

import pytest

from rastro_sdk.machines.expr_lex import ExprError
from rastro_sdk.machines.expr_parse import (
    MAX_DEPTH,
    MAX_LIST,
    MAX_PATTERN,
    And,
    Cmp,
    ListLit,
    Lit,
    Not,
    Or,
    Path,
    parse,
    render,
)

A, B, C = Path("properties.a"), Path("properties.b"), Path("properties.c")


def err(text: str) -> ExprError:
    with pytest.raises(ExprError) as info:
        parse(text)
    return info.value


@pytest.mark.parametrize(
    "path", ["value", "entity.type", "entity.bookmark", "entity.ip_scope", "properties.x_1"]
)
def test_paths(path: str) -> None:
    assert parse(path) == Path(path)


@pytest.mark.parametrize(
    "path", ["entity", "entity.value", "properties", "properties.a.b", "x", "values", "True"]
)
def test_unknown_paths(path: str) -> None:
    e = err(f"1 == {path}")
    assert (e.code, e.pos) == ("expr_unknown_path", 5)
    assert path in e.message
    assert "properties.<nombre>" in e.message


def test_literals() -> None:
    assert parse("'x'") == Lit("x")
    assert parse("-2.5") == Lit(-2.5)
    assert parse("null") == Lit(None)
    assert parse("[1, 'a', true, null]") == ListLit((1, "a", True, None))


def test_positions_are_kept_but_not_compared() -> None:
    node = parse("  value  ==  1")
    assert isinstance(node, Cmp)
    assert (node.pos, node.left.pos, node.right.pos) == (9, 2, 13)
    assert node == Cmp("==", Path("value"), Lit(1))


def test_precedence_not_or_and() -> None:
    assert parse("not properties.a or properties.b and properties.c") == Or((Not(A), And((B, C))))


def test_not_binds_looser_than_comparison() -> None:
    assert parse("not value == 1") == Not(Cmp("==", Path("value"), Lit(1)))


def test_chains_are_flat_and_parentheses_nest() -> None:
    assert parse("properties.a or properties.b or properties.c") == Or((A, B, C))
    assert parse("(properties.a or properties.b) or properties.c") == Or((Or((A, B)), C))
    assert parse("((properties.a))") == A
    assert parse("not not properties.a") == Not(Not(A))


def test_parenthesised_operands_of_a_comparison() -> None:
    assert parse("(value == 'x') == true") == Cmp(
        "==", Cmp("==", Path("value"), Lit("x")), Lit(True)
    )


@pytest.mark.parametrize(
    ("text", "code", "pos"),
    [
        ("value ==", "expr_syntax", 8),
        ("value == == 1", "expr_syntax", 9),
        ("value == 1 == 2", "expr_syntax", 11),
        ("value 1", "expr_syntax", 6),
        ("(value == 1", "expr_syntax", 11),
        ("value == 1)", "expr_syntax", 10),
        ("and value", "expr_syntax", 0),
        ("value and", "expr_syntax", 9),
        ("not", "expr_syntax", 3),
        ("()", "expr_syntax", 1),
        ("[]", "expr_syntax", 1),
        ("[1,]", "expr_syntax", 3),
        ("[1 2]", "expr_syntax", 3),
        ("[1, value]", "expr_list_item", 4),
        ("[1, [2]]", "expr_list_item", 4),
        ("[(1)]", "expr_list_item", 1),
        ("value in [1", "expr_syntax", 11),
    ],
)
def test_syntax_errors(text: str, code: str, pos: int) -> None:
    e = err(text)
    assert (e.code, e.pos) == (code, pos)


def test_syntax_messages_are_spanish_and_describe_the_token() -> None:
    assert err("value ==").message == "Se esperaba un valor y se encontró el final de la expresión"
    assert (
        err("value 'x'").message
        == "Se esperaba un operador, «and», «or» o el final y se encontró un texto"
    )
    assert "«)»" in err("value == 1)").message
    assert "un número" in err("value 1").message
    assert "literal" in err("[1, value]").message


def test_lexer_errors_propagate() -> None:
    assert err("value = 1").code == "expr_bad_char"


def test_depth_at_limit_and_above() -> None:
    ok = "(" * MAX_DEPTH + "value" + ")" * MAX_DEPTH
    assert parse(ok) == Path("value")
    e = err("(" * (MAX_DEPTH + 1) + "value" + ")" * (MAX_DEPTH + 1))
    assert (e.code, e.pos) == ("expr_too_deep", MAX_DEPTH)
    assert "32" in e.message


def test_not_counts_as_nesting() -> None:
    parse("not " * MAX_DEPTH + "value")
    e = err("not " * (MAX_DEPTH + 1) + "value")
    assert (e.code, e.pos) == ("expr_too_deep", 4 * MAX_DEPTH)
    mixed = "not (" * (MAX_DEPTH // 2) + "value" + ")" * (MAX_DEPTH // 2)
    parse(mixed)
    assert err("not " + mixed).code == "expr_too_deep"


def test_list_cap_at_limit_and_above() -> None:
    items = ", ".join(str(i) for i in range(MAX_LIST))
    node = parse(f"value in [{items}]")
    assert isinstance(node, Cmp)
    assert node.right == ListLit(tuple(range(MAX_LIST)))
    e = err(f"value in [{items}, 64]")
    assert e.code == "expr_list_too_long"
    assert e.pos == len(f"value in [{items}, ")
    assert "64" in e.message


def test_matches_compiles_the_pattern_once() -> None:
    node = parse("value matches '^a+$'")
    assert isinstance(node, Cmp)
    assert node.regex is not None
    assert node.regex.search("aaa")


@pytest.mark.parametrize("right", ["value", "1", "null", "['a']", "properties.p"])
def test_matches_needs_a_text_literal(right: str) -> None:
    e = err(f"value matches {right}")
    assert (e.code, e.pos) == ("expr_matches_literal", 14)


def test_pattern_length_at_limit_and_above() -> None:
    parse("value matches '" + "a" * MAX_PATTERN + "'")
    e = err("value matches '" + "a" * (MAX_PATTERN + 1) + "'")
    assert (e.code, e.pos) == ("regex_too_long", 14)
    assert "512" in e.message


@pytest.mark.parametrize("pattern", ["(?=a)b", "(?<=a)b", "(a)\\\\1", "a(?!b)"])
def test_backtracking_patterns_are_rejected(pattern: str) -> None:
    e = err(f"value matches '{pattern}'")
    assert (e.code, e.pos) == ("regex_unsupported", 14)
    assert "RE2" in e.message


@pytest.mark.parametrize("pattern", ["(", "a{2,1}", "[z-a]", "*"])
def test_invalid_patterns(pattern: str) -> None:
    e = err(f"value matches '{pattern}'")
    assert (e.code, e.pos) == ("regex_invalid", 14)
    assert e.message.startswith("Patrón no válido")


def test_hostile_pattern_is_linear() -> None:
    node = parse("value matches '^(a+)+$'")
    assert isinstance(node, Cmp)
    assert node.regex is not None
    # Referencia de la misma ejecución: un patrón lineal y benigno sobre el mismo texto.
    benign = parse("value matches '^a+$'")
    assert isinstance(benign, Cmp) and benign.regex is not None
    start = time.perf_counter()
    benign.regex.search("a" * 8_191 + "!")
    ref = time.perf_counter() - start
    start = time.perf_counter()
    assert not node.regex.search("a" * 8_191 + "!")
    assert time.perf_counter() - start < 20 * ref + 0.5


@pytest.mark.parametrize(
    "text",
    [
        "value == 'x'",
        "not properties.a or properties.b and properties.c",
        "(properties.a or properties.b) and not (properties.c or value)",
        "(properties.a and properties.b) and properties.c",
        "(value == 1) != (value == 2.5)",
        "not (properties.a and properties.b)",
        "value in ['a', \"b'c\", -1, 0.5, true, null]",
        "value matches '^\\\\d+\\\\.x$'",
        "entity.ip_scope == 'private' or entity.bookmark != null",
        "'d\\'A \\\\ \"q\"' == value",
    ],
)
def test_render_round_trips(text: str) -> None:
    node = parse(text)
    assert parse(render(node)) == node


def test_render_is_canonical() -> None:
    assert render(parse("not(value==1)and[1,2]contains 'x'")) == (
        "not value == 1 and [1, 2] contains 'x'"
    )
    assert render(Lit(1e16)) == "10000000000000000.0"
    assert render(Lit(-0.0)) == "-0.0"
    assert render(Lit(1e-7)) == "0.0000001"
    assert render(Not(Or((A, B)))) == "not (properties.a or properties.b)"
    assert render(Cmp("==", Not(A), And((A, B)))) == (
        "(not properties.a) == (properties.a and properties.b)"
    )
