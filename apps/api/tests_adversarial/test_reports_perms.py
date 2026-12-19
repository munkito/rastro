"""F4b-03/F4b-05: permisos, IDOR, ciclo de vida de la descarga, base jurídica y auditoría de informes e imágenes."""

import pytest
from helpers import iso
from report_helpers import (
    AuditMark,
    detail,
    entries_text,
    get_file,
    get_report,
    member,
    post_image,
    post_report,
    rand_uuid,
    request_ok,
    seed,
    settle,
    sha,
    wait_report,
)


@pytest.fixture
def req(g, gcase, analyst, make_user):
    """Analista nuevo, editor del caso, sin informes previos (el cupo es por usuario); el grafo trae 3 entidades."""
    seed(g)
    return member(make_user, analyst, gcase["id"])


def set_case(api, case_id, **fields):
    r = api.patch(f"/api/cases/{case_id}", json=fields)
    assert r.status_code == 200, r.text


# --- F4b-05: matriz de roles al pedir un informe ---


@pytest.mark.parametrize("role", ["viewer", "auditor"])
def test_global_viewer_auditor_cannot_request_report_even_as_editor(
    g, gcase, analyst, make_user, role
):
    """F4b-05: viewer/auditor global reciben 403 al pedir un informe (manda el rol global)."""
    u = member(make_user, analyst, gcase["id"], "editor", role)
    r = post_report(u.api, g.gid)
    assert r.status_code == 403, r.text


@pytest.mark.parametrize("role", ["viewer", "auditor"])
def test_global_viewer_auditor_can_announce_image(g, gcase, analyst, make_user, role):
    """F4b-03: viewer y auditor sí anuncian imagen (201), aunque no puedan sacar informe."""
    u = member(make_user, analyst, gcase["id"], "viewer", role)
    r = post_image(u.api, g.gid)
    assert r.status_code == 201 and r.json() == {"ok": True}, r.text


def test_global_analyst_with_case_viewer_role_can_request(g, gcase, analyst, make_user):
    """F4b-05: manda el rol global: un analyst que es solo `viewer` del caso saca informe (202)."""
    seed(g)
    u = member(make_user, analyst, gcase["id"], "viewer")
    r = post_report(u.api, g.gid)
    assert r.status_code == 202, r.text
    wait_report(u.api, r.json()["id"])


def test_owner_analyst_can_request(g, analyst):
    """F4b-05: el analyst dueño del caso recibe 202 y el informe llega a `done`."""
    seed(g)
    rep = request_ok(analyst.api, g.gid)
    assert rep["graph_id"] == g.gid and rep["available"] is True and rep["size"] > 0


def test_admin_can_request_in_own_case(admin, make_user):
    """F4b-05: un admin con acceso al caso saca informe."""
    r = admin.post("/api/cases", json=__import__("helpers").case_payload())
    assert r.status_code == 201, r.text
    case = r.json()
    try:
        gr = admin.post(f"/api/cases/{case['id']}/graphs", json={"name": "adm"}).json()
        r = post_report(admin, gr["id"])
        assert r.status_code == 202, r.text
        wait_report(admin, r.json()["id"])
    finally:
        admin.delete(f"/api/cases/{case['id']}", params={"confirm": case["name"]})


def test_non_member_gets_404_not_403(g, make_user):
    """F4b-05: sin acceso al caso, 404 al pedir informe y al anunciar imagen (no se revela el grafo)."""
    out = make_user("analyst")
    assert post_report(out.api, g.gid).status_code == 404
    assert post_image(out.api, g.gid).status_code == 404


def test_non_member_viewer_global_gets_404(g, make_user):
    """F4b-05: un viewer global sin acceso: 404 (el acceso se comprueba antes que el rol)."""
    out = make_user("viewer")
    assert post_report(out.api, g.gid).status_code == 404
    assert post_image(out.api, g.gid).status_code == 404


