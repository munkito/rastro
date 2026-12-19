"""F3b-01: límites, tipos estrictos, tamaño y profundidad del cuerpo de PUT .../prefs."""

import json

import pytest
from f3b_helpers import CANARY, flt, get_prefs, nested, no_echo, put_prefs, raw_put, view
from helpers import add_member, no_server_error


@pytest.fixture
def me(make_user, gcase, analyst):
    u = make_user("analyst")
    add_member(analyst.api, gcase["id"], u.id, "editor")
    return u


def ok(me, g, body):
    r = put_prefs(me.api, g.gid, body)
    assert r.status_code == 200, f"{r.status_code}: {r.text[:300]}"
    return r


def bad(me, g, body, status=422):
    r = put_prefs(me.api, g.gid, body)
    assert r.status_code == status, f"{r.status_code}: {r.text[:300]}"
    no_server_error(r)
    return r


def untouched(me, g):
    """Una escritura rechazada no cambia nada."""
    assert get_prefs(me.api, g.gid).json() == {"data": {}, "updated_at": None}


# ---- recuentos -------------------------------------------------------------------------------


def test_filters_count_50_ok_51_422(g, me):
    """F3b-01: hasta 50 filtros; 51, 422 y no se guarda nada."""
    ok(me, g, {"filters": [flt(f"f{i}") for i in range(50)]})
    assert len(get_prefs(me.api, g.gid).json()["data"]["filters"]) == 50
    bad(me, g, {"filters": [flt(f"f{i}") for i in range(51)]})
    assert len(get_prefs(me.api, g.gid).json()["data"]["filters"]) == 50


def test_views_count_20_ok_21_422(g, me):
    """F3b-01: hasta 20 vistas; 21, 422."""
    ok(me, g, {"views": [view(f"v{i}") for i in range(20)]})
    bad(me, g, {"views": [view(f"v{i}") for i in range(21)]})
    assert len(get_prefs(me.api, g.gid).json()["data"]["views"]) == 20


@pytest.mark.parametrize("field,mk", [("filters", flt), ("views", view)])
@pytest.mark.parametrize("n,status", [(0, 422), (1, 200), (80, 200), (81, 422)])
def test_name_length(g, me, field, mk, n, status):
    """F3b-01: `name` de 1 a 80 caracteres (filtros y vistas)."""
    r = put_prefs(me.api, g.gid, {field: [mk("x" * n)]})
    assert r.status_code == status, r.text[:300]


def test_name_length_counts_characters_not_bytes(g, me):
    """F3b-01: 80 caracteres multibyte (240+ bytes) valen; 81, no."""
    ok(me, g, {"filters": [flt("ñ" * 80)]})
    bad(me, g, {"filters": [flt("ñ" * 81)]})
    ok(me, g, {"filters": [flt("😀" * 80)]})


def test_name_missing_or_wrong_type(g, me):
    """F3b-01: `name` ausente, nulo, número o lista: 422."""
    for v in (None, 5, ["a"], {"a": 1}, True):
        bad(me, g, {"filters": [{"name": v, "filter": {}}]})
        bad(me, g, {"views": [view(name=v)]})
    bad(me, g, {"filters": [{"filter": {}}]})
    bad(me, g, {"views": [{"property": "x", "scale": "log"}]})


@pytest.mark.parametrize("n,status", [(100, 200), (101, 422)])
def test_view_property_length(g, me, n, status):
    """F3b-01: `property` de una vista, hasta 100."""
    r = put_prefs(me.api, g.gid, {"views": [view(property="p" * n)]})
    assert r.status_code == status, r.text[:300]


@pytest.mark.parametrize("scale", ["linear", "log"])
def test_view_scale_valid(g, me, scale):
    """F3b-01: `scale` linear o log."""
    ok(me, g, {"views": [view(scale=scale)]})


