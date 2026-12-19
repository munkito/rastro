"""F3b-02: búsqueda global GET /api/search (validación de q, comodines, alcance, resultados, auditoría)."""

import secrets

import pytest
from f3b_helpers import hits, search, search_audit, values
from graph_helpers import G, ent
from helpers import Api, add_member, no_server_error


def tok():
    return "zq" + secrets.token_hex(5)


@pytest.fixture
def me(make_user, gcase, analyst):
    """Usuario nuevo, editor del caso del módulo (cada prueba usa su propio contador de 30/min)."""
    u = make_user("analyst")
    add_member(analyst.api, gcase["id"], u.id, "editor")
    return u


def new_graph(analyst, case_id):
    r = analyst.api.post(f"/api/cases/{case_id}/graphs", json={"name": f"s-{tok()}"})
    assert r.status_code == 201, r.text
    return G(analyst.api, case_id, r.json()["id"])


# ---- validación de q ----------------------------------------------------------------------------


def test_requires_session():
    """F3b-02: sin sesión, 401."""
    assert search(Api(None), "abcdef").status_code == 401


def test_other_methods_405(me):
    """F3b-02: la ruta es solo GET."""
    for m in ("post", "put", "delete", "patch"):
        r = getattr(me.api, m)("/api/search", params={"q": "abcdef"})
        assert r.status_code == 405, (m, r.status_code)


@pytest.mark.parametrize(
    "q,status",
    [
        ("ab", 422),
        ("abc", 200),
        ("a" * 200, 200),
        ("a" * 201, 422),
        ("  ab  ", 422),
        ("  abc  ", 200),
        (" " * 5 + "a" * 200 + " " * 5, 200),
        ("a" * 201 + "  ", 422),
        ("\t\nab\n\t", 422),
        ("", 422),
        ("   ", 422),
        ("ñ" * 3, 200),
        ("ñ" * 200, 200),
        ("ñ" * 201, 422),
        ("😀" * 3, 200),
        ("😀" * 201, 422),
        ("ab😀", 200),
    ],
)
def test_q_length_after_trim(me, q, status):
    """F3b-02: q de 3 a 200 caracteres (no bytes) tras recortar; el resto, 422."""
    r = search(me.api, q)
    assert r.status_code == status, f"{r.status_code}: {r.text[:200]}"
    no_server_error(r)


def test_missing_q_422(me):
    """F3b-02: sin q, 422."""
    r = me.api.get("/api/search")
    assert r.status_code == 422, r.text


@pytest.mark.parametrize("q", ["abc\x00def", "\x00\x00\x00", "abcdef\x00", "\x00abcdef"])
def test_nul_byte_422(me, q):
    """F3b-02: byte NUL en q, 422 (nunca 500 por el driver de Postgres)."""
    r = search(me.api, q)
    assert r.status_code == 422, f"{r.status_code}: {r.text[:200]}"


def test_repeated_q_param_no_500(me):
    """RNF-01: `q` repetido en la query no rompe nada."""
    r = me.api.get("/api/search?q=abcdef&q=ghijkl")
    no_server_error(r)
    assert r.status_code in (200, 422)


def test_422_not_echoing_and_not_audited(me, admin):
    """F3b-02: una búsqueda rechazada no se audita y su 422 no repite la entrada."""
    marker = "ZZ-MARCA-NOECO"
    r = search(me.api, marker * 20)  # > 200
    assert r.status_code == 422
    assert marker not in r.text
    search(me.api, "ab")
    search(me.api, "a\x00bcd")
    assert search_audit(admin, me.username) == []


# ---- comodines, caracteres especiales -----------------------------------------------------------------


@pytest.fixture
def wild(g, me):
    """Entidades 'qzq' (control), 'q%q', 'q_q' y 'q\\q', más un valor con barra."""
    g.add(
        ent("a", "rastro.Phrase", "qzq"),
        ent("b", "rastro.Phrase", "q%q"),
        ent("c", "rastro.Phrase", "q_q"),
        ent("d", "rastro.Phrase", "q\\q"),
        ent("e", "rastro.Phrase", "solo texto normal"),
    )
    return g


