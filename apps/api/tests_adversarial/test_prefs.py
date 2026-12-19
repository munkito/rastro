"""F3b-01: preferencias por grafo y usuario (acceso, aislamiento, roles, sustitución, carreras)."""

from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from f3b_helpers import flt, get_prefs, prefs_path, put_prefs, raw_put, view
from graph_helpers import NIL, ent, uuid7
from helpers import Api, add_member, audit_entries, no_server_error


@pytest.fixture
def member(make_user, gcase, analyst):
    """Usuario nuevo, editor del caso (sin prefs previas)."""
    u = make_user("analyst")
    add_member(analyst.api, gcase["id"], u.id, "editor")
    return u


@pytest.fixture
def outsider(make_user):
    return make_user("analyst")


def _body(i):
    return {
        "filters": [flt(f"w{i}")],
        "views": [view(f"w{i}")],
        "collections": {"threshold": 5 + i},
    }


# ---- acceso -------------------------------------------------------------------------------


def test_requires_session(g):
    """F3b-01: sin sesión, 401 en GET y PUT."""
    anon = Api(None)
    assert get_prefs(anon, g.gid).status_code == 401
    assert put_prefs(anon, g.gid, {}).status_code == 401


def test_put_requires_csrf_header(g):
    """F3b-01 / F3b.md: PUT sin X-Rastro-CSRF: 403."""
    r = put_prefs(g.api, g.gid, {}, csrf=False)
    assert r.status_code == 403, r.text


def test_empty_get_shape(g, member):
    """F3b-01: sin nada guardado, `{"data": {}, "updated_at": null}`."""
    r = get_prefs(member.api, g.gid)
    assert r.status_code == 200, r.text
    assert r.json() == {"data": {}, "updated_at": None}


@pytest.mark.parametrize("method", ["post", "patch", "delete"])
def test_other_methods_not_allowed(g, method):
    """F3b-01: solo GET y PUT; el resto, 405 (y no borran nada)."""
    put_prefs(g.api, g.gid, {"filters": [flt()]})
    r = getattr(g.api, method)(prefs_path(g.gid))
    assert r.status_code == 405, r.text
    assert get_prefs(g.api, g.gid).json()["data"]["filters"][0]["name"] == "Solo IPs"


def test_outsider_404_on_get_and_put(g, outsider):
    """F3b-01: IDOR, quien no es miembro recibe 404 (nunca 403) en GET y PUT."""
    assert get_prefs(outsider.api, g.gid).status_code == 404
    r = put_prefs(outsider.api, g.gid, {"filters": [flt("intruso")]})
    assert r.status_code == 404, r.text
    assert "intruso" not in get_prefs(g.api, g.gid).text


def test_outsider_404_even_with_invalid_body(g, outsider):
    """F3b-01: el 404 va antes que la validación (no se filtra la existencia del grafo)."""
    r = put_prefs(outsider.api, g.gid, {"basura": 1})
    assert r.status_code == 404, r.text


def test_outsider_404_indistinguishable_from_missing(g, outsider):
    """F3b-01: grafo ajeno y grafo inexistente dan la misma respuesta."""
    real = get_prefs(outsider.api, g.gid)
    fake = get_prefs(outsider.api, uuid7())
    assert real.status_code == fake.status_code == 404
    assert real.json() == fake.json()
    r1 = put_prefs(outsider.api, g.gid, {})
    r2 = put_prefs(outsider.api, uuid7(), {})
    assert r1.status_code == r2.status_code == 404 and r1.json() == r2.json()


@pytest.mark.parametrize(
    "gid", ["not-a-uuid", NIL, "1;drop table graph_prefs", "%00", "0" * 300, "' OR '1'='1", "ñandú"]
)
def test_bad_graph_ids_404(analyst, gid):
    """F3b-01: id que no es UUID o no existe: 404, sin 500 ni trazas."""
    for r in (get_prefs(analyst.api, gid), put_prefs(analyst.api, gid, {})):
        assert r.status_code == 404, r.text
        no_server_error(r)


def test_other_case_graph_is_404(g, analyst2):
    """F3b-01: un analista de otro caso no llega a los prefs de este grafo."""
    assert get_prefs(analyst2.api, g.gid).status_code == 404