def test_other_case_owner_has_no_access(g, make_case, make_user):
    """F4b-05: ser owner de otro caso no da acceso a este grafo."""
    out = make_user("analyst")
    make_case(out)
    assert post_report(out.api, g.gid).status_code == 404


def test_unauthenticated_is_401(g):
    """F4b-05: sin sesión, 401 en las tres rutas."""
    assert post_report(g.api, g.gid, cookie=None).status_code == 401
    assert g.api.post(f"/api/graphs/{g.gid}/image-exports", json={}, cookie=None).status_code == 401
    assert get_report(g.api, rand_uuid(), cookie=None).status_code == 401
    assert get_file(g.api, rand_uuid(), cookie=None).status_code == 401


def test_missing_csrf_is_403(g, analyst):
    """F4b: las escrituras sin cabecera CSRF dan 403 y no crean nada."""
    assert post_report(analyst.api, g.gid, csrf=False).status_code == 403
    r = analyst.api.post(
        f"/api/graphs/{g.gid}/image-exports",
        csrf=False,
        json={"format": "png", "scope": "graph", "entities": 1, "legend": False},
    )
    assert r.status_code == 403, r.text


@pytest.mark.parametrize("gid", ["nope", "0", "../x", "%00", rand_uuid()])
def test_bad_graph_ids_are_404(analyst, gid):
    """F4b: id de grafo no UUID o inexistente: 404, nunca 500."""
    assert post_report(analyst.api, gid).status_code == 404
    assert post_image(analyst.api, gid).status_code == 404


def test_unknown_format_is_404_unknown_format(g, analyst):
    """F4b-04: un formato no instalado da 404 unknown_format."""
    for fmt in ("core.nope", "core.csv", "pdf", "../core.pdf"):
        r = post_report(analyst.api, g.gid, {"format": fmt})
        assert r.status_code in (404, 422) and r.status_code != 500, (fmt, r.text)
    r = post_report(analyst.api, g.gid, {"format": "core.nope"})
    assert r.status_code == 404 and detail(r) == "unknown_format", r.text


def test_viewer_role_check_precedes_format_check(g, gcase, analyst, make_user):
    """F4b-05: un viewer con formato inexistente recibe 403 (rol), no 404 unknown_format."""
    u = member(make_user, analyst, gcase["id"], "editor", "viewer")
    r = post_report(u.api, g.gid, {"format": "core.nope"})
    assert r.status_code == 403, r.text


# --- F4b-05: IDOR sobre GET /api/reports/{id} y /file ---


def test_idor_other_analyst_non_member(g, req, make_user):
    """F4b-05: un analista ajeno al caso no ve el estado ni el fichero de un informe (404)."""
    rep = request_ok(req.api, g.gid)
    out = make_user("analyst")
    assert get_report(out.api, rep["id"]).status_code == 404
    assert get_file(out.api, rep["id"]).status_code == 404
    assert get_report(req.api, rep["id"]).json()["available"] is True  # nada se ha consumido


def test_idor_case_member_who_did_not_request(g, gcase, req, analyst, make_user):
    """F4b-05: un miembro del caso que no lo pidió tampoco lo ve (ni el owner): 404."""
    rep = request_ok(req.api, g.gid)
    other = member(make_user, analyst, gcase["id"])
    assert get_report(other.api, rep["id"]).status_code == 404
    assert get_file(other.api, rep["id"]).status_code == 404
    assert get_report(analyst.api, rep["id"]).status_code == 404
    assert get_file(analyst.api, rep["id"]).status_code == 404
    assert get_report(req.api, rep["id"]).json()["available"] is True


def test_idor_viewer_member_cannot_read_report(g, gcase, req, analyst, make_user):
    """F4b-05: un viewer global miembro del caso no lee informes ajenos (404)."""
    rep = request_ok(req.api, g.gid)
    v = member(make_user, analyst, gcase["id"], "viewer", "viewer")
    assert get_report(v.api, rep["id"]).status_code == 404
    assert get_file(v.api, rep["id"]).status_code == 404


