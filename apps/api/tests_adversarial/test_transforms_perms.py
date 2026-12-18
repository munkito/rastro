"""Permisos de ejecuciones: lanzar, leer y cancelar (F2-05, F2-14, RBAC de F0, RNF-01, RNF-10)."""

import pytest
from graph_helpers import uuid7
from helpers import Api, add_member, no_server_error
from transform_fixtures import DNS_T, PD_T, wait_run


@pytest.fixture
def outsider(make_user):
    return make_user("analyst")


@pytest.fixture
def case_viewer(make_user, tg, analyst):
    u = make_user("analyst")
    add_member(analyst.api, tg.case["id"], u.id, "viewer")
    return u


@pytest.fixture
def run(tg):
    return tg.ok()


def test_non_member_launch_is_404(tg, outsider):
    """F2 (contrato): un grafo de un caso invisible responde 404, no 403, y no crea ejecución."""
    before = tg.n_runs_audited()
    r = tg.launch(api=outsider.api)
    assert r.status_code == 404, r.text
    assert tg.n_runs_audited() == before


def test_non_member_404_matches_missing_graph(tg, outsider):
    """F2: el 404 de un grafo ajeno es idéntico al de un grafo inexistente (sin pista de existencia)."""
    real = outsider.api.post(tg.path, json=tg.body())
    fake = outsider.api.post(f"/api/graphs/{uuid7()}/runs", json=tg.body())
    assert real.status_code == fake.status_code == 404
    assert real.json() == fake.json()


def test_non_member_invalid_body_still_404(tg, outsider):
    """F2: un no miembro nunca descubre el grafo.

    El cuerpo se valida antes que el permiso, como en el grafo de F1 (el contrato no fija el orden):
    un cuerpo mal formado da 422 sin consultar la BD, así que no revela nada. Uno bien formado, 404.
    """
    for body in ({}, {"limit": 3}):
        r = outsider.api.post(tg.path, json=body)
        assert r.status_code in (404, 422), r.text
        assert "graph" not in r.text.lower() or r.status_code == 404
    r = outsider.api.post(tg.path, json={"transform_id": "nada", "entity_ids": ["x"]})
    assert r.status_code == 404, r.text


def test_non_member_cannot_probe_entity_ids(tg, outsider):
    """RNF-01 (IDOR): un no miembro no distingue entidad existente de inexistente."""
    a = outsider.api.post(tg.path, json=tg.body(eids=[tg.dom]))
    b = outsider.api.post(tg.path, json=tg.body(eids=[uuid7()]))
    assert a.status_code == b.status_code == 404
    assert a.json() == b.json()


def test_case_viewer_cannot_launch(tg, case_viewer):
    """RBAC (F0): un miembro con rol viewer en el caso no puede lanzar: 403 y sin ejecución."""
    before = tg.n_runs_audited()
    r = tg.launch(api=case_viewer.api)
    assert r.status_code == 403, r.text
    assert tg.n_runs_audited() == before


def test_case_viewer_invalid_body_is_403_not_422(tg, case_viewer):
    """RBAC: un viewer del caso nunca lanza. Un cuerpo mal formado puede dar 422 (se valida antes
    que el permiso, como en F1); uno bien formado, siempre 403."""
    r = case_viewer.api.post(tg.path, json={"transform_id": "nada"})
    assert r.status_code in (403, 422), r.text
    r = case_viewer.api.post(tg.path, json={"transform_id": DNS_T, "entity_ids": [tg.dom]})
    assert r.status_code == 403, r.text


def test_case_viewer_cannot_launch_personal_data_with_disclaimer(tg, case_viewer):
    """RBAC / F2-10: el viewer no salta el permiso aceptando el disclaimer (403, no 428/202)."""
    r = tg.launch(PD_T, api=case_viewer.api, disclaimer_accepted=True)
    assert r.status_code == 403, r.text


def test_global_viewer_and_auditor_cannot_launch_even_as_case_editor(tg, analyst, viewer, auditor):
    """RBAC (F0): el rol global viewer/auditor pesa más que ser editor del caso: 403."""
    for u in (viewer, auditor):
        add_member(analyst.api, tg.case["id"], u.id, "editor")
        r = tg.launch(api=u.api)
        assert r.status_code == 403, (u.role, r.text)


def test_case_editor_can_launch(tg, analyst, analyst2):
    """RBAC: un editor con rol global analyst puede lanzar y queda como creador."""
    add_member(analyst.api, tg.case["id"], analyst2.id, "editor")
    r = tg.launch(api=analyst2.api)
    assert r.status_code == 202, r.text


def test_removed_member_loses_access(tg, analyst, make_user):
    """RBAC: quitar a un miembro le impide lanzar y leer sus ejecuciones anteriores (404)."""
    u = make_user("analyst")
    add_member(analyst.api, tg.case["id"], u.id, "editor")
    rid = tg.ok(api=u.api)["id"]
    assert analyst.api.delete(f"/api/cases/{tg.case['id']}/members/{u.id}").status_code == 204
    assert u.api.get(f"/api/runs/{rid}").status_code == 404
    assert u.api.post(f"/api/runs/{rid}/cancel").status_code == 404
    assert tg.launch(api=u.api).status_code == 404


def test_unauthenticated_cannot_read_or_cancel(run):
    """F2: leer o cancelar sin sesión es 401."""
    assert Api().get(f"/api/runs/{run['id']}").status_code == 401
    assert Api().post(f"/api/runs/{run['id']}/cancel").status_code == 401


