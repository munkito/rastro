"""Validación de casos y borrado con confirmación (F0-08, F0-09, RNF-01)."""

import pytest
from helpers import CSRF, DROP, case_payload, client, iso, no_server_error, rand_name

LI = "legitimate_interest"
INVALID = {
    "sin_finalidad": {"purpose": DROP},
    "finalidad_9": {"purpose": "123456789"},
    "finalidad_vacia": {"purpose": ""},
    "finalidad_2001": {"purpose": "p" * 2001},
    "finalidad_null": {"purpose": None},
    "finalidad_lista": {"purpose": ["x" * 10]},
    "sin_base": {"legal_basis": DROP},
    "base_desconocida": {"legal_basis": "vibes"},
    "base_mayusculas": {"legal_basis": "CONSENT"},
    "base_null": {"legal_basis": None},
    "base_vacia": {"legal_basis": ""},
    "base_numero": {"legal_basis": 1},
    "li_sin_ponderacion": {"legal_basis": LI},
    "li_ponderacion_49": {"legal_basis": LI, "balancing_text": "x" * 49},
    "li_ponderacion_null": {"legal_basis": LI, "balancing_text": None},
    "li_ponderacion_vacia": {"legal_basis": LI, "balancing_text": ""},
    "retencion_ausente": {"retention_until": DROP},
    "retencion_hoy": {"retention_until": iso(0)},
    "retencion_ayer": {"retention_until": iso(-1)},
    "retencion_1900": {"retention_until": "1900-01-01"},
    "retencion_null": {"retention_until": None},
    "retencion_mes13": {"retention_until": "2099-13-45"},
    "retencion_barras": {"retention_until": "31/12/2099"},
    "retencion_texto": {"retention_until": "mañana"},
    "retencion_30feb": {"retention_until": "2099-02-30"},
    "retencion_vacia": {"retention_until": ""},
    "retencion_int": {"retention_until": 20991231},
    "retencion_lista": {"retention_until": ["2099-01-01"]},
    "revision_mal": {"review_date": "no-es-fecha"},
    "revision_99": {"review_date": "2099-99-99"},
    "revision_int": {"review_date": 5},
    "tags_21": {"tags": [f"t{i}" for i in range(21)]},
    "tag_51": {"tags": ["x" * 51]},
    "tags_texto": {"tags": "abc"},
    "tags_numeros": {"tags": [1, 2]},
    "tags_nulos": {"tags": [None]},
    "tags_dict": {"tags": {"a": 1}},
    "nombre_vacio": {"name": ""},
    "nombre_201": {"name": "n" * 201},
    "nombre_int": {"name": 123},
    "nombre_null": {"name": None},
    "nombre_ausente": {"name": DROP},
    "nombre_lista": {"name": ["a"]},
    "nombre_objeto": {"name": {"a": 1}},
    "descripcion_lista": {"description": ["x"]},
    "descripcion_objeto": {"description": {"a": 1}},
}


@pytest.mark.parametrize("over", INVALID.values(), ids=INVALID.keys())
def test_invalid_case_payloads_422(analyst, over):
    """F0-08: entradas inválidas (finalidad, base, ponderación, fechas, etiquetas, nombre, tipos) dan 422 y no crean el caso."""
    p = case_payload(**over)
    before = len(analyst.api.get("/api/cases").json())
    r = analyst.api.post("/api/cases", json=p)
    assert r.status_code == 422, (r.status_code, r.text[:200])
    no_server_error(r)
    assert len(analyst.api.get("/api/cases").json()) == before


BOUNDARY = {
    "nombre_1": {"name": "n"},
    "nombre_200": {"name": "n" * 200},
    "nombre_200_unicode": {"name": "ñ" * 200},
    "nombre_200_emoji": {"name": "😀" * 200},
    "finalidad_10": {"purpose": "p" * 10},
    "finalidad_2000": {"purpose": "p" * 2000},
    "retencion_manana": {"retention_until": iso(1)},
    "retencion_2099": {"retention_until": "2099-12-31"},
    "li_ponderacion_50": {"legal_basis": LI, "balancing_text": "b" * 50},
    "tags_20": {"tags": [f"t{i}" for i in range(20)]},
    "tag_50": {"tags": ["x" * 50]},
    "tags_vacio": {"tags": []},
    "tags_duplicadas": {"tags": ["a", "a", "a"]},
    **{
        f"base_{b}": {"legal_basis": b}
        for b in ("consent", "legal_obligation", "public_interest", "internal_security")
    },
}