@pytest.mark.parametrize("q", ["%%%", "___", "%_%", "\\\\\\", "%%%%%%%%%%", "_%_%_", "%\\%"])
def test_only_wildcards_match_nothing(wild, me, q):
    """F3b-02: `%`, `_` y `\\` son texto: una q solo de comodines no devuelve nada."""
    assert values(search(me.api, q)) == []


@pytest.mark.parametrize("q", ["q%q", "q_q", "q\\q"])
def test_special_chars_are_literal(wild, me, q):
    """F3b-02: `q%q`, `q_q`, `q\\q` encuentran su valor literal y nunca `qzq` (que un comodín sí casaría)."""
    vs = values(search(me.api, q))
    assert q in vs, vs
    assert "qzq" not in vs, vs


@pytest.mark.parametrize("q", ["q%z", "%qzq", "qzq%", "%", "q__"])
def test_wildcard_in_pattern_does_not_widen(wild, me, q):
    """F3b-02: añadir `%`/`_` a una consulta no amplía el resultado a valores que no la contienen."""
    r = search(me.api, q if len(q.strip()) >= 3 else q + "xx")
    assert r.status_code in (200, 422)
    if r.status_code == 200:
        assert "solo texto normal" not in values(r)


SQLI = [
    "' OR '1'='1",
    "'; DROP TABLE entities;--",
    "%' OR 1=1 --",
    '" or ""="',
    "abc') UNION SELECT value FROM entities--",
    "${7*7}",
    "{{7*7}}",
    "../../etc/passwd",
    "a\\'; select pg_sleep(5)--",
    "(?i).*",
    "*:*",
    "<script>alert(1)</script>",
]


@pytest.mark.parametrize("q", SQLI)
def test_injection_strings_are_inert(g, me, q):
    """F3b-02/RNF-01: cadenas de inyección se tratan como texto: 200, sin resultados ajenos, y la búsqueda sigue viva."""
    t = tok()
    g.add(ent("a", "rastro.Phrase", f"valor {t}"))
    r = search(me.api, q)
    no_server_error(r)
    assert r.status_code == 200, r.text[:200]
    assert f"valor {t}" not in values(r)
    assert f"valor {t}" in values(search(me.api, t))


def test_long_q_with_repeated_trigram_is_fast(g, me):
    """RNF-02: 200 caracteres repetidos (peor caso para trigramas) responden rápido."""
    import time

    g.add(ent("a", "rastro.Phrase", "aaa" * 50))
    t0 = time.time()
    r = search(me.api, "a" * 200)
    assert r.status_code == 200
    assert time.time() - t0 < 5


# ---- alcance ----------------------------------------------------------------------------------


def test_finds_value_substring_and_exact(g, me):
    """F3b-02: encuentra por valor exacto y por subcadena."""
    t = tok()
    g.add(ent("a", "rastro.Phrase", f"prefijo-{t}-sufijo"))
    for q in (f"prefijo-{t}-sufijo", t, f"{t}-suf"):
        assert f"prefijo-{t}-sufijo" in values(search(me.api, q)), q


def test_finds_by_property_substring(g, me):
    """F3b-02: también por subcadena en las propiedades."""
    t = tok()
    g.add(ent("a", "rastro.Domain", f"p{t}.example", properties={"registrar": f"Reg-{t}-Ltd"}))
    # el token está solo en la propiedad (el valor lleva otro texto: usamos un trozo del registrador)
    got = hits(search(me.api, f"Reg-{t}-Ltd"))
    assert any(h["value"] == f"p{t}.example" for h in got), got