def test_admin_non_member_follows_graph_read_rule(g, admin):
    """F3b-01: el admin lee grafos de cualquier caso (F0 RBAC), igual que sus prefs."""
    assert get_prefs(admin, g.gid).status_code == 200


def test_deleted_graph_prefs_gone(gcase, analyst, admin):
    """F3b-01: al borrar el grafo, sus prefs dan 404 (cascada)."""
    r = analyst.api.post(f"/api/cases/{gcase['id']}/graphs", json={"name": "efimero"})
    gid = r.json()["id"]
    assert put_prefs(analyst.api, gid, {"filters": [flt()]}).status_code == 200
    assert admin.delete(f"/api/graphs/{gid}").status_code == 204
    assert get_prefs(analyst.api, gid).status_code == 404
    assert put_prefs(analyst.api, gid, {}).status_code == 404


# ---- roles ----------------------------------------------------------------------------------


def test_case_viewer_can_save_own_prefs(g, gcase, analyst, make_user):
    """F3b-01: un viewer del caso guarda y lee sus prefs (no cambian el grafo)."""
    v = make_user("analyst")
    add_member(analyst.api, gcase["id"], v.id, "viewer")
    assert put_prefs(v.api, g.gid, {"filters": [flt("mio")]}).status_code == 200
    assert get_prefs(v.api, g.gid).json()["data"]["filters"][0]["name"] == "mio"


def test_global_viewer_and_auditor_members_can_save(g, team):
    """F3b-01: rol global viewer o auditor, siendo miembros, también guardan sus prefs."""
    for u in (team["globalviewer"], team["auditor"]):
        r = put_prefs(u.api, g.gid, {"views": [view("v")]})
        assert r.status_code == 200, f"{u.role}: {r.text}"
        assert get_prefs(u.api, g.gid).json()["data"]["views"][0]["name"] == "v"


def test_viewer_prefs_do_not_touch_graph(g, gcase, analyst, make_user):
    """F3b-01: guardar prefs no crea operaciones ni cambia la versión del grafo."""
    g.add(ent("a", "rastro.Domain", "prefs.example"))
    v = make_user("analyst")
    add_member(analyst.api, gcase["id"], v.id, "viewer")
    before = (g.version_now(), len(g.committed(0)[0]))
    assert put_prefs(v.api, g.gid, {"collections": {"threshold": 30}}).status_code == 200
    assert (g.version_now(), len(g.committed(0)[0])) == before


def test_member_removed_loses_access(g, gcase, analyst, member):
    """F3b-01: al quitarle la pertenencia, el usuario pasa a 404 y deja de leer lo suyo."""
    put_prefs(member.api, g.gid, {"filters": [flt("mio")]})
    r = analyst.api.delete(f"/api/cases/{gcase['id']}/members/{member.id}")
    assert r.status_code in (200, 204), r.text
    assert get_prefs(member.api, g.gid).status_code == 404
    assert put_prefs(member.api, g.gid, {}).status_code == 404


# ---- aislamiento ----------------------------------------------------------------------------


def test_users_do_not_see_each_others_prefs(g, member, analyst):
    """F3b-01: nadie lee ni pisa las prefs de otro usuario en el mismo grafo."""
    put_prefs(analyst.api, g.gid, {"filters": [flt("de-analyst")]})
    assert get_prefs(member.api, g.gid).json() == {"data": {}, "updated_at": None}
    put_prefs(member.api, g.gid, {"filters": [flt("de-member")]})
    assert get_prefs(analyst.api, g.gid).json()["data"]["filters"][0]["name"] == "de-analyst"
    assert get_prefs(member.api, g.gid).json()["data"]["filters"][0]["name"] == "de-member"


def test_prefs_are_per_graph(g, g2, member):
    """F3b-01: las prefs de un grafo no aparecen en otro del mismo caso."""
    put_prefs(member.api, g.gid, {"filters": [flt("solo-g")]})
    assert get_prefs(member.api, g2.gid).json()["data"] == {}


def test_no_user_selector_in_query(g, member, analyst):
    """F3b-01: parámetros `user_id` o `user` en la query no cambian a quién se lee/escribe."""
    put_prefs(analyst.api, g.gid, {"filters": [flt("ajeno")]})
    for p in ({"user_id": analyst.id}, {"user": analyst.username}):
        r = member.api.get(prefs_path(g.gid), params=p)
        assert r.status_code == 200 and r.json()["data"] == {}
    for p in ({"user_id": analyst.id}, {"user": analyst.username}):
        r = member.api.put(prefs_path(g.gid), params=p, json={"views": [view("m")]})
        assert r.status_code in (200, 422)
    assert get_prefs(analyst.api, g.gid).json()["data"]["filters"][0]["name"] == "ajeno"