@pytest.mark.parametrize("over", BOUNDARY.values(), ids=BOUNDARY.keys())
def test_valid_boundaries_accepted_and_roundtrip(analyst, make_case, over):
    """F0-08: valores justo en el límite válido se aceptan y se leen idénticos (sin recortes ni escapes)."""
    c = make_case(analyst, **over)
    got = analyst.api.get(f"/api/cases/{c['id']}").json()
    for k, v in over.items():
        if k == "tags" and over.get("tags") == ["a", "a", "a"]:
            continue
        assert got[k] == v, k
    assert got["status"] == "open"


def test_hostile_text_stored_verbatim(analyst, make_case):
    """RNF-01: comillas, SQL, HTML y unicode se guardan tal cual (y no se ejecutan)."""
    txt = "'; DROP TABLE cases;-- <script>alert(1)</script> ñ 日本 \\ \" %s {{7*7}}"
    c = make_case(analyst, name=txt, purpose=txt + " finalidad", description=txt, tags=[txt[:50]])
    got = analyst.api.get(f"/api/cases/{c['id']}").json()
    assert got["name"] == txt and got["description"] == txt


@pytest.mark.parametrize("field", ["name", "purpose", "description"])
def test_null_byte_in_text_fields_is_not_500(analyst, field):
    """RNF-01: el byte nulo (\\u0000) en texto no debe romper PostgreSQL (500): 422 o se acepta."""
    r = analyst.api.post("/api/cases", json=case_payload(**{field: "abc\u0000def " * 3}))
    assert r.status_code in (201, 422), r.status_code
    no_server_error(r)


def test_mass_assignment_ignored(analyst, analyst2):
    """F0-08: id, created_by, my_role y created_at ajenos no se aceptan en el alta.

    Ajuste explicado (17/12/2026): la prueba original exigía 201 ignorando los campos. El
    contrato (docs/api/F0.md) fija ahora que un campo desconocido se rechaza con 422, que es
    más estricto. Se comprueba que no se crea nada con esos valores.
    """

    r = analyst.api.post(
        "/api/cases",
        json=case_payload(
            id="11111111-1111-1111-1111-111111111111",
            created_by=analyst2.id,
            my_role="viewer",
            created_at="2000-01-01T00:00:00Z",
        ),
    )
    assert r.status_code == 422, r.text
    ids = [c["id"] for c in analyst.api.get("/api/cases").json()]
    assert "11111111-1111-1111-1111-111111111111" not in ids


def test_extra_unknown_fields_do_not_crash(analyst):
    """RNF-01: campos extra inesperados dan 422 o se ignoran, jamás 500, y no se reflejan."""
    r = analyst.api.post(
        "/api/cases", json=case_payload(__proto__={"x": 1}, foo="bar", **{"$where": "1"})
    )
    assert r.status_code in (201, 422)
    no_server_error(r)
    if r.status_code == 201:
        assert "foo" not in r.json() and "$where" not in r.json()


def test_status_values(analyst):
    """F0-08: status solo admite open|closed|archived."""
    r = analyst.api.post("/api/cases", json=case_payload(status="weird"))
    assert r.status_code in (201, 422)
    if r.status_code == 201:
        assert r.json()["status"] in ("open", "closed", "archived")


