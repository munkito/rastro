"""Tokenizador del evaluador de expresiones de las machines (F5 · E1)."""

import pytest

from rastro_sdk.machines.expr_lex import MAX_CHARS, MAX_TOKENS, ExprError, Token, tokenize


def kinds(text: str) -> list[tuple[str, object]]:
    return [(t.kind, t.value) for t in tokenize(text)[:-1]]


def err(text: str) -> ExprError:
    with pytest.raises(ExprError) as info:
        tokenize(text)
    return info.value


def test_simple_comparison_with_positions() -> None:
    toks = tokenize("value == 'a'")
    assert toks == [
        Token("word", "value", 0),
        Token("op", "==", 6),
        Token("str", "a", 9),
        Token("eof", None, 12),
    ]


@pytest.mark.parametrize("op", ["==", "!=", "<", "<=", ">", ">="])
def test_symbolic_operators(op: str) -> None:
    assert kinds(f"value{op}1") == [("word", "value"), ("op", op), ("num", 1)]


@pytest.mark.parametrize("op", ["in", "contains", "startswith", "endswith", "matches"])
def test_word_operators(op: str) -> None:
    assert kinds(f"value {op} 'x'") == [("word", "value"), ("op", op), ("str", "x")]


@pytest.mark.parametrize("kw", ["and", "or", "not"])
def test_logic_keywords(kw: str) -> None:
    assert kinds(kw) == [("kw", kw)]


def test_constants() -> None:
    assert kinds("true false null") == [("lit", True), ("lit", False), ("lit", None)]


def test_keywords_are_case_sensitive() -> None:
    assert kinds("True AND Null") == [("word", "True"), ("word", "AND"), ("word", "Null")]


def test_dotted_paths_are_one_token() -> None:
    assert kinds("properties.port entity.ip_scope") == [
        ("word", "properties.port"),
        ("word", "entity.ip_scope"),
    ]


def test_word_containing_keyword_is_a_word() -> None:
    assert kinds("notvalue android") == [("word", "notvalue"), ("word", "android")]


def test_punctuation() -> None:
    assert kinds("([,])") == [("(", None), ("[", None), (",", None), ("]", None), (")", None)]


@pytest.mark.parametrize(
    ("text", "value"),
    [("0", 0), ("42", 42), ("007", 7), ("1.5", 1.5), ("-3", -3), ("-0.25", -0.25)],
)
def test_numbers(text: str, value: float) -> None:
    [(kind, got)] = kinds(text)
    assert kind == "num"
    assert got == value
    assert type(got) is type(value)


def test_huge_integer_is_exact() -> None:
    assert kinds("1" + "0" * 400) == [("num", 10**400)]


def test_decimal_overflow_is_rejected() -> None:
    e = err("value == " + "9" * 400 + ".5")
    assert (e.code, e.pos) == ("expr_number", 9)


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("'hola'", "hola"),
        ('"hola"', "hola"),
        ("'d\\'Artagnan'", "d'Artagnan"),
        ('"di \\"hola\\""', 'di "hola"'),
        ("'a\\\\b'", "a\\b"),
        ("'^\\d+\\.x$'", "^\\d+\\.x$"),
        ("'\"'", '"'),
        ('"\'"', "'"),
        ("''", ""),
        ("'ñandú 東京 🦊'", "ñandú 東京 🦊"),
        ("'dos\nlíneas'", "dos\nlíneas"),
    ],
)
def test_strings_and_escapes(text: str, value: str) -> None:
    assert kinds(text) == [("str", value)]


def test_whitespace_between_tokens() -> None:
    assert kinds(" \t\nvalue\r\n==\t1 ") == [("word", "value"), ("op", "=="), ("num", 1)]


@pytest.mark.parametrize("text", ["'abc", '"abc', "'abc\\'", "'abc\\"])
def test_unterminated_string(text: str) -> None:
    e = err(text)
    assert (e.code, e.pos) == ("expr_unterminated", 0)
    assert "cadena" in e.message


@pytest.mark.parametrize(
    ("text", "pos"),
    [("value = 1", 6), ("value ! 1", 6), ("a $ b", 2), ("value == 1.", 10), ("properties.", 10)],
)
def test_bad_characters(text: str, pos: int) -> None:
    e = err(text)
    assert (e.code, e.pos) == ("expr_bad_char", pos)


def test_single_equals_suggests_double() -> None:
    assert "==" in err("value = 1").message
    assert "!=" in err("value ! 1").message


@pytest.mark.parametrize("ch", ["é", "\u0663", "²", "\u00a0", "\x00", "-"])
def test_non_ascii_or_stray_characters_outside_strings(ch: str) -> None:
    e = err(f"value {ch}")
    assert (e.code, e.pos) == ("expr_bad_char", 6)


def test_number_followed_by_dot_word() -> None:
    e = err("1.x")
    assert (e.code, e.pos) == ("expr_bad_char", 1)


def test_length_cap_at_limit_and_above() -> None:
    at_limit = "'" + "a" * (MAX_CHARS - 2) + "'"
    assert kinds(at_limit) == [("str", "a" * (MAX_CHARS - 2))]
    e = err(at_limit + " ")
    assert (e.code, e.pos) == ("expr_too_long", MAX_CHARS)
    assert "1.000" in e.message


def test_token_cap_at_limit_and_above() -> None:
    assert len(tokenize("(" * MAX_TOKENS)) == MAX_TOKENS + 1
    e = err("(" * (MAX_TOKENS + 1))
    assert (e.code, e.pos) == ("expr_too_many_tokens", MAX_TOKENS)
    assert "256" in e.message


def test_empty_expression() -> None:
    for text in ["", "   ", "\n\t"]:
        e = err(text)
        assert e.code == "expr_empty"


def test_error_str_carries_spanish_message_and_column() -> None:
    e = err("value $")
    assert e.message.startswith("Carácter no válido")
    assert str(e) == f"{e.message} (columna 7)"
