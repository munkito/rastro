"""Pruebas adversariales a ciegas del evaluador de expresiones (F5-04): análisis y topes.

Escritas solo desde el contrato público y el plan interno de F5 §1.3, sin ver la implementación.
"""

# ruff: noqa: RUF001, RUF061, SIM105, S311

import random
import time

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from rastro_sdk.machines import EntityView, ExprError, evaluate, parse, render
from rastro_sdk.machines.expr_lex import ExprCostExceeded

VIEW = EntityView("rastro.IPv4Address", "8.8.8.8", {"a": 1, "s": "x"}, None)


def code_of(text: str) -> str:
    with pytest.raises(ExprError) as info:
        parse(text)
    err = info.value
    assert isinstance(err.pos, int) and 0 <= err.pos <= len(text), (text[:60], err.pos)
    assert isinstance(err.code, str) and isinstance(err.message, str)
    return err.code


def try_parse(text: str):
    try:
        return parse(text)
    except ExprError as err:
        assert 0 <= err.pos <= len(text)
        return None


HOSTILE = [
    "__import__('os').system('id')",
    "value.__class__",
    "entity.__class__",
    "entity.__dict__",
    "properties.__class__.__mro__",
    "properties.__class__",
    "properties.__getitem__",
    "value.__class__.__bases__[0]",
    "''.__class__",
    "{value}",
    "'%s' % value",
    "f'{value}'",
    "value == '{0.__class__}'",
    "value == 'a\x00b' and \x00",
    "value\x00 == 'a'",
    "\x00",
    "\x07 true",
    "value == 'a'\x1b[31m",
    "value \\ == 'a'",
    "\\",
    "value == \\'a\\'",
    "ｖａｌｕｅ == 'a'",
    "value ＝＝ 'a'",
    "value ＝ 'a'",
    "value == 'a' аnd true",
    "value == 'a' ａｎｄ true",
    "value​== 'a'",
    "value‏== 'a'",
    "‮value == 'a'",
    "value == 'a'‮ and true",
    "value ≠ 'a'",
    "value ＜ 'a'",
    "value == ‘a’",
    "value == «a»",
    "value == `a`",
    "value == 'a' # comment",
    "value == 'a' ; true",
    "value == 'a' // x",
    "value @ 'a'",
    "value == 1²",
    "value == ²",
    "value == ١٢٣",
    "value == １２３",
    "value == ½",
    "value == 1_000",
    "value == 0x10",
    "value == 1e5",
    "value == 1e309",
    "value == -1e999",
    "value == 1.",
    "value == .5",
    "value == 1..2",
    "value == --1",
    "value == +1",
    "value == - 1",
    "value == nan",
    "value == inf",
    "value == NaN",
    "value == True",
    "value == None",
    "value == NULL",
    "value = 'a'",
    "value === 'a'",
    "value <> 'a'",
    "value && true",
    "true || false",
    "!true",
    "~1",
    "value ** 2",
    "value + 'a'",
    "lambda: 1",
    "value if true else false",
    "(lambda: 1)()",
    "value[0]",
    "value()",
    "properties.a.b",
    "properties.",
    "properties..a",
    "properties.1a",
    "properties.a-b",
    "properties.a b",
    "properties['a']",
    "properties",
    "entity",
    "entity.",
    "entity.type.x",
    "entity.ip_scope.x",
    "entity.value",
    "entity .type",
    "Entity.type",
    "VALUE",
    "1 < 2 < 3",
    "1 == 2 == 3",
    "true true",
    "true and",
    "and true",
    "not",
    "()",
    "(",
    ")",
    "(true",
    "true)",
    "[]",
    "[1,]",
    "[,1]",
    "[1 2]",
    "[value]",
    "[properties.a]",
    "[[1]]",
    "[1, [2]]",
    "[(1)]",
    "[1, 2",
    "1 in [1, 2",
    "value matches",
    "value matches 1",
    "value matches value",
    "value matches ('a')",
    "value matches ['a']",
    "value matches 'a' matches 'b'",
    "'a' matches value",
    "value matches 'a' + 'b'",
    "value matches null",
    "'abc",
    '"abc',
    "'abc\\'",
    "'abc\\",
    "value == 'a",
    "value == \"a'",
    " ",
    "\ud800",
    "value == '\ud800'",
    "é",
    "😀",
    "value == '😀' and 😀",
]


@pytest.mark.parametrize("text", HOSTILE)
def test_hostile_input_only_raises_expr_error_and_never_executes(text):
    expr = try_parse(text)
    if expr is not None:  # si algo válido sale, que evaluar tampoco lance nada raro
        evaluate(expr, VIEW)
        assert parse(render(expr)) == expr


@pytest.mark.parametrize(
    "text",
    [
        "ｖａｌｕｅ == 'a'",
        "value ＝＝ 'a'",
        "value == ²",
        "value == ١٢٣",
        "value == １２３",
        "value​== 'a'",
        "value == 'a' аnd true",
        "value == 'a' ａｎｄ true",
        "‮value == 'a'",
        "value == 1e309",
        "value == None",
        "value == True",
        "value.__class__",
        "entity.__class__",
        "value == 'a'\x00",
    ],
)
def test_lookalikes_and_non_ascii_numbers_are_rejected(text):
    assert code_of(text) in {
        "expr_bad_char",
        "expr_syntax",
        "expr_unknown_path",
        "expr_number",
    }


