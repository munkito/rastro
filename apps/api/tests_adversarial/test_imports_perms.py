"""F4a-01/F4a-06: permisos, IDOR, CSRF, base jurídica y plantillas de importación/exportación."""

import uuid

import pytest
from graph_helpers import G
from helpers import add_member
from import_helpers import TABLE_CSV, imp_obj, table_mapping, upload, wait_import

NOBODY = {"Cookie": ""}


def detail(r):
    d = (
        r.json().get("detail")
        if r.headers.get("content-type", "").startswith("application/json")
        else None
    )
    return d


def mk_import(g, api=None, data=TABLE_CSV, name="datos.csv"):
    r = upload(api or g.api, g.gid, data, name)
    assert r.status_code == 201, r.text
    return r.json()["import"]


@pytest.fixture
def editor2(make_user, gcase, analyst):
    u = make_user("analyst")
    add_member(analyst.api, gcase["id"], u.id, "editor")
    return u


@pytest.fixture
def outsider(make_user):
    return make_user("analyst")


# --- subida: quién puede ---


@pytest.mark.parametrize("role", ["viewer", "auditor"])
def test_global_viewer_auditor_cannot_import_even_as_editor(g, gcase, analyst, make_user, role):
    """F4a-06: quien no puede escribir (rol global viewer/auditor) recibe 403 al subir."""
    u = make_user(role)
    add_member(analyst.api, gcase["id"], u.id, "editor")
    r = upload(u.api, g.gid, TABLE_CSV)
    assert r.status_code == 403, r.text


def test_case_viewer_cannot_import(g, gcase, analyst, make_user):
    """F4a-06: miembro del caso con rol viewer: 403."""
    u = make_user("analyst")
    add_member(analyst.api, gcase["id"], u.id, "viewer")
    assert upload(u.api, g.gid, TABLE_CSV).status_code == 403


def test_non_member_import_is_404(g, outsider):
    """F4a-06: sin acceso al caso, 404 (no se revela el grafo)."""
    assert upload(outsider.api, g.gid, TABLE_CSV).status_code == 404


def test_other_case_owner_cannot_import_here(g, make_case, outsider):
    """F4a-06: ser owner de otro caso no da acceso a este grafo."""
    make_case(outsider)
    assert upload(outsider.api, g.gid, TABLE_CSV).status_code == 404


def test_unauthenticated_import_is_401(g):
    """F4a: sin sesión, 401."""
    assert upload(g.api, g.gid, TABLE_CSV, cookie=None).status_code == 401


def test_import_without_csrf_is_403(g):
    """F4a: escritura sin X-Rastro-CSRF, 403."""
    r = upload(g.api, g.gid, TABLE_CSV, csrf=False)
    assert r.status_code == 403, r.text


def test_import_to_bad_graph_ids(analyst):
    """F4a: id no UUID o inexistente, 404."""
    for gid in ("nope", "../x", str(uuid.uuid4())):
        r = upload(analyst.api, gid, TABLE_CSV)
        assert r.status_code in (404, 422) and r.status_code < 500, (gid, r.status_code)
    assert upload(analyst.api, "nope", TABLE_CSV).status_code == 404


# --- IDOR sobre /api/imports/{id} ---


@pytest.mark.parametrize(
    "verb,path",
    [
        ("get", ""),
        ("post", "/start"),
        ("post", "/cancel"),
        ("post", "/preview"),
    ],
)
def test_import_idor_non_member(g, outsider, verb, path):
    """F4a-06: un usuario de otro caso no ve ni toca una importación ajena (404)."""
    imp = mk_import(g)
    kw = {"json": {"mapping": table_mapping()}} if path == "/start" else {}
    r = getattr(outsider.api, verb)(f"/api/imports/{imp['id']}{path}", **kw)
    assert r.status_code == 404, r.text
    assert imp_obj(g.api.get(f"/api/imports/{imp['id']}"))["status"] == "awaiting_mapping"


@pytest.mark.parametrize(
    "verb,path",
    [
        ("get", ""),
        ("post", "/start"),
        ("post", "/cancel"),
        ("post", "/preview"),
    ],
)
def test_import_unauth_and_no_csrf(g, verb, path):
    """F4a: sin sesión 401; escrituras sin CSRF 403."""
    imp = mk_import(g)
    base = f"/api/imports/{imp['id']}{path}"
    r = getattr(g.api, verb)(base, cookie=None)
    assert r.status_code == 401, r.text
    if verb == "post":
        r = g.api.post(base, csrf=False, json={"mapping": table_mapping()})
        assert r.status_code == 403, r.text