@pytest.mark.parametrize(
    "content,ctype",
    [
        (b'{"name": ', "application/json"),
        (b"", "application/json"),
        (b"null", "application/json"),
        (b"[]", "application/json"),
        (b'"texto"', "application/json"),
        (b"123", "application/json"),
        (b"\xff\xfe\xfd", "application/json"),
        (b'{"name":"a","name":"b"}', "application/json"),
        (b"name=x&purpose=y", "application/x-www-form-urlencoded"),
        (b'{"name":"x"}', "text/plain"),
        (b"{" * 100000, "application/json"),
        (b"[" * 100000, "application/json"),
    ],
)
def test_broken_bodies_on_case_create(analyst, content, ctype):
    """RNF-01: JSON roto, vacío, de tipo equivocado, anidado en exceso o content-type raro: 4xx, nunca 5xx ni 201."""
    r = analyst.api.post("/api/cases", content=content, headers={"content-type": ctype})
    assert r.status_code in (400, 413, 415, 422), r.status_code
    no_server_error(r)


def test_oversized_body_rejected(analyst):
    """RNF-01: un cuerpo de 8 MB se rechaza (413/422) o no se acepta como caso; jamás 500."""
    r = analyst.api.post("/api/cases", json=case_payload(description="d" * 8_000_000))
    assert r.status_code in (413, 422), r.status_code
    r = analyst.api.post("/api/cases", json=case_payload(name="n" * 8_000_000))
    assert r.status_code in (413, 422)


def test_list_cases_is_stable_under_hostile_query_params(analyst):
    """RNF-01: parámetros desconocidos o hostiles en el listado no dan 500 ni amplían la visibilidad."""
    for params in (
        {"user": "x' OR '1'='1"},
        {"owner": analyst.id},
        {"all": "true"},
        {"limit": "-1"},
        {"limit": "x"},
    ):
        r = analyst.api.get("/api/cases", params=params)
        assert r.status_code in (200, 422)
        no_server_error(r)


def test_patch_enforces_same_validations_and_is_atomic(analyst, make_case):
    """F0-08: PATCH valida igual que el alta y, si falla, no cambia nada."""
    c = make_case(analyst, legal_basis="public_interest")
    path = f"/api/cases/{c['id']}"
    bad = [
        {"legal_basis": LI},
        {"legal_basis": "vibes"},
        {"legal_basis": None},
        {"purpose": "corta"},
        {"retention_until": iso(0)},
        {"retention_until": iso(-5)},
        {"retention_until": "2099-13-01"},
        {"name": ""},
        {"name": "n" * 201},
        {"tags": ["t"] * 21},
        {"review_date": "ayer"},
        {"legal_basis": LI, "balancing_text": "x" * 49},
        {"name": "ok-cambiado", "purpose": "corta"},
    ]
    for body in bad:
        r = analyst.api.patch(path, json=body)
        assert r.status_code == 422, (body, r.status_code)
    after = analyst.api.get(path).json()
    assert after == c, "un PATCH rechazado modificó el caso"
    ok = analyst.api.patch(path, json={"legal_basis": LI, "balancing_text": "b" * 50})
    assert ok.status_code == 200 and ok.json()["legal_basis"] == LI


def test_patch_cannot_make_li_case_lose_balancing_text(analyst, make_case):
    """F0-08: en un caso de interés legítimo no se puede vaciar ni acortar la ponderación."""
    c = make_case(analyst, legal_basis=LI, balancing_text="b" * 60)
    path = f"/api/cases/{c['id']}"
    for t in (None, "", "corta"):
        assert analyst.api.patch(path, json={"balancing_text": t}).status_code == 422, t
    assert analyst.api.get(path).json()["balancing_text"] == "b" * 60


def test_patch_empty_and_mass_assignment(analyst, analyst2, make_case):
    """F0-08: PATCH vacío no da 500; id/created_by/my_role no se pueden reasignar."""
    c = make_case(analyst)
    path = f"/api/cases/{c['id']}"
    r = analyst.api.patch(path, json={})
    assert r.status_code in (200, 422)
    analyst.api.patch(
        path,
        json={
            "created_by": analyst2.id,
            "id": "11111111-1111-1111-1111-111111111111",
            "my_role": "viewer",
        },
    )
    got = analyst.api.get(path).json()
    assert got["id"] == c["id"] and got["created_by"] == analyst.id and got["my_role"] == "owner"