@pytest.mark.parametrize("scale", ["LOG", "Linear", "sqrt", "", None, 1, ["log"], " log"])
def test_view_scale_invalid(g, me, scale):
    """F3b-01: cualquier otro `scale`, 422."""
    bad(me, g, {"views": [view(scale=scale)]})


@pytest.mark.parametrize("field", ["size", "color"])
@pytest.mark.parametrize("v", ["true", "yes", 1, 0, [], {}, "false"])
def test_view_booleans_strict(g, me, field, v):
    """F3b-01: `size`/`color` solo booleanos de verdad (esquema estricto)."""
    bad(me, g, {"views": [view(**{field: v})]})


KINDS = [
    "degree_in",
    "degree_out",
    "degree",
    "weight",
    "pagerank",
    "betweenness",
    "community",
    "view",
]


@pytest.mark.parametrize("kind", KINDS)
def test_viewlet_kinds_valid(g, me, kind):
    """F3b-01: los ocho `viewlet.kind` del contrato."""
    ok(me, g, {"viewlet": {"kind": kind, "view": None}})


@pytest.mark.parametrize("kind", ["Degree", "pagerank ", "closeness", "", None, 3, ["degree"]])
def test_viewlet_kind_invalid(g, me, kind):
    """F3b-01: `kind` fuera de la lista, 422."""
    bad(me, g, {"viewlet": {"kind": kind, "view": None}})


def test_viewlet_extra_fields(g, me):
    """F3b-01: campos extra en `viewlet`, 422."""
    bad(me, g, {"viewlet": {"kind": "degree", "view": None, "x": 1}})


# ---- colecciones ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "t,status", [(4, 422), (5, 200), (500, 200), (501, 422), (0, 422), (-1, 422)]
)
def test_threshold_bounds(g, me, t, status):
    """F3b-01: `threshold` de 5 a 500."""
    r = put_prefs(me.api, g.gid, {"collections": {"threshold": t}})
    assert r.status_code == status, r.text[:300]


@pytest.mark.parametrize("t", ["25", 25.5, True, False, [25], {"a": 1}, 2**70, 1e308])
def test_threshold_wrong_types(g, me, t):
    """F3b-01: tipos estrictos; `"25"`, flotantes con decimales, booleanos y enormes, 422."""
    bad(me, g, {"collections": {"threshold": t}})


def test_threshold_float_integral_is_not_a_string(g, me):
    """F3b-01: `25.0` no es lo mismo que `"25"`: no debe dar 500 (200 o 422)."""
    r = put_prefs(me.api, g.gid, {"collections": {"threshold": 25.0}})
    no_server_error(r)


def test_ungrouped_count_1000_ok_1001_422(g, me):
    """F3b-01: hasta 1.000 firmas; 1.001, 422."""
    ok(me, g, {"collections": {"ungrouped": [f"s{i}" for i in range(1000)]}})
    bad(me, g, {"collections": {"ungrouped": [f"s{i}" for i in range(1001)]}})
    assert len(get_prefs(me.api, g.gid).json()["data"]["collections"]["ungrouped"]) == 1000


@pytest.mark.parametrize("n,status", [(200, 200), (201, 422)])
def test_ungrouped_item_length(g, me, n, status):
    """F3b-01: cada firma de hasta 200 caracteres."""
    r = put_prefs(me.api, g.gid, {"collections": {"ungrouped": ["u" * n]}})
    assert r.status_code == status, r.text[:300]


@pytest.mark.parametrize("item", [1, None, True, ["a"], {"a": 1}, 1.5])
def test_ungrouped_item_types(g, me, item):
    """F3b-01: las firmas son textos; el resto, 422."""
    bad(me, g, {"collections": {"ungrouped": [item]}})


def test_collections_extra_field(g, me):
    """F3b-01: campos extra dentro de `collections`, 422."""
    bad(me, g, {"collections": {"threshold": 10, "evil": 1}})


# ---- campos extra y tipos de nivel superior ------------------------------------------------