def test_body_cannot_carry_user_or_graph_ids(g, member, analyst):
    """F3b-01: campos extra como `user_id`/`graph_id` se rechazan (422) y no escriben."""
    for extra in ({"user_id": analyst.id}, {"graph_id": g.gid}):
        r = put_prefs(member.api, g.gid, {"filters": [flt()], **extra})
        assert r.status_code == 422, r.text
    assert get_prefs(member.api, g.gid).json()["data"] == {}


# ---- semántica ------------------------------------------------------------------------------


def test_put_returns_what_is_stored_and_get_matches(g, member):
    """F3b-01: PUT 200 devuelve lo guardado y GET lo repite con `updated_at`."""
    body = {
        "filters": [flt("a"), flt("b")],
        "views": [view("v1", scale="linear", size=False)],
        "viewlet": {"kind": "pagerank", "view": None},
        "collections": {"threshold": 40, "ungrouped": ["sig1", "sig2"]},
    }
    r = put_prefs(member.api, g.gid, body)
    assert r.status_code == 200, r.text
    got = get_prefs(member.api, g.gid).json()
    assert r.json()["data"] == got["data"]
    for k in ("filters", "views", "viewlet"):
        assert got["data"][k] == body[k]
    assert got["data"]["collections"]["threshold"] == 40
    assert got["data"]["collections"]["ungrouped"] == ["sig1", "sig2"]
    assert isinstance(got["updated_at"], str) and got["updated_at"]


def test_put_replaces_everything(g, member):
    """F3b-01: PUT sustituye todo; los campos omitidos desaparecen."""
    put_prefs(member.api, g.gid, {"filters": [flt("a")], "views": [view()]})
    put_prefs(member.api, g.gid, {"viewlet": {"kind": "degree", "view": None}})
    d = get_prefs(member.api, g.gid).json()["data"]
    assert not d.get("filters") and not d.get("views")
    assert d["viewlet"]["kind"] == "degree"
    put_prefs(member.api, g.gid, {})
    d = get_prefs(member.api, g.gid).json()["data"]
    assert not d.get("viewlet") and not d.get("filters")


def test_collections_threshold_default_25(g, member):
    """F3b-01: el umbral por defecto es 25 (o ausente)."""
    r = put_prefs(member.api, g.gid, {"collections": {"ungrouped": ["x"]}})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["collections"].get("threshold", 25) == 25


def test_last_write_wins_and_updated_at_moves(g, member):
    """F3b-01: gana la última escritura (sin versión) y `updated_at` no retrocede."""
    r1 = put_prefs(member.api, g.gid, {"filters": [flt("primero")]})
    t1 = get_prefs(member.api, g.gid).json()["updated_at"]
    r2 = put_prefs(member.api, g.gid, {"filters": [flt("segundo")]})
    assert r1.status_code == r2.status_code == 200
    got = get_prefs(member.api, g.gid).json()
    assert got["data"]["filters"][0]["name"] == "segundo"
    assert got["updated_at"] >= t1


def test_idempotent_repeat(g, member):
    """F3b-01: repetir el mismo PUT da lo mismo."""
    body = {"views": [view("x")]}
    a = put_prefs(member.api, g.gid, body).json()["data"]
    b = put_prefs(member.api, g.gid, body).json()["data"]
    assert a == b


def test_unicode_roundtrip(g, member):
    """F3b-01: nombres con unicode (acentos, CJK, emoji) vuelven intactos."""
    names = ["Ñandú ñ é", "日本語フィルタ", "😀" * 10, "a\\b\"c'd<script>"]
    r = put_prefs(member.api, g.gid, {"filters": [flt(n) for n in names]})
    assert r.status_code == 200, r.text
    got = get_prefs(member.api, g.gid).json()["data"]["filters"]
    assert [f["name"] for f in got] == names