def test_requester_removed_from_case_gets_404(g, gcase, req, analyst):
    """F4b-05: quien lo pidió pierde el acceso al caso: estado y fichero dan 404."""
    rep = request_ok(req.api, g.gid)
    assert get_report(req.api, rep["id"]).status_code == 200
    r = analyst.api.delete(f"/api/cases/{gcase['id']}/members/{req.id}")
    assert r.status_code in (200, 204), r.text
    assert get_report(req.api, rep["id"]).status_code == 404
    assert get_file(req.api, rep["id"]).status_code == 404


def test_removed_requester_cannot_request_new(g, gcase, req, analyst):
    """F4b-05: tras salir del caso, pedir un informe da 404."""
    analyst.api.delete(f"/api/cases/{gcase['id']}/members/{req.id}")
    assert post_report(req.api, g.gid).status_code == 404


def test_admin_sees_status_of_others_report(g, req, admin):
    """F4b-05: un admin consulta el informe de otro usuario del caso."""
    rep = request_ok(req.api, g.gid)
    r = get_report(admin, rep["id"])
    assert r.status_code == 200 and r.json()["id"] == rep["id"], r.text


def test_admin_download_consumes_the_single_download(g, req, admin):
    """F4b-05: lo que baja un admin cuenta como la descarga única: después el solicitante recibe 410."""
    rep = request_ok(req.api, g.gid)
    r = get_file(admin, rep["id"])
    assert r.status_code == 200, r.text[:200]
    assert get_file(req.api, rep["id"]).status_code == 410


@pytest.mark.parametrize("rid", ["x", "0", "../../etc/passwd", "%2e%2e", "null", "1" * 500])
def test_malformed_report_ids(analyst, rid):
    """F4b-05: ids mal formados o enormes: 404, nunca 5xx ni trazas."""
    for fn in (get_report, get_file):
        r = fn(analyst.api, rid)
        assert r.status_code in (404, 422), (rid, r.status_code)
        assert "Traceback" not in r.text


def test_random_uuid_is_404(analyst):
    """F4b-05: un UUID que no existe da 404 en estado y fichero."""
    assert get_report(analyst.api, rand_uuid()).status_code == 404
    assert get_file(analyst.api, rand_uuid()).status_code == 404


# --- descarga única ---


def test_file_download_exactly_once(g, req):
    """F4b-05: la primera descarga es 200 y la segunda 410 gone; el estado deja de ofrecerlo."""
    rep = request_ok(req.api, g.gid)
    r1 = get_file(req.api, rep["id"])
    assert r1.status_code == 200 and len(r1.content) == rep["size"], r1.status_code
    assert r1.headers["cache-control"] == "no-store"
    assert r1.headers["x-rastro-sha256"] == sha(r1.content)
    assert "attachment" in r1.headers["content-disposition"].lower()
    r2 = get_file(req.api, rep["id"])
    assert r2.status_code == 410 and detail(r2) == "gone", r2.text
    st = get_report(req.api, rep["id"]).json()
    assert st["available"] is False and st["status"] == "done"


def test_concurrent_downloads_only_one_wins(g, req):
    """F4b-05: 8 descargas simultáneas del mismo informe: una sola 200, el resto 410."""
    from concurrent.futures import ThreadPoolExecutor

    rep = request_ok(req.api, g.gid)
    with ThreadPoolExecutor(8) as ex:
        rs = list(ex.map(lambda _: get_file(req.api, rep["id"]), range(8)))
    codes = sorted(r.status_code for r in rs)
    assert codes == [200] + [410] * 7, codes


def test_file_before_done_is_409_not_ready(g, req):
    """F4b-05: pedir el fichero justo tras el 202 da 409 not_ready (y no lo consume)."""
    r = post_report(req.api, g.gid)
    assert r.status_code == 202, r.text
    rid = r.json()["id"]
    f = get_file(req.api, rid)
    if f.status_code == 200:
        pytest.skip("el worker terminó antes de la primera petición")
    assert f.status_code == 409 and detail(f) == "not_ready", f.text
    wait_report(req.api, rid)
    assert get_file(req.api, rid).status_code == 200