def test_extra_top_level_422_no_echo(g, me):
    """F3b-01: campo extra en la raíz, 422 sin eco de la clave ni del valor."""
    r = bad(me, g, {f"x_{CANARY}": CANARY})
    no_echo(r)
    untouched(me, g)


@pytest.mark.parametrize(
    "body",
    [
        {"filters": [{"name": "a", "filter": {}, "extra": CANARY}]},
        {"views": [view(extra=CANARY)]},
        {"viewlet": {"kind": "degree", "view": None, "extra": CANARY}},
        {"collections": {"extra": CANARY}},
    ],
)
def test_extra_nested_422_no_echo(g, me, body):
    """F3b-01: campos extra anidados, 422 sin eco."""
    no_echo(bad(me, g, body))


def test_wrong_value_not_echoed(g, me):
    """F3b-01: un valor inválido (texto largo con marca) no vuelve en el 422."""
    no_echo(bad(me, g, {"views": [view(scale=CANARY + "x" * 300)]}))
    no_echo(bad(me, g, {"collections": {"threshold": CANARY}}))


@pytest.mark.parametrize("body", [[], None, "texto", 5, True, [{"filters": []}]])
def test_root_must_be_object(g, me, body):
    """F3b-01: la raíz tiene que ser un objeto."""
    bad(me, g, body)


@pytest.mark.parametrize("field", ["filters", "views"])
@pytest.mark.parametrize("v", [None, {}, "x", 5, [None], [1], ["x"], [[]]])
def test_list_fields_wrong_types(g, me, field, v):
    """F3b-01: `filters`/`views` son listas de objetos."""
    bad(me, g, {field: v})


@pytest.mark.parametrize("field", ["viewlet", "collections"])
@pytest.mark.parametrize("v", [[], "x", 5, True])
def test_object_fields_wrong_types(g, me, field, v):
    """F3b-01: `viewlet`/`collections` son objetos."""
    bad(me, g, {field: v})


@pytest.mark.parametrize("raw", [b"", b"{", b"{'a':1}", b'{"filters":[}', b"\xff\xfe\x00", b"NaN"])
def test_malformed_json(g, me, raw):
    """RNF-01: JSON roto, vacío o no UTF-8, 422 (o 400), nunca 500."""
    r = raw_put(me.api, g.gid, raw)
    assert r.status_code in (400, 422), r.text[:300]
    no_server_error(r)


@pytest.mark.parametrize(
    "raw", [b'{"collections":{"threshold":NaN}}', b'{"collections":{"threshold":Infinity}}']
)
def test_nan_infinity_literals(g, me, raw):
    """RNF-01: NaN/Infinity no son JSON válido ni un umbral: nunca 200 ni 500."""
    r = raw_put(me.api, g.gid, raw)
    assert r.status_code in (400, 422), r.text[:300]


def test_wrong_content_type(g, me):
    """RNF-01: `text/plain` con JSON válido no debe dar 500."""
    r = raw_put(me.api, g.gid, json.dumps({"filters": []}), ctype="text/plain")
    no_server_error(r)
    assert r.status_code in (200, 400, 415, 422)


def test_duplicate_keys_last_wins_or_422(g, me):
    """RNF-01: claves repetidas en el JSON no rompen nada."""
    r = raw_put(me.api, g.gid, b'{"collections":{"threshold":10,"threshold":9999}}')
    no_server_error(r)


# ---- tamaño y profundidad -----------------------------------------------------------------


def _ungrouped(n_items, size=200):
    return {"collections": {"ungrouped": [f"{i:06d}".ljust(size, "u") for i in range(n_items)]}}


def test_under_64kib_ok(g, me):
    """F3b-01: un cuerpo de ~58 KiB válido se guarda."""
    body = _ungrouped(290)
    assert 50_000 < len(json.dumps(body)) < 64 * 1024
    ok(me, g, body)