def test_dunder_property_name_never_leaks_python_attributes():
    for name in ("__class__", "keys", "get", "__len__", "items"):
        expr = try_parse(f"properties.{name} != null")
        if expr is not None:
            assert evaluate(expr, EntityView("t", "v", {})) is False


@pytest.mark.parametrize("text", ["", " ", "\t", "\n\n", "   \t\n "])
def test_blank_is_expr_empty(text):
    assert code_of(text) == "expr_empty"


def test_bad_char_position_points_at_the_character():
    for bad in ("$", "`", "\x00", "\\", "​", "é€"):
        text = f"value == 'a' and {bad}"
        err = pytest.raises(ExprError, parse, text).value
        assert err.code == "expr_bad_char"
        assert err.pos == text.index(bad[0])


def test_unterminated_string_and_trailing_garbage_codes():
    assert code_of("value == 'abc") == "expr_unterminated"
    assert code_of('value == "abc') == "expr_unterminated"
    assert code_of("value == 'abc\\'") == "expr_unterminated"
    assert code_of("true true") == "expr_syntax"
    assert code_of("1 < 2 < 3") == "expr_syntax"
    text = "entity.type =="
    err = pytest.raises(ExprError, parse, text).value
    assert err.code == "expr_syntax" and err.pos >= len("entity.type")


def test_unknown_path_and_list_item_and_matches_literal_codes():
    assert code_of("entity.foo == 1") == "expr_unknown_path"
    assert code_of("entity.__class__ == 1") == "expr_unknown_path"
    assert code_of("[value]") == "expr_list_item"
    assert code_of("value matches 1") == "expr_matches_literal"
    assert code_of("value matches properties.a") == "expr_matches_literal"
    assert code_of("1 == 1e309") in {"expr_number", "expr_bad_char", "expr_syntax"}
    assert code_of("1" + "0" * 400 + ".0 == 1") == "expr_number"


def test_numbers_and_strings_roundtrip_exactly():
    for text in [
        "-0 == 0",
        "-0.0 == 0",
        "0.1 == 0.1",
        "'it\\'s' == value",
        '"a\\"b" == value',
        "'\\\\' == value",
        "'\\d+\\.' == value",
        "'a\nb' == value",
        "'‮' == value",
        "'😀' == value",
        "value in ['a', 1, 2.5, true, false, null, -3]",
    ]:
        expr = parse(text)
        assert parse(render(expr)) == expr, text
        assert render(parse(render(expr))) == render(expr), text


def test_escape_semantics():
    assert evaluate(parse("'\\\\' == value"), EntityView("t", "\\"))
    assert evaluate(parse("'\\d' == value"), EntityView("t", "\\d"))
    assert evaluate(parse("'\\'' == value"), EntityView("t", "'"))
    assert evaluate(parse('"\\"" == value'), EntityView("t", '"'))
    assert evaluate(parse("value matches '^\\d+$'"), EntityView("t", "123"))
    assert not evaluate(parse("value matches '^\\d+$'"), EntityView("t", "12a"))


def test_expression_caps_chars_and_tokens():
    assert parse("true" + " " * 996) is not None  # 1.000 caracteres justos
    assert code_of("true" + " " * 997) == "expr_too_long"
    assert code_of("x" * 100_000) == "expr_too_long"
    ok = " and ".join(["1"] * 128)  # 255 tokens
    assert len(ok) <= 1000 and parse(ok) is not None
    assert code_of(" and ".join(["1"] * 130)) == "expr_too_many_tokens"
    assert code_of("(" * 300) in {"expr_too_many_tokens", "expr_too_deep", "expr_too_long"}