def test_case_insensitive_on_normalized_value(g, me):
    """F3b-02: el valor es el normalizado (dominio en minúsculas); buscarlo en mayúsculas debe encontrarlo (pg_trgm/ILIKE)."""
    t = tok()
    g.add(ent("a", "rastro.Domain", f"Mayus-{t}.EXAMPLE.com"))
    assert any(t in v.lower() for v in values(search(me.api, f"MAYUS-{t.upper()}.example.COM")))


def test_idn_normalized_value_is_searchable(g, me):
    """F3b-02/F1 §4: un IDN se guarda en punycode; se busca por su forma normalizada."""
    g.add(ent("a", "rastro.Domain", "bücher-xqz.de"))
    assert "bücher-xqz.de" in values(search(me.api, "xn--bcher-xqz"))


@pytest.mark.parametrize("q", ["bücher", "BÜCHER", "bücher", "josé", "josé", "JOSÉ"])
def test_unicode_forms_do_not_break(g, me, q):
    """F3b-02: formas Unicode (NFC/NFD, mayúsculas, acentos) no dan 500."""
    g.add(ent("a", "rastro.Person", "José García"), ent("b", "rastro.Domain", "bücher.de"))
    r = search(me.api, q)
    no_server_error(r)
    assert r.status_code == 200


def test_person_accented_found_by_exact_accent(g, me):
    """F3b-02: «josé garcía» (normalizado) se encuentra con las mismas letras, sea cual sea la caja."""
    t = tok()
    g.add(ent("a", "rastro.Person", f"José García {t}"))
    assert any(t in v.lower() for v in values(search(me.api, f"JOSÉ GARCÍA {t.upper()}")))


def test_result_shape_and_order(g, me, gcase):
    """F3b-02: forma de cada resultado, `score` en [0,1] y orden descendente por similitud."""
    t = tok()
    g.add(*(ent(f"e{i}", "rastro.Phrase", f"{t}{'x' * i}") for i in range(6)))
    r = search(me.api, t)
    body = r.json()
    assert set(body) == {"results", "truncated"} and body["truncated"] is False
    rs = body["results"]
    assert len(rs) == 6
    keys = {
        "case_id",
        "case_name",
        "graph_id",
        "graph_name",
        "entity_id",
        "type_id",
        "value",
        "score",
    }
    for h in rs:
        assert set(h) == keys, set(h) ^ keys
        assert h["case_id"] == gcase["id"] and h["case_name"] == gcase["name"]
        assert h["graph_id"] == g.gid and h["type_id"] == "rastro.Phrase"
        assert isinstance(h["score"], (int, float)) and 0 <= h["score"] <= 1
    scores = [h["score"] for h in rs]
    assert scores == sorted(scores, reverse=True)
    ents = g.ents()
    for h in rs:
        assert ents[h["entity_id"]]["value"] == h["value"]


def test_same_value_in_two_graphs_returns_both(g, g2, me):
    """F3b-02: la misma cadena en dos grafos del caso da un resultado por grafo."""
    t = tok()
    g.add(ent("a", "rastro.Phrase", f"dup {t}"))
    g2.add(ent("a", "rastro.Phrase", f"dup {t}"))
    rs = hits(search(me.api, t))
    assert {h["graph_id"] for h in rs} == {g.gid, g2.gid}


def test_deleted_graph_not_found(g, me, admin):
    """F3b-02: al borrar un grafo, sus entidades dejan de salir."""
    t = tok()
    g.add(ent("a", "rastro.Phrase", f"efimero {t}"))
    assert values(search(me.api, t))
    assert admin.delete(f"/api/graphs/{g.gid}").status_code == 204
    assert values(search(me.api, t)) == []


def test_deleted_entity_not_found(g, me):
    """F3b-02: una entidad borrada del grafo no aparece."""
    from graph_helpers import delete

    t = tok()
    ids, _ = g.add(ent("a", "rastro.Phrase", f"borrada {t}"))
    assert values(search(me.api, t))
    g.ok([delete(entity_ids=[ids["a"]])])
    assert values(search(me.api, t)) == []