def test_status_body_shape_and_no_leaks(g, req):
    """F4b-05: el estado trae los campos del contrato y no filtra rutas ni secretos."""
    rep = request_ok(req.api, g.gid, {"format": "core.pdf", "lang": "en", "classification": "none"})
    assert {
        "id",
        "graph_id",
        "format",
        "scope",
        "lang",
        "classification",
        "status",
        "progress",
    } <= set(rep)
    assert rep["lang"] == "en" and rep["classification"] == "none" and rep["scope"] == "graph"
    assert rep["entities"] == 3 and rep["progress"] == 100 and rep["error"] is None
    text = str(rep)
    for w in ("/var/", "/tmp/", "Traceback", "password"):
        assert w not in text


# --- base jurídica ---


def test_closed_case_is_403_legal_basis_required(g, gcase, analyst):
    """F4b-05: con el caso cerrado, pedir informe da 403 legal_basis_required; reabrir lo restablece."""
    seed(g)
    try:
        set_case(analyst.api, gcase["id"], status="closed")
        r = post_report(analyst.api, g.gid)
        assert r.status_code == 403 and detail(r) == "legal_basis_required", r.text
    finally:
        set_case(analyst.api, gcase["id"], status="open", review_date=iso(30))
    settle(analyst.api, post_report(analyst.api, g.gid))


def test_expired_review_is_403_legal_basis_required(g, gcase, analyst):
    """F4b-05: revisión vencida (ayer o el año 2000): 403 legal_basis_required."""
    seed(g)
    try:
        for d in (iso(-1), "2000-01-01"):
            set_case(analyst.api, gcase["id"], review_date=d)
            r = post_report(analyst.api, g.gid)
            assert r.status_code == 403 and detail(r) == "legal_basis_required", (d, r.text)
    finally:
        set_case(analyst.api, gcase["id"], review_date=iso(30))


def test_legal_check_applies_to_admin_too(g, gcase, analyst, admin):
    """F4b-05: ni el admin salta la base jurídica en un caso cerrado."""
    seed(g)
    try:
        set_case(analyst.api, gcase["id"], status="closed")
        r = post_report(admin, g.gid)
        assert r.status_code in (403, 404), r.text
        if r.status_code == 403:
            assert detail(r) == "legal_basis_required"
    finally:
        set_case(analyst.api, gcase["id"], status="open", review_date=iso(30))


def test_case_closed_after_request_is_rechecked_by_worker(g, gcase, analyst, req):
    """F4b-05: si el caso se cierra tras el 202, el worker recomprueba: acaba en `error` o ya `done`, sin 5xx."""
    seed(g)
    r = post_report(req.api, g.gid)
    assert r.status_code == 202, r.text
    try:
        set_case(analyst.api, gcase["id"], status="closed")
        rep = wait_report(req.api, r.json()["id"])
    finally:
        set_case(analyst.api, gcase["id"], status="open", review_date=iso(30))
    assert rep["status"] in ("done", "error")
    if rep["status"] == "error":
        assert rep["error"] and "Traceback" not in rep["error"]
        assert rep["available"] is False
        assert get_file(req.api, rep["id"]).status_code in (404, 409, 410)


def test_finished_report_unlocks_user(g, gcase, analyst, req):
    """F4b-05: tras un informe terminado, el usuario puede pedir otro (el cupo se libera)."""
    rep = request_ok(req.api, g.gid)
    assert rep["status"] == "done"
    r = post_report(req.api, g.gid)
    assert r.status_code == 202, r.text
    wait_report(req.api, r.json()["id"])


# --- auditoría ---


