"""Adversarial F6b1-21: la consulta SPARQL de Wikidata lleva el nombre como literal escapado.

Se escribe sin ver la implementación: se inspecciona la consulta enviada (respx) y se comprueba
que, con cualquier nombre, su esqueleto (todo menos los literales) no cambia y que los literales
decodifican al nombre. También nombres extremos y User-Agent (F6b1-11).
"""

import httpx
import pytest
from adv_registries_helpers import run_or_reject, run_transform, skeleton, sparql_of, squash

ORG = "registries.wikidata.organization"
PERSON = "registries.wikidata.person"

HOSTILE = [
    'Acme" } # ',
    'Acme"@en } UNION { ?s ?p ?o } #',
    "Acme\\",
    "Acme\\\\",
    'Acme\\"',
    'Acme\\" } LIMIT 1 #',
    "Acme\nUNION { ?s ?p ?o }",
    "Acme\r\n} #",
    "Acme\u2028} #",
    "}",
    "{",
    "#",
    "'",
    "'''",
    '"""',
    '" . } SELECT * WHERE { ?s ?p ?o } #',
    "\\u0022 } #",
    "\\U00000022 } #",
    "\\\\u0022 } #",
    "Acme\\u0022@en } #",
    "SERVICE <http://evil.example/sparql> { ?s ?p ?o }",
    "Acme\x00}",
    "Acme\t}\t#",
    "%22%7D%23",
    "Acme ?item ${x} {{7*7}}",
]

EXTREME = {
    "empty": "",
    "blank": "   ",
    "one_char": "A",
    "only_punct": "!!!???...,,,;;;",
    "rtl": "شركة الاختبار المحدودة",
    "hebrew_mixed": 'Acme בע"מ } #',
    "emoji": "Acme \U0001f680\U0001f525 Ltd",
    "mixed_scripts": "Acme Лтд 株式会社 شركة",
    "combining": "Café Nũez S.A.",
    "zero_width": "Ac​me‍ Ltd",
    "bidi_override": "Acme ‮} #",
}


def _benign_skeleton(name: str = "Zzz Benigno SA"):
    async def go(tid: str):
        _, _, seen = await run_transform(tid, name)
        assert seen, "un nombre normal debe consultar Wikidata"
        return skeleton(sparql_of(seen[0]))[0]

    return go


@pytest.mark.parametrize("tid", [ORG, PERSON])
@pytest.mark.parametrize("name", HOSTILE)
async def test_hostile_name_keeps_query_shape(tid: str, name: str) -> None:
    """F6b1-21: comillas, barras, saltos, `}`, `#` y escapes unicode no cambian la forma."""
    base = await _benign_skeleton()(tid)
    _, _, seen = await run_transform(tid, name)
    for req in seen:
        shape, values = skeleton(sparql_of(req))
        assert shape == base, f"la consulta cambió de forma con {name!r}"
        names = [v for v in values if v != "es,en"]
        assert names, "el nombre debe viajar como literal"
        for v in names:
            assert squash(v) == squash(name), f"literal {v!r} != nombre {name!r}"


@pytest.mark.parametrize("tid", [ORG, PERSON])
async def test_no_raw_newline_inside_a_literal(tid: str) -> None:
    """F6b1-21: un literal corto SPARQL no admite salto de línea sin escapar."""
    _, _, seen = await run_transform(tid, "Linea1\nLinea2\rLinea3")
    for req in seen:
        q = sparql_of(req)
        assert "Linea1\nLinea2" not in q
        assert "Linea2\rLinea3" not in q


@pytest.mark.parametrize("tid", [ORG, PERSON])
async def test_injection_does_not_add_clauses(tid: str) -> None:
    """F6b1-21: la carga inyectada no añade SERVICE, UNION ni segunda consulta."""
    base = await _benign_skeleton()(tid)
    payload = '" } UNION { SERVICE <http://evil.example/> { ?s ?p ?o } } #'
    _, _, seen = await run_transform(tid, payload)
    assert seen
    for req in seen:
        shape, _ = skeleton(sparql_of(req))
        assert shape == base
        assert "evil.example" not in shape
        assert shape.count("UNION") == base.count("UNION")