NASTY = [
    ('{"filters":[{"name":"a\\u0000b","filter":{}}]}', "NUL en un nombre"),
    ('{"collections":{"ungrouped":["a\\u0000b"]}}', "NUL en ungrouped"),
    ('{"filters":[{"name":"x","filter":{"k\\u0000":1}}]}', "NUL en una clave de filter"),
    ('{"filters":[{"name":"x","filter":{"k":"a\\u0000b"}}]}', "NUL en un valor de filter"),
    ('{"filters":[{"name":"\\ud800","filter":{}}]}', "sustituto suelto en un nombre"),
    ('{"collections":{"ungrouped":["\\udfff"]}}', "sustituto suelto en ungrouped"),
]


@pytest.mark.parametrize("raw,why", NASTY, ids=[w for _, w in NASTY])
def test_nul_and_lone_surrogate_do_not_500(g, member, raw, why):
    """F3b-01/RNF-01: NUL o sustituto suelto (JSONB no admite NUL) no dan 500 ni cortan la conexión."""
    try:
        r = raw_put(member.api, g.gid, raw.encode())
    except httpx.TransportError as e:  # la API reinicia la conexión: también es un fallo
        pytest.fail(f"{why}: conexión cortada ({type(e).__name__})")
    assert r.status_code in (200, 400, 422), f"{why}: {r.status_code} {r.text[:200]}"
    no_server_error(r)
    assert get_prefs(member.api, g.gid).status_code == 200


def test_free_form_filter_keys_do_not_break(g, member):
    """RNF-01: claves raras dentro de `filter` (`__proto__`, `$where`, vacías) se guardan o rechazan sin 500."""
    f = {"name": "raro", "filter": {"__proto__": {"x": 1}, "$where": "1", "": 2, "a.b": [None]}}
    r = put_prefs(member.api, g.gid, {"filters": [f]})
    no_server_error(r)
    assert r.status_code in (200, 422)


def test_prefs_not_audited_and_no_ops(g, member, admin):
    """F3b-01: PUT/GET no crean entradas de auditoría ni operaciones."""
    before = len(audit_entries(admin, actor=member.username))
    ops_before = len(g.committed(0)[0])
    put_prefs(member.api, g.gid, {"filters": [flt()]})
    get_prefs(member.api, g.gid)
    assert len(audit_entries(admin, actor=member.username)) == before
    assert len(g.committed(0)[0]) == ops_before


# ---- concurrencia -----------------------------------------------------------------------------


def _parallel(fn, n):
    with ThreadPoolExecutor(max_workers=n) as ex:
        return list(ex.map(fn, range(n)))


def test_concurrent_first_writes_no_500(g, member):
    """F3b-01: 12 PUT simultáneos sobre una fila inexistente (carrera de insert): todos 200 y un solo cuerpo gana."""
    rs = _parallel(lambda i: put_prefs(member.api, g.gid, _body(i)), 12)
    assert [r.status_code for r in rs] == [200] * 12, [
        r.text[:200] for r in rs if r.status_code != 200
    ]
    d = get_prefs(member.api, g.gid).json()["data"]
    i = int(d["filters"][0]["name"][1:])
    assert d == put_prefs(member.api, g.gid, _body(i)).json()["data"]
    assert d["views"][0]["name"] == f"w{i}" and d["collections"]["threshold"] == 5 + i


def test_concurrent_writes_never_mix(g, member):
    """F3b-01: PUT paralelos sobre fila existente terminan en uno de los cuerpos, nunca mezclados."""
    put_prefs(member.api, g.gid, _body(99))
    rs = _parallel(lambda i: put_prefs(member.api, g.gid, _body(i)), 16)
    assert all(r.status_code == 200 for r in rs), [r.status_code for r in rs]
    d = get_prefs(member.api, g.gid).json()["data"]
    i = int(d["filters"][0]["name"][1:])
    assert 0 <= i < 16
    assert d["views"][0]["name"] == f"w{i}" and d["collections"]["threshold"] == 5 + i


def test_concurrent_reads_during_writes(g, member):
    """F3b-01: lecturas intercaladas con escrituras ven siempre un cuerpo completo."""
    put_prefs(member.api, g.gid, _body(0))

    def op(i):
        if i % 2:
            return get_prefs(member.api, g.gid)
        return put_prefs(member.api, g.gid, _body(i))

    for r in _parallel(op, 20):
        assert r.status_code == 200, r.text
        d = r.json()["data"]
        n = d["filters"][0]["name"]
        assert d["views"][0]["name"] == n