def test_over_64kib_413(g, me):
    """F3b-01: más de 64 KiB serializado (con Content-Length < 128 KiB): 413 `body_too_large`."""
    body = _ungrouped(400)
    n = len(json.dumps(body))
    assert 64 * 1024 < n < 128 * 1024, n
    r = bad(me, g, body, status=413)
    assert "body_too_large" in r.text
    untouched(me, g)


def test_over_64kib_413_via_free_form_filter(g, me):
    """F3b-01: el tamaño cuenta también en el `filter` libre; 413 o 422, nunca 200 ni 500."""
    body = {"filters": [{"name": "grande", "filter": {"k": "A" * 70_000}}]}
    r = put_prefs(me.api, g.gid, body)
    assert r.status_code in (413, 422), r.status_code
    untouched(me, g)


def test_content_length_over_128kib_413(g, me):
    """F3b-01: Content-Length > 128 KiB: 413 `body_too_large` sin leerlo entero."""
    raw = json.dumps(_ungrouped(1000)).encode()
    assert len(raw) > 128 * 1024
    r = raw_put(me.api, g.gid, raw)
    assert r.status_code == 413, r.text[:300]
    assert "body_too_large" in r.text
    untouched(me, g)


def test_huge_body_413(g, me):
    """F3b-01/RNF-01: 6 MiB de basura, 413 (o cierre), nunca 500."""
    r = raw_put(me.api, g.gid, b'{"a":"' + b"A" * (6 * 1024 * 1024) + b'"}')
    assert r.status_code == 413, r.text[:300]


def test_oversize_checked_before_validation_and_no_echo(g, me):
    """F3b-01: un cuerpo enorme con campos extra da 413 sin eco."""
    r = raw_put(me.api, g.gid, json.dumps({CANARY: "A" * 200_000}).encode())
    assert r.status_code == 413
    no_echo(r)


def test_413_for_outsider_still_404(g, make_user):
    """F3b-01: un no miembro con cuerpo enorme recibe 404 o 413, nunca 200; sin datos guardados."""
    u = make_user("analyst")
    r = raw_put(u.api, g.gid, b'{"a":"' + b"A" * 300_000 + b'"}')
    assert r.status_code in (404, 413), r.status_code


def test_depth_over_32_is_422_json_too_deep(g, me):
    """F3b-01: más de 32 niveles, 422 `json_too_deep`, sin eco."""
    raw = ('{"filters":[{"name":"a","filter":' + nested(40, CANARY) + "}]}").encode()
    r = raw_put(me.api, g.gid, raw)
    assert r.status_code == 422, r.text[:300]
    assert "json_too_deep" in r.text
    no_echo(r)
    untouched(me, g)


def test_depth_in_unknown_key_also_422(g, me):
    """F3b-01: la profundidad se mira antes de validar el esquema (clave desconocida)."""
    r = raw_put(me.api, g.gid, ('{"x":' + nested(40) + "}").encode())
    assert r.status_code == 422, r.text[:300]


def test_depth_with_arrays(g, me):
    """F3b-01: anidar listas cuenta igual: 60 niveles, 422."""
    r = raw_put(me.api, g.gid, ('{"filters":' + "[" * 60 + "]" * 60 + "}").encode())
    assert r.status_code == 422, r.text[:300]


def test_extreme_depth_does_not_crash(g, me):
    """RNF-01: 20.000 niveles (recursión del parser) no tumban el servidor."""
    raw = ('{"x":' + "[" * 20000 + "]" * 20000 + "}").encode()
    r = raw_put(me.api, g.gid, raw)
    assert r.status_code in (413, 422), r.status_code
    assert get_prefs(me.api, g.gid).status_code == 200


def test_moderate_depth_ok(g, me):
    """F3b-01: un `filter` anidado a 10 niveles se guarda."""
    f = {"name": "d", "filter": json.loads(nested(10))}
    ok(me, g, {"filters": [f]})