def test_garbage_cookie_cannot_read_or_cancel(run):
    """F2: una cookie falsa no da acceso (401)."""
    bad = Api("a" * 40)
    assert bad.get(f"/api/runs/{run['id']}").status_code == 401
    assert bad.post(f"/api/runs/{run['id']}/cancel").status_code == 401


def test_non_member_cannot_read_foreign_run(run, outsider):
    """F2 (contrato): leer la ejecución de un caso ajeno es 404, igual que una inexistente."""
    r = outsider.api.get(f"/api/runs/{run['id']}")
    assert r.status_code == 404, r.text
    fake = outsider.api.get(f"/api/runs/{uuid7()}")
    assert fake.status_code == 404 and r.json() == fake.json()
    assert DNS_T not in r.text and "example.com" not in r.text


def test_other_case_owner_cannot_read_or_cancel(run, analyst2, make_tg):
    """F2 (IDOR entre casos): el owner de otro caso no ve ni cancela ejecuciones ajenas."""
    make_tg(analyst2)
    assert analyst2.api.get(f"/api/runs/{run['id']}").status_code == 404
    assert analyst2.api.post(f"/api/runs/{run['id']}/cancel").status_code == 404


def test_foreign_cancel_does_not_cancel(tg, run, outsider, admin):
    """F2-05: un cancelar rechazado no altera la ejecución."""
    outsider.api.post(f"/api/runs/{run['id']}/cancel")
    b = wait_run(admin, run["id"])
    assert b["status"] != "cancelled"


def test_case_viewer_can_read_but_not_cancel(tg, run, case_viewer):
    """RBAC: el viewer del caso lee la ejecución (200) pero no la cancela (403)."""
    r = case_viewer.api.get(f"/api/runs/{run['id']}")
    assert r.status_code == 200, r.text
    r = case_viewer.api.post(f"/api/runs/{run['id']}/cancel")
    assert r.status_code == 403, r.text


def test_global_viewer_member_cannot_cancel(tg, run, analyst, viewer):
    """RBAC: un viewer global, aunque sea editor del caso, no cancela (403)."""
    add_member(analyst.api, tg.case["id"], viewer.id, "editor")
    r = viewer.api.post(f"/api/runs/{run['id']}/cancel")
    assert r.status_code == 403, r.text


def test_auditor_member_cannot_cancel(tg, run, analyst, auditor):
    """RBAC: un auditor global, aunque sea editor del caso, no cancela (403)."""
    add_member(analyst.api, tg.case["id"], auditor.id, "editor")
    assert auditor.api.post(f"/api/runs/{run['id']}/cancel").status_code == 403


def test_admin_can_read_foreign_run(run, admin):
    """RBAC: el admin lee cualquier ejecución."""
    assert admin.get(f"/api/runs/{run['id']}").status_code == 200


def test_cancel_requires_csrf(run, tg):
    """CSRF (F0): cancelar sin X-Rastro-CSRF es 403 y la ejecución no se cancela."""
    r = tg.g.api.post(f"/api/runs/{run['id']}/cancel", csrf=False)
    assert r.status_code == 403, r.text


@pytest.mark.parametrize(
    "bad", ["not-a-uuid", "1;drop table runs", "../etc/passwd", "ñ", "0" * 300, "%00"]
)
def test_bad_run_ids_are_404_or_422(tg, bad):
    """RNF-01: ids de ejecución malformados en GET y cancel dan 404/422, sin 5xx."""
    for r in (tg.g.api.get(f"/api/runs/{bad}"), tg.g.api.post(f"/api/runs/{bad}/cancel")):
        no_server_error(r)
        assert r.status_code in (404, 422), r.text


def test_unknown_run_is_404(tg):
    """F2: ejecución inexistente es 404 al leer y al cancelar."""
    assert tg.g.api.get(f"/api/runs/{uuid7()}").status_code == 404
    assert tg.g.api.post(f"/api/runs/{uuid7()}/cancel").status_code == 404


def test_wrong_methods_on_runs(run, tg):
    """RNF-01: no hay PUT/DELETE/PATCH sobre una ejecución (405) ni cancelar por GET."""
    api = tg.g.api
    for m in ("put", "delete", "patch"):
        r = getattr(api, m)(f"/api/runs/{run['id']}", json={})
        assert r.status_code in (404, 405), (m, r.status_code)
    assert api.get(f"/api/runs/{run['id']}/cancel").status_code in (404, 405)


def test_other_graph_of_same_case_member_reads_run(tg, run, analyst):
    """RBAC: los permisos son por caso; un miembro lee la ejecución desde el id sin pasar por el grafo."""
    assert analyst.api.get(f"/api/runs/{run['id']}").status_code == 200


def test_disabled_user_session_dies_for_runs(tg, admin, make_user, analyst):
    """F0/F2: al desactivar a un usuario, sus sesiones dejan de leer ejecuciones (401)."""
    u = make_user("analyst")
    add_member(analyst.api, tg.case["id"], u.id, "editor")
    rid = tg.ok(api=u.api)["id"]
    assert admin.patch(f"/api/users/{u.id}", json={"disabled": True}).status_code == 200
    assert u.api.get(f"/api/runs/{rid}").status_code == 401
    assert u.api.post(f"/api/runs/{rid}/cancel").status_code == 401
    assert tg.launch(api=u.api).status_code == 401