CONFIRMS = {
    "vacio": lambda n: "",
    "espacio": lambda n: " ",
    "otro": lambda n: "OTRO",
    "minusculas": lambda n: n.lower(),
    "mayusculas": lambda n: n.upper(),
    "espacio_inicial": lambda n: " " + n,
    "espacio_final": lambda n: n + " ",
    "salto_final": lambda n: n + "\n",
    "truncado": lambda n: n[:-1],
    "ampliado": lambda n: n + "x",
    "comodin": lambda n: "*",
    "porcentaje": lambda n: "%",
    "nulo": lambda n: n + "\u0000",
    "prefijo": lambda n: n[:5],
}


@pytest.mark.parametrize("fn", CONFIRMS.values(), ids=CONFIRMS.keys())
def test_delete_confirm_mismatch_400(analyst, make_case, fn):
    """F0-09: borrar con confirm vacío, otra capitalización, espacios o parcial da 400 confirm_mismatch y no borra."""
    c = make_case(analyst, name=rand_name("Caso"))
    value = fn(c["name"])
    r = analyst.api.delete(f"/api/cases/{c['id']}", params={"confirm": value})
    assert r.status_code in (400, 422), (repr(value), r.status_code)
    if r.status_code == 400:
        assert r.json()["detail"] == "confirm_mismatch"
    assert analyst.api.get(f"/api/cases/{c['id']}").status_code == 200


def test_delete_confirm_missing_param(analyst, make_case):
    """F0-09: sin parámetro confirm no se borra."""
    c = make_case(analyst)
    r = analyst.api.delete(f"/api/cases/{c['id']}")
    assert r.status_code in (400, 422)
    assert analyst.api.get(f"/api/cases/{c['id']}").status_code == 200


def test_delete_confirm_repeated_params_not_ambiguous(analyst, make_case):
    """F0-09: con confirm repetido (uno correcto y otro no) no se borra por ambigüedad."""
    c = make_case(analyst)
    r = client().request(
        "DELETE",
        f"/api/cases/{c['id']}",
        params=[("confirm", "zzz"), ("confirm", c["name"])],
        headers={**CSRF, "Cookie": f"rastro_session={analyst.api.cookie}"},
    )
    exists = analyst.api.get(f"/api/cases/{c['id']}").status_code
    assert r.status_code in (204, 400, 422)
    assert (r.status_code == 204) == (exists == 404)


def test_delete_with_exact_name_even_with_special_chars(analyst, make_case):
    """F0-09: confirm exacto (con espacios internos, símbolos, unicode y &=?#) borra; el caso desaparece con sus grafos."""
    name = "Caso ñ & = ? # + % 日本 «x»"
    c = make_case(analyst, name=name)
    gid = analyst.api.get(f"/api/cases/{c['id']}/graphs").json()[0]["id"]
    r = analyst.api.delete(f"/api/cases/{c['id']}", params={"confirm": name})
    assert r.status_code == 204, r.text
    assert analyst.api.get(f"/api/cases/{c['id']}").status_code == 404
    assert analyst.api.get(f"/api/cases/{c['id']}/graphs").status_code == 404
    assert analyst.api.patch(f"/api/graphs/{gid}", json={"name": "zombi"}).status_code == 404
    assert all(x["id"] != c["id"] for x in analyst.api.get("/api/cases").json())
    assert analyst.api.delete(f"/api/cases/{c['id']}", params={"confirm": name}).status_code == 404


def test_delete_confirm_uses_current_name_after_rename(analyst, make_case):
    """F0-09: tras renombrar, el nombre antiguo ya no sirve de confirmación."""
    c = make_case(analyst)
    new = rand_name("nuevo")
    assert analyst.api.patch(f"/api/cases/{c['id']}", json={"name": new}).status_code == 200
    r = analyst.api.delete(f"/api/cases/{c['id']}", params={"confirm": c["name"]})
    assert r.status_code == 400
    assert analyst.api.delete(f"/api/cases/{c['id']}", params={"confirm": new}).status_code == 204