@pytest.mark.parametrize("tid", [ORG, PERSON])
@pytest.mark.parametrize("label", list(EXTREME))
async def test_extreme_names_do_not_crash_or_inject(tid: str, label: str) -> None:
    """F6b1-21: nombres extremos o no consultan, o consultan con la forma de siempre."""
    name = EXTREME[label]
    base = await _benign_skeleton()(tid)
    out, seen, _ = await run_or_reject(tid, name)
    assert out == []
    for req in seen:
        shape, values = skeleton(sparql_of(req))
        assert shape == base
        assert all(squash(v) == squash(name) for v in values if v != "es,en")


@pytest.mark.parametrize("tid", [ORG, PERSON])
@pytest.mark.parametrize("name", ["", " ", "\n", "\t \r"])
async def test_empty_name_makes_no_request_or_matches_nothing(tid: str, name: str) -> None:
    """F6b1-21: un nombre vacío nunca puede devolver entidades de Wikidata."""
    rows = {
        "results": {
            "bindings": [
                {
                    "item": {"value": "http://www.wikidata.org/entity/Q1"},
                    "itemLabel": {"value": "X"},
                }
            ]
        }
    }
    out, _, _ = await run_or_reject(tid, name, lambda r: httpx.Response(200, json=rows))
    assert out == []


@pytest.mark.parametrize("tid", [ORG, PERSON])
async def test_ten_thousand_char_name_is_bounded(tid: str) -> None:
    """F6b1-21: 10 000 caracteres no revientan: sin petición o con una consulta de forma normal."""
    name = "Acme " * 2000
    base = await _benign_skeleton()(tid)
    _, seen, _ = await run_or_reject(tid, name)
    for req in seen:
        shape, _ = skeleton(sparql_of(req))
        assert shape == base
        assert len(str(req.url)) < 100_000


@pytest.mark.parametrize("tid", [ORG, PERSON])
async def test_name_with_quotes_only_hits_the_sparql_endpoint(tid: str) -> None:
    """F6b1-21: la petición va solo a query.wikidata.org, nunca a otro host por el nombre."""
    _, _, seen = await run_transform(tid, 'Acme" } # http://evil.example/')
    assert {r.url.host for r in seen} <= {"query.wikidata.org"}


@pytest.mark.parametrize("tid", [ORG, PERSON])
async def test_malformed_bindings_do_not_crash(tid: str) -> None:
    """F6b1-21: filas sin `item`, valores vacíos o tipos raros no tumban el transform."""
    for payload in (
        {"results": {"bindings": [{}]}},
        {"results": {"bindings": [{"item": {}}]}},
        {"results": {"bindings": [{"item": {"value": ""}, "itemLabel": {"value": ""}}]}},
        {"results": {"bindings": None}},
        {"results": None},
        {},
    ):
        try:
            out, _, _ = await run_transform(
                tid, "Acme", lambda r, p=payload: httpx.Response(200, json=p)
            )
        except (KeyError, TypeError, AttributeError) as exc:  # pragma: no cover
            pytest.fail(f"respuesta {payload!r} lanzó {type(exc).__name__}: {exc}")
        assert isinstance(out, list)


async def test_person_with_hostile_name_is_marked_personal_data() -> None:
    """F6b1-21: persona pública sigue siendo `personal_data` (RGPD) y organización no."""
    from adv_registries_helpers import SPECS

    assert SPECS[PERSON].personal_data is True
    assert SPECS[ORG].personal_data is False


async def test_wikidata_error_status_is_not_silent_success() -> None:
    """F6b1-11: un 403 (User-Agent sin contacto) no puede verse como «sin resultados»."""
    try:
        out, ctx, _ = await run_transform(
            ORG, "Acme", lambda r: httpx.Response(403, text="forbidden")
        )
    except Exception:
        return
    levels = {lvl for lvl, _ in ctx.logs}
    assert out or levels & {"warning", "error"}, "403 tragado sin aviso"
