"""F4b-03/F4b-05/F4b-06: tope de 2.000 entidades, validación de campos, PNG, cuerpo máximo y cupo por usuario."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from graph_helpers import G, delete
from report_helpers import (
    SLOW,
    MiB,
    err_code,
    err_info,
    get_file,
    get_report,
    member,
    post_report,
    rand_uuid,
    request_ok,
    seed,
    settle,
    sha,
    wait_report,
)


def sel(ids, **over):
    return {"format": "core.pdf", "scope": "selection", "entity_ids": list(ids), **over}


# --- F4b-05: tope de 2.000 entidades ---


def test_graph_with_2001_entities_is_422_too_many(big, u):
    """F4b-05: un grafo de 2.001 entidades da 422 too_many_entities con info {entities, max}."""
    for body in ({"format": "core.pdf"}, {"format": "core.pdf", "scope": "graph"}):
        r = post_report(u.api, big["big"].gid, body)
        assert r.status_code == 422 and err_code(r) == "too_many_entities", r.text
        assert err_info(r) == {"entities": 2001, "max": 2000}


def test_selection_of_2001_ids_is_422_too_many(big, u):
    """F4b-05: una selección de 2.001 ids da 422 too_many_entities."""
    r = post_report(u.api, big["big"].gid, sel(big["ids"]))
    assert r.status_code == 422 and err_code(r) == "too_many_entities", r.text
    assert err_info(r)["max"] == 2000 and err_info(r)["entities"] == 2001


def test_too_many_does_not_hold_the_user_slot(big, u):
    """F4b-05: un 422 por tope no deja al usuario «con un informe en marcha»."""
    post_report(u.api, big["big"].gid)
    r = post_report(u.api, big["big"].gid, sel(big["ids"][:3]))
    assert r.status_code == 202, r.text
    wait_report(u.api, r.json()["id"])


def test_selection_far_over_cap_with_unknown_ids_is_422_not_5xx(big, u):
    """F4b-05: 5.000 ids inventados: 422 (tope o ids desconocidos), nunca 5xx."""
    r = post_report(u.api, big["big"].gid, sel([rand_uuid() for _ in range(5000)]))
    assert r.status_code == 422, r.text


def test_selection_of_exactly_2000_is_accepted_and_downloadable(big, u):
    """F4b-05: 2.000 entidades exactas se aceptan, acaban en `done` y el SHA-256 de la cabecera cuadra."""
    r = post_report(u.api, big["big"].gid, sel(big["ids"][:2000]))
    assert r.status_code == 202 and r.json()["entities"] == 2000, r.text
    rep = wait_report(u.api, r.json()["id"], SLOW)
    assert rep["status"] == "done" and rep["entities"] == 2000, rep
    f = get_file(u.api, rep["id"])
    assert f.status_code == 200 and f.headers["x-rastro-sha256"] == sha(f.content)
    assert len(f.content) == rep["size"]


def test_selection_2000_plus_duplicate_is_not_5xx(big, u):
    """F4b-05: 2.000 ids distintos más uno repetido: se cuentan entidades distintas o 422, nunca 5xx."""
    r = post_report(u.api, big["big"].gid, sel(big["ids"][:2000] + [big["ids"][0]]))
    assert r.status_code in (202, 422), r.text
    rep = settle(u.api, r, SLOW)
    if rep:
        assert rep["entities"] == 2000


# --- ids de la selección ---


def test_unknown_entity_ids_is_422_unknown_entities(small, u):
    """F4b-05: un id que no existe da 422 unknown_entities (solo, o mezclado con válidos)."""
    g, ids = small
    for entity_ids in ([rand_uuid()], [ids[0], rand_uuid()]):
        r = post_report(u.api, g.gid, sel(entity_ids))
        assert r.status_code == 422 and err_code(r) == "unknown_entities", r.text


def test_entity_of_other_graph_same_case_is_unknown(big, small, u):
    """F4b-05: una entidad de otro grafo del mismo caso no es del grafo: unknown_entities."""
    g, _ = small
    r = post_report(u.api, g.gid, sel([big["ids"][0]]))
    assert r.status_code == 422 and err_code(r) == "unknown_entities", r.text


def test_entity_of_foreign_case_is_unknown_without_leak(small, u, make_user, make_case):
    """F4b-05: el id de una entidad de un caso ajeno da lo mismo que un id inventado."""
    g, _ = small
    other = make_user("analyst")
    c = make_case(other)
    og = other.api.post(f"/api/cases/{c['id']}/graphs", json={"name": "ajeno"}).json()
    foreign = seed(G(other.api, c["id"], og["id"]), 1)[0]
    r1 = post_report(u.api, g.gid, sel([foreign]))
    r2 = post_report(u.api, g.gid, sel([rand_uuid()]))
    assert r1.status_code == r2.status_code == 422
    assert r1.json() == r2.json()


def test_deleted_entity_is_unknown(big, u):
    """F4b-05: una entidad borrada ya no vale en la selección."""
    g = big["small"]
    ids = seed(g, 2)
    g.ok([delete(entity_ids=[ids[0]])])
    r = post_report(u.api, g.gid, sel(ids))
    assert r.status_code == 422 and err_code(r) == "unknown_entities", r.text
    g.ok([delete(entity_ids=[ids[1]])])


def test_duplicated_ids_not_5xx(small, u):
    """F4b-05: ids repetidos: se deduplican (entidades = 1) o 422; nunca 5xx."""
    g, ids = small
    r = post_report(u.api, g.gid, sel([ids[0]] * 5))
    assert r.status_code in (202, 422), r.text
    rep = settle(u.api, r)
    if rep:
        assert rep["entities"] == 1 and rep["status"] == "done"


def test_empty_selection_is_422_empty_selection(small, u):
    """F4b-05: `selection` con lista vacía o sin `entity_ids`: 422 (empty_selection para la vacía)."""
    g, _ = small
    r = post_report(u.api, g.gid, sel([]))
    assert r.status_code == 422 and err_code(r) == "empty_selection", r.text
    for body in (
        {"format": "core.pdf", "scope": "selection"},
        {"format": "core.pdf", "scope": "selection", "entity_ids": None},
    ):
        r = post_report(u.api, g.gid, body)
        assert r.status_code == 422, (body, r.text)


def test_selection_ids_only_apply_with_selection_scope(small, u):
    """F4b-05: `entity_ids` con scope=graph no rompe nada (se ignoran o 422)."""
    g, ids = small
    r = post_report(u.api, g.gid, {"format": "core.pdf", "scope": "graph", "entity_ids": ids[:1]})
    assert r.status_code in (202, 422), r.text
    rep = settle(u.api, r)
    if rep:
        assert rep["status"] == "done" and rep["entities"] in (1, 3)


def test_empty_graph_report_is_not_5xx(big, u):
    """F4b-04: un grafo sin entidades: 422 claro o informe vacío válido, nunca 5xx."""
    r = u.api.post(f"/api/cases/{big['case']['id']}/graphs", json={"name": "vacio"})
    gid = r.json()["id"]
    r = post_report(u.api, gid)
    assert r.status_code in (202, 422), r.text
    settle(u.api, r)


# --- validación de campos ---

BAD_TYPES = [
    ("format", 1),
    ("format", True),
    ("format", ["core.pdf"]),
    ("format", {"a": 1}),
    ("scope", "everything"),
    ("scope", "GRAPH"),
    ("scope", 1),
    ("scope", ["graph"]),
    ("lang", "fr"),
    ("lang", "ES"),
    ("lang", 1),
    ("lang", ["es"]),
    ("classification", "secret"),
    ("classification", "Confidential"),
    ("classification", 2),
    ("classification", {}),
    ("image_png", 1),
    ("image_png", True),
    ("image_png", ["x"]),
    ("image_png", {"a": 1}),
    ("entity_ids", "abc"),
    ("entity_ids", 5),
    ("entity_ids", {"a": 1}),
]


@pytest.mark.parametrize(("field", "value"), BAD_TYPES)
def test_wrong_types_are_422(small, u, field, value):
    """F4b-05: un campo con tipo o valor fuera del contrato da 422 (sin crear informe)."""
    g, ids = small
    body = {"format": "core.pdf", "scope": "selection", "entity_ids": ids[:1]}
    body[field] = value
    r = post_report(u.api, g.gid, body)
    assert r.status_code == 422, r.text
    assert "Traceback" not in r.text


@pytest.mark.parametrize("value", [1, None, [1], [None], ["no-uuid"], [[]], [{}], [True], [""]])
def test_bad_entity_id_items(small, u, value):
    """F4b-05: elementos de `entity_ids` que no son UUID: 422, nunca 5xx."""
    g, _ = small
    r = post_report(u.api, g.gid, sel(value if isinstance(value, list) else [value]))
    assert r.status_code == 422, r.text


@pytest.mark.parametrize("field", ["lang", "classification", "scope"])
def test_null_optional_fields_are_not_5xx(small, u, field):
    """F4b-05: `null` en un campo con valor por defecto: 422 o se toma el valor por defecto."""
    g, _ = small
    r = post_report(u.api, g.gid, {"format": "core.pdf", field: None})
    assert r.status_code in (202, 422), r.text
    settle(u.api, r)


def test_extra_fields_not_5xx_nor_echoed(small, u):
    """F4b-05: un campo de más se rechaza (422) o se ignora, sin eco ni 5xx."""
    g, _ = small
    r = post_report(u.api, g.gid, {"format": "core.pdf", "admin": True, "sql": "'; drop--"})
    assert r.status_code in (202, 422), r.text
    assert "drop--" not in r.text or r.status_code == 422
    settle(u.api, r)


@pytest.mark.parametrize("raw", [b"", b"{", b"null", b"[]", b'"x"', b"123", b"\xff\xfe"])
def test_malformed_bodies_are_422(small, u, raw):
    """F4b-05: cuerpo vacío, JSON roto o que no es un objeto: 422 (nunca 5xx)."""
    g, _ = small
    r = u.api.post(
        f"/api/graphs/{g.gid}/reports", content=raw, headers={"Content-Type": "application/json"}
    )
    assert r.status_code == 422, r.text


def test_missing_format_is_422(small, u):
    """F4b-05: `format` es obligatorio."""
    g, _ = small
    assert post_report(u.api, g.gid, {}).status_code == 422
    assert post_report(u.api, g.gid, {"scope": "graph"}).status_code == 422


def test_docx_english_none_classification_ok(small, u):
    """F4b-04: core.docx, inglés y clasificación `none` se aceptan y terminan."""
    g, _ = small
    rep = request_ok(u.api, g.gid, {"format": "core.docx", "lang": "en", "classification": "none"})
    assert rep["format"] == "core.docx" and rep["lang"] == "en"
    assert rep["classification"] == "none"


@pytest.mark.parametrize("lang", ["es", "en"])
@pytest.mark.parametrize("cls", ["none", "internal", "confidential"])
def test_all_lang_classification_pairs(small, u, lang, cls):
    """F4b-04: los 6 pares idioma/clasificación del contrato terminan en `done`."""
    g, _ = small
    rep = request_ok(u.api, g.gid, {"format": "core.pdf", "lang": lang, "classification": cls})
    assert rep["lang"] == lang and rep["classification"] == cls


# --- F4b-05: cuerpo máximo de 28 MiB ---


def test_body_over_28_mib_is_413(small, u):
    """F4b-05: un cuerpo de 29 MiB da 413 body_too_large y la API sigue viva."""
    g, _ = small
    body = b'{"format":"core.pdf","image_png":"' + b"A" * (29 * MiB) + b'"}'
    r = u.api.post(
        f"/api/graphs/{g.gid}/reports", content=body, headers={"Content-Type": "application/json"}
    )
    assert r.status_code == 413 and err_code(r) == "body_too_large", r.text[:200]
    assert get_report(u.api, rand_uuid()).status_code == 404


def test_chunked_body_over_28_mib_is_413(small, u):
    """F4b-05: cuerpo chunked (sin Content-Length) de 32 MiB: 413, cortado al leer."""
    g, _ = small

    def gen():
        yield b'{"format":"core.pdf","image_png":"'
        for _ in range(32):
            yield b"A" * MiB
        yield b'"}'

    r = u.api.post(
        f"/api/graphs/{g.gid}/reports", content=gen(), headers={"Content-Type": "application/json"}
    )
    assert r.status_code == 413, r.text[:200]


def test_body_just_under_28_mib_is_a_normal_422_not_413(small, u):
    """F4b-05: un cuerpo justo por debajo de 28 MiB llega a validarse (bad_image), no se corta con 413."""
    g, _ = small
    pad = 28 * MiB - 200
    body = b'{"format":"core.pdf","image_png":"' + b"A" * pad + b'"}'
    r = u.api.post(
        f"/api/graphs/{g.gid}/reports", content=body, headers={"Content-Type": "application/json"}
    )
    assert r.status_code == 422 and err_code(r) == "bad_image", r.text[:200]


# --- F4b-05: una generación a la vez por usuario ---


def test_second_request_while_running_is_409_report_running(big, u):
    """F4b-05: con un informe en marcha, el siguiente del mismo usuario da 409 con `info` = id del primero."""
    r1 = post_report(u.api, big["big"].gid, sel(big["ids"][:2000]))
    assert r1.status_code == 202, r1.text
    r2 = post_report(u.api, big["big"].gid, sel(big["ids"][:2000]))
    if r2.status_code == 202:
        pytest.skip("el primer informe terminó antes del segundo")
    assert r2.status_code == 409 and err_code(r2) == "report_running", r2.text
    assert err_info(r2) == r1.json()["id"]
    wait_report(u.api, r1.json()["id"], SLOW)


def test_running_report_blocks_other_graphs_of_same_user(big, small, u):
    """F4b-05: el cupo es por usuario, no por grafo: otro grafo también da 409."""
    g, _ = small
    r1 = post_report(u.api, big["big"].gid, sel(big["ids"][:2000]))
    assert r1.status_code == 202, r1.text
    r2 = post_report(u.api, g.gid)
    if r2.status_code == 202:
        pytest.skip("el primer informe terminó antes del segundo")
    assert r2.status_code == 409 and err_code(r2) == "report_running", r2.text
    wait_report(u.api, r1.json()["id"], SLOW)


def test_other_user_is_not_blocked(big, analyst, make_user, u):
    """F4b-05: el cupo no se comparte entre usuarios."""
    v = member(make_user, analyst, big["case"]["id"])
    r1 = post_report(u.api, big["big"].gid, sel(big["ids"][:2000]))
    r2 = post_report(v.api, big["big"].gid, sel(big["ids"][:5]))
    assert r1.status_code == 202 and r2.status_code == 202, (r1.text, r2.text)
    wait_report(v.api, r2.json()["id"], SLOW)
    wait_report(u.api, r1.json()["id"], SLOW)


def test_concurrent_posts_same_user_only_one_202(big, u):
    """F4b-05: 8 POST simultáneos del mismo usuario: un solo 202 y el resto 409 report_running."""
    body = sel(big["ids"][:2000])
    with ThreadPoolExecutor(8) as ex:
        rs = list(ex.map(lambda _: post_report(u.api, big["big"].gid, body), range(8)))
    codes = sorted(r.status_code for r in rs)
    ok = [r for r in rs if r.status_code == 202]
    assert len(ok) == 1, codes
    others = [r for r in rs if r.status_code != 202]
    assert all(r.status_code == 409 and err_code(r) == "report_running" for r in others), codes
    assert all(err_info(r) == ok[0].json()["id"] for r in others)
    wait_report(u.api, ok[0].json()["id"], SLOW)


def test_slot_is_freed_after_download_and_after_done(big, u):
    """F4b-05: terminado el informe, el mismo usuario pide otro sin esperar a descargar."""
    rep = request_ok(u.api, big["big"].gid, sel(big["ids"][:3]))
    r = post_report(u.api, big["big"].gid, sel(big["ids"][:3]))
    assert r.status_code == 202, r.text
    wait_report(u.api, r.json()["id"])
    assert get_file(u.api, rep["id"]).status_code == 200  # el primero sigue disponible