@pytest.mark.parametrize("n", [32, 33, 34, 40, 100, 200, 255])
def test_not_chain_and_parens_never_blow_the_stack(n):
    for text in (
        "not " * n + "true",
        "(" * n + "true" + ")" * n,
        "not (" * (n // 2) + "true" + ")" * (n // 2),
    ):
        expr = try_parse(text)
        if expr is not None:
            assert evaluate(expr, VIEW) in (True, False)


def test_depth_boundary_is_consistent_and_near_32():
    results = {}
    for n in range(28, 40):
        for kind, text in (("not", "not " * n + "true"), ("paren", "(" * n + "true" + ")" * n)):
            results[kind, n] = try_parse(text) is not None
    for kind in ("not", "paren"):
        flips = [results[kind, n] for n in range(28, 40)]
        assert flips == sorted(flips, reverse=True), (kind, flips)  # una sola transición
        assert flips[0] and not flips[-1]
        edge = max(n for n in range(28, 40) if results[kind, n])
        assert 31 <= edge <= 33, (kind, edge)  # 32 niveles, con margen de 1 por la raíz
    assert code_of("not " * 40 + "true") == "expr_too_deep"
    assert code_of("(" * 40 + "true" + ")" * 40) == "expr_too_deep"


def test_list_cap_64():
    assert parse("value in [" + ",".join(["1"] * 64) + "]") is not None
    assert code_of("value in [" + ",".join(["1"] * 65) + "]") == "expr_list_too_long"


def test_pattern_caps():
    assert parse("value matches '" + "a" * 512 + "'") is not None
    assert code_of("value matches '" + "a" * 513 + "'") == "regex_too_long"
    p = "value matches '" + "\\w{100}" + "'"  # coste 800 por patrón
    assert parse(" or ".join([p] * 2)) is not None  # 1.600 < 2.000
    assert code_of(" or ".join([p] * 3)) == "regex_too_complex"  # 2.400 > 2.000
    for pat in ("\\w{1000}", "(a{100}){100}", "(((a{10}){10}){10}){3}", "[a-z]{500}[0-9]{500}"):
        assert code_of(f"value matches '{pat}'") in {"regex_too_complex", "regex_invalid"}


@pytest.mark.parametrize(
    "pat",
    ["(?=a)a", "(?!a)a", "(?<=a)b", "(?<!a)b", "a(?=b)", "(a)\\1", "(?P<n>a)(?P=n)", "a(?=.*b)"],
)
def test_lookaround_and_backrefs_do_not_validate(pat):
    assert code_of(f"value matches '{pat}'") in {"regex_unsupported", "regex_invalid"}


@pytest.mark.parametrize(
    "pat", ["(", "[", "a**", "*a", "(?P<n", "\\\\", "[z-a]", "a{2,1}", "\\p{Nope}"]
)
def test_invalid_patterns_fail_at_parse_even_if_unreachable(pat):
    c = code_of(f"true or value matches '{pat}'")
    assert c in {"regex_invalid", "regex_unsupported", "regex_too_complex"}


def test_error_message_does_not_echo_the_whole_untrusted_input():
    for text in ("x" * 900, "entity." + "z" * 900, "value matches '" + "(" * 400 + "'"):
        err = pytest.raises(ExprError, parse, text).value
        assert len(err.message) < 300 and len(str(err)) < 330
        assert "columna" in str(err).lower()


def test_cost_exceeded_is_expr_error_subclass_with_code():
    assert issubclass(ExprCostExceeded, ExprError)
    with pytest.raises(ExprCostExceeded) as info:
        evaluate(parse(" and ".join(["true"] * 20)), VIEW, budget=3)
    assert info.value.code == "expr_cost"


# ---------------------------------------------------------------- fuzz

PIECES = [
    "value",
    "entity.type",
    "entity.bookmark",
    "entity.ip_scope",
    "properties.a",
    "properties.s",
    "'x'",
    "'8.8.8.8'",
    '"q"',
    "1",
    "-2.5",
    "0",
    "true",
    "false",
    "null",
    "[1, 'x', true]",
    "==",
    "!=",
    "<",
    "<=",
    ">",
    ">=",
    "in",
    "contains",
    "startswith",
    "endswith",
    "matches",
    "'^a+$'",
    "'(?=a)'",
    "and",
    "or",
    "not",
    "(",
    ")",
    "[",
    "]",
    ",",
    "'",
    "\\",
    "é",
    "\x00",
    "１",
    ".",
]


def _expr_text(draw_choices):
    return " ".join(draw_choices)


@settings(max_examples=1500, deadline=None, suppress_health_check=list(HealthCheck))
@given(st.lists(st.sampled_from(PIECES), max_size=40).map(_expr_text))
def test_fuzz_token_soup_parse_evaluate_roundtrip(text):
    expr = try_parse(text)
    if expr is not None:
        assert parse(render(expr)) == expr
        try:
            assert evaluate(expr, VIEW) in (True, False)
        except ExprCostExceeded:
            pass


@settings(max_examples=1500, deadline=None, suppress_health_check=list(HealthCheck))
@given(st.text(max_size=1100))
def test_fuzz_arbitrary_unicode_text(text):
    try_parse(text)


def test_seeded_random_ascii_fuzz_is_fast():
    rng = random.Random(20261221)
    alphabet = "valuenty.p ro'\"()[],=!<>and ornot0123456789-\\\n\t$é"
    worst = 0.0
    for _ in range(4000):
        text = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 120)))
        t0 = time.perf_counter()
        try_parse(text)
        worst = max(worst, time.perf_counter() - t0)
    assert worst < 0.05, worst


def test_max_size_parses_are_fast():
    cases = [
        "value matches '" + "(a+)+" * 100 + "'",
        "not " * 31 + "true",
        " and ".join(["1"] * 128),
        "value in [" + ",".join(["'" + "x" * 5 + "'"] * 64) + "]",
        "'" + "\\\\" * 490 + "' == value",
    ]
    # Referencia de la misma ejecución: analizar una expresión benigna y corta.
    ref = float("inf")
    for _ in range(5):
        t0 = time.perf_counter()
        try_parse("value contains 'zz' or value == 'a'")
        ref = min(ref, time.perf_counter() - t0)
    for text in cases:
        t0 = time.perf_counter()
        try_parse(text)
        assert time.perf_counter() - t0 < 50 * ref + 0.5, text[:40]
