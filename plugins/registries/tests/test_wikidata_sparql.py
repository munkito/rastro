"""Consulta SPARQL parametrizada: el nombre va como literal escapado y la forma no cambia."""

import re

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from registries_tests_helpers import transforms_module

W = transforms_module("wikidata_sparql")

# un literal SPARQL: comillas, y dentro solo caracteres sin escapar o escapes válidos
LITERAL = re.compile(r'^"(?:[^"\\\n\r]|\\[tnrbf"\\]|\\u[0-9a-fA-F]{4})*"$')
HOSTILE = [
    'Acme "S.L."',
    "Acme\\",
    "Acme\nOtra línea",
    "Acme\r\nX",
    "Acme } UNION { ?s ?p ?o }",
    '" } } SELECT * WHERE { ?s ?p ?o } #',
    "Acme\t\x00\x1f\x7f",
    "'; DROP ALL; #",
    "Acme\u2028Separador\u2029",
    '\\" } # \\',
    "{{ {labels} }} {0} %s",
    "Acme\ud800suelto",
    "ñandú 日本語 \U0001f600",
    "?x ?y ?z",
    "x" * 5000,
    "",
]


def shape(query: str, name: str) -> str:
    """La consulta sin el literal del nombre: lo que no depende del nombre."""
    lit = W.literal(name)
    return query.replace(f"{lit}@es", "<ES>").replace(f"{lit}@en", "<EN>")


@pytest.mark.parametrize("name", HOSTILE)
def test_literal_es_un_unico_token(name: str) -> None:
    assert LITERAL.match(W.literal(name))
    assert len(W.literal(name)) <= 2 + 6 * W.MAX_LITERAL


@pytest.mark.parametrize("builder", ["organization_query", "person_query"])
@pytest.mark.parametrize("name", HOSTILE)
def test_la_consulta_no_cambia_de_forma(builder: str, name: str) -> None:
    build = getattr(W, builder)
    assert shape(build(name), name) == shape(build("Acme"), "Acme")
    outside = shape(build(name), name)
    assert outside.count("SELECT") == 1 and outside.count("WHERE") == 1


def test_escapes_concretos() -> None:
    assert W.literal('a"b') == '"a\\"b"'
    assert W.literal("a\\b") == '"a\\\\b"'
    assert W.literal("a\nb\rc\td") == '"a\\nb\\rc\\td"'
    assert W.literal("a\x00b") == '"a\\u0000b"'
    assert W.literal("a}b") == '"a}b"'
    assert W.literal("ñ日") == '"ñ日"'


def test_el_nombre_no_sale_fuera_de_su_posicion() -> None:
    q = W.organization_query('X" } SELECT ?z {')
    assert q.count("VALUES ?label {") == 1
    values = re.search(r"VALUES \?label \{ (.*) \}\n", q)
    assert values is not None
    assert re.fullmatch(r'("(?:[^"\\]|\\.)*"@(?:es|en) ?){2}', values.group(1) + " ")


@settings(max_examples=300, deadline=None)
@given(st.text(max_size=300))
def test_literal_valido_para_cualquier_texto(text: str) -> None:
    assert LITERAL.match(W.literal(text))
    assert shape(W.person_query(text), text) == shape(W.person_query("a"), "a")


def test_bindings_y_qid() -> None:
    body = {
        "results": {
            "bindings": [
                {"item": {"type": "uri", "value": "http://www.wikidata.org/entity/Q95"}, "x": 5},
                "raro",
                {"y": {"value": 7}},
            ]
        }
    }
    assert W.bindings(body) == [{"item": "http://www.wikidata.org/entity/Q95"}, {}]
    assert W.bindings(None) == W.bindings([]) == W.bindings({"results": []}) == []
    assert W.qid("http://www.wikidata.org/entity/Q95") == "Q95"
    for bad in (
        "",
        "Q95",
        "http://evil.example/entity/Q95",
        "http://www.wikidata.org/entity/P31",
        "http://www.wikidata.org/entity/Q0",
    ):
        assert W.qid(bad) == ""


def test_day() -> None:
    assert W.day("2019-06-03T00:00:00Z") == "2019-06-03"
    assert W.day("") is None and W.day("ayer") is None and W.day("-0100-01-01T00:00:00Z") is None