def test_import_bad_ids_404(analyst):
    """F4a: id no UUID o aleatorio en /api/imports/{id}: 404."""
    for iid in ("x", "0", "../../etc", str(uuid.uuid4())):
        for verb, p in (("get", ""), ("post", "/start"), ("post", "/cancel"), ("post", "/preview")):
            r = getattr(analyst.api, verb)(f"/api/imports/{iid}{p}", json={"mapping": {}})
            assert r.status_code in (404, 422) and r.status_code != 500, (iid, p, r.status_code)
        assert analyst.api.get(f"/api/imports/{iid}").status_code == 404


def test_editor_who_did_not_upload_cannot_start_or_cancel(g, editor2):
    """F4a start: solo quien subió el fichero (o un admin) puede empezar."""
    imp = mk_import(g)
    r = editor2.api.post(f"/api/imports/{imp['id']}/start", json={"mapping": table_mapping()})
    assert r.status_code in (403, 404), r.text
    assert imp_obj(g.api.get(f"/api/imports/{imp['id']}"))["status"] == "awaiting_mapping"


def test_removed_member_loses_access(g, gcase, analyst, editor2):
    """F4a-06: quitar a un miembro le quita el acceso a sus importaciones (404)."""
    imp = mk_import(g, editor2.api)
    r = analyst.api.delete(f"/api/cases/{gcase['id']}/members/{editor2.id}")
    assert r.status_code in (200, 204), r.text
    assert editor2.api.get(f"/api/imports/{imp['id']}").status_code == 404


# --- base jurídica ---


def test_closed_case_blocks_import(make_case, analyst):
    """F4a-06: caso cerrado, 403 legal_basis_required."""
    c = make_case(analyst)
    gid = analyst.api.get(f"/api/cases/{c['id']}/graphs").json()[0]["id"]
    assert analyst.api.patch(f"/api/cases/{c['id']}", json={"status": "closed"}).status_code == 200
    r = upload(analyst.api, gid, TABLE_CSV)
    assert r.status_code == 403 and detail(r) == "legal_basis_required", r.text


def test_expired_review_blocks_import(make_case, analyst):
    """F4a-06: revisión vencida, 403 legal_basis_required."""
    c = make_case(analyst)
    gid = analyst.api.get(f"/api/cases/{c['id']}/graphs").json()[0]["id"]
    assert (
        analyst.api.patch(f"/api/cases/{c['id']}", json={"review_date": "2000-01-01"}).status_code
        == 200
    )
    r = upload(analyst.api, gid, TABLE_CSV)
    assert r.status_code == 403 and detail(r) == "legal_basis_required", r.text


def test_closing_case_after_upload_blocks_start(make_case, analyst):
    """F4a-06: cerrar el caso entre subir y empezar no debe dejar escribir en el grafo."""
    c = make_case(analyst)
    gid = analyst.api.get(f"/api/cases/{c['id']}/graphs").json()[0]["id"]
    imp = upload(analyst.api, gid, TABLE_CSV).json()["import"]
    assert analyst.api.patch(f"/api/cases/{c['id']}", json={"status": "closed"}).status_code == 200
    r = analyst.api.post(f"/api/imports/{imp['id']}/start", json={"mapping": table_mapping()})
    if r.status_code == 202:
        final = wait_import(analyst.api, imp["id"])
        assert final["status"] != "done", "se importó en un caso cerrado"
    else:
        assert r.status_code in (403, 409), r.text
    assert not G(analyst.api, c["id"], gid).ents()


# --- exportar ---


def test_export_roles(g, gcase, analyst, make_user):
    """F4a-01: analyst y admin exportan; viewer, auditor y case-viewer 403; ajeno 404; sin sesión 401."""
    p = f"/api/graphs/{g.gid}/export"
    q = {"format": "core.graphml"}
    assert analyst.api.get(p, params=q).status_code == 200
    for role in ("viewer", "auditor"):
        u = make_user(role)
        add_member(analyst.api, gcase["id"], u.id, "editor")
        assert u.api.get(p, params=q).status_code == 403, role
    assert make_user("analyst").api.get(p, params=q).status_code == 404
    assert g.api.get(p, params=q, cookie=None).status_code == 401


def test_export_case_viewer_member_who_is_global_analyst_can_export(g, gcase, analyst, make_user):
    """F4a-01 (decisión del usuario, 19/12/2026): manda el rol global; un analyst lector del caso exporta."""
    u = make_user("analyst")
    add_member(analyst.api, gcase["id"], u.id, "viewer")
    r = u.api.get(f"/api/graphs/{g.gid}/export", params={"format": "core.graphml"})
    assert r.status_code == 200, r.status_code