def test_graph_report_audited_only_after_download_with_matching_sha(g, gcase, req, admin):
    """F4b-05: `graph.report` solo aparece al descargar y su SHA-256 es el de los bytes; la 2.ª descarga no duplica."""
    mark = AuditMark(admin, gcase["id"], "graph.report")
    rep = request_ok(req.api, g.gid)
    assert mark.new() == []
    r = get_file(req.api, rep["id"])
    assert r.status_code == 200
    get_file(req.api, rep["id"])
    es = mark.new()
    assert len(es) == 1, es
    blob = entries_text(es)
    assert sha(r.content) in blob and str(len(r.content)) in blob
    for needle in ("core.pdf", "graph", "confidential", "es", str(rep["entities"])):
        assert needle in blob, needle
    assert es[0]["actor"] == req.username


def test_rejected_report_requests_leave_no_graph_report(g, gcase, req, viewer, admin):
    """F4b-05: 403/404/409 no dejan `graph.report`."""
    mark = AuditMark(admin, gcase["id"], "graph.report")
    post_report(viewer.api, g.gid)
    post_report(req.api, g.gid, {"format": "core.nope"})
    assert mark.new() == []


def test_undownloaded_report_not_audited(g, gcase, req, admin):
    """F4b-05: un informe terminado y no descargado no se audita como exportación."""
    mark = AuditMark(admin, gcase["id"], "graph.report")
    request_ok(req.api, g.gid)
    assert mark.new() == []


# --- F4b-03: imagen ---


def test_image_export_audit_details(g, gcase, analyst, admin):
    """F4b-03: `graph.export_image` guarda formato, alcance, entidades, leyenda y graph_id, y el actor."""
    mark = AuditMark(admin, gcase["id"], "graph.export_image")
    for fmt, scope, n, leg in (("png", "graph", 7, True), ("svg", "view", 0, False)):
        assert (
            post_image(
                analyst.api, g.gid, format=fmt, scope=scope, entities=n, legend=leg
            ).status_code
            == 201
        )
    es = mark.new()
    assert len(es) == 2
    by_fmt = {e["details"]["format"]: e for e in es}
    assert by_fmt["png"]["details"] == {
        "format": "png",
        "scope": "graph",
        "entities": 7,
        "legend": True,
        "graph_id": g.gid,
    }
    assert by_fmt["svg"]["details"]["scope"] == "view" and by_fmt["svg"]["details"]["entities"] == 0
    assert by_fmt["png"]["actor"] == analyst.username


def test_image_export_audit_actor_is_viewer(g, gcase, analyst, make_user, admin):
    """F4b-03: la imagen de un viewer queda auditada a su nombre."""
    v = member(make_user, analyst, gcase["id"], "viewer", "viewer")
    mark = AuditMark(admin, gcase["id"], "graph.export_image")
    assert post_image(v.api, g.gid).status_code == 201
    es = mark.new()
    assert [e["actor"] for e in es] == [v.username]


def test_failed_image_export_not_audited(g, gcase, analyst, make_user, admin):
    """F4b-03: un anuncio rechazado (422, 404, 401) no deja `graph.export_image`."""
    out = make_user("analyst")
    mark = AuditMark(admin, gcase["id"], "graph.export_image")
    post_image(analyst.api, g.gid, format="gif")
    post_image(analyst.api, g.gid, entities=-1)
    post_image(out.api, g.gid)
    g.api.post(f"/api/graphs/{g.gid}/image-exports", json={}, cookie=None)
    assert mark.new() == []


def test_image_export_in_removed_membership_is_404(g, gcase, analyst, make_user):
    """F4b-03: un miembro expulsado del caso ya no anuncia imágenes (404)."""
    u = member(make_user, analyst, gcase["id"], "viewer", "viewer")
    assert post_image(u.api, g.gid).status_code == 201
    analyst.api.delete(f"/api/cases/{gcase['id']}/members/{u.id}")
    assert post_image(u.api, g.gid).status_code == 404