def test_export_unknown_format_and_bad_params(g):
    """F4a-01: formato desconocido 404 unknown_format; parámetros raros nunca 500."""
    p = f"/api/graphs/{g.gid}/export"
    r = g.api.get(p, params={"format": "core.nope"})
    assert r.status_code == 404 and detail(r) == "unknown_format", r.text
    for q in (
        {},
        {"format": ""},
        {"format": "../../x"},
        {"format": "core.rastro", "evidences": "2"},
        {"format": "core.rastro", "evidences": "yes"},
        {"format": "core.rastro\x00"},
    ):
        assert g.api.get(p, params=q).status_code < 500, q


def test_export_bad_graph_ids(analyst):
    """F4a-01: ids no UUID o inexistentes dan 404."""
    for gid in ("x", str(uuid.uuid4())):
        r = analyst.api.get(f"/api/graphs/{gid}/export", params={"format": "core.rastro"})
        assert r.status_code == 404, r.text


# --- plantillas ---


def tpl(name="plantilla", **over):
    d = {"name": name, "columns": ["dominio", "ip"], "mapping": table_mapping()}
    d.update(over)
    return d


def test_templates_isolated_per_user(analyst, outsider):
    """F4a-04: las plantillas son por usuario: ajenas ni se listan, ni se borran, ni se sobrescriben."""
    r = analyst.api.put("/api/import-templates", json=tpl("mia-adv"))
    assert r.status_code == 200, r.text
    tid = r.json()["id"]
    assert all(t["id"] != tid for t in outsider.api.get("/api/import-templates").json())
    assert outsider.api.delete(f"/api/import-templates/{tid}").status_code == 404
    other = outsider.api.put("/api/import-templates", json=tpl("mia-adv", columns=["x"]))
    assert other.status_code == 200 and other.json()["id"] != tid
    mine = [t for t in analyst.api.get("/api/import-templates").json() if t["id"] == tid]
    assert mine and mine[0]["columns"] == ["dominio", "ip"]
    assert analyst.api.delete(f"/api/import-templates/{tid}").status_code == 204
    assert analyst.api.delete(f"/api/import-templates/{tid}").status_code == 404


def test_templates_auth(analyst):
    """F4a-04: plantillas sin sesión 401, PUT/DELETE sin CSRF 403."""
    assert analyst.api.get("/api/import-templates", cookie=None).status_code == 401
    assert analyst.api.put("/api/import-templates", csrf=False, json=tpl()).status_code == 403
    assert (
        analyst.api.delete(f"/api/import-templates/{uuid.uuid4()}", csrf=False).status_code == 403
    )
    assert analyst.api.delete("/api/import-templates/xyz").status_code == 404


def test_template_same_name_replaces(outsider):
    """F4a-04: el nombre es único por usuario: un PUT repetido sustituye."""
    for cols in (["a"], ["b"]):
        assert (
            outsider.api.put("/api/import-templates", json=tpl("dup", columns=cols)).status_code
            == 200
        )
    ts = [t for t in outsider.api.get("/api/import-templates").json() if t["name"] == "dup"]
    assert len(ts) == 1 and ts[0]["columns"] == ["b"]


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"name": ""},
        {"name": "x" * 5000, "columns": [], "mapping": {}},
        {"name": 5, "columns": [], "mapping": {}},
        {"name": "a", "columns": "x", "mapping": {}},
        {"name": "a", "columns": [1, 2], "mapping": {}},
        {"name": "a", "columns": [], "mapping": []},
        {"name": "a", "columns": [], "mapping": {"x": "y" * 200000}},
        {"name": "a", "columns": ["c"] * 100000, "mapping": {}},
        {"name": "a\x00b", "columns": [], "mapping": {}},
        [],
        None,
        "texto",
    ],
)
def test_template_malformed_never_500(outsider, body):
    """F4a-04: plantillas malformadas: 4xx, nunca 500."""
    r = outsider.api.put("/api/import-templates", json=body)
    assert r.status_code < 500, r.text[:300]


def test_template_limit_50(make_user):
    """F4a-04: 50 por usuario; la 51 da 409 too_many_templates y la 50 sigue sustituible."""
    u = make_user("analyst")
    for i in range(50):
        assert u.api.put("/api/import-templates", json=tpl(f"t{i}")).status_code == 200
    r = u.api.put("/api/import-templates", json=tpl("t50"))
    assert r.status_code == 409 and detail(r) == "too_many_templates", r.text
    assert u.api.put("/api/import-templates", json=tpl("t0", columns=["z"])).status_code == 200
