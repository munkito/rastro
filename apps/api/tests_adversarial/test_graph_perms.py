"""Permisos de las rutas del grafo (F1.md §0, F0.md RBAC, RNF-01, RNF-10)."""

import pytest
from graph_helpers import NIL, add_ents, ent, uuid7
from helpers import CSRF, Api, add_member, client, no_server_error

BAD_IDS = [
    "not-a-uuid",
    "1;drop table graphs",
    "%00",
    "0" * 300,
    "..%2f..%2fetc",
    "' OR '1'='1",
    "99999999999999999999999999",
    "{}",
    "ñandú",
    "%F0%9F%98%80",
    "-1",
    "null",
]


def _snapshot(g):
    st = g.state()
    return st["version"], len(st["entities"]), len(g.committed(0)[0])


@pytest.fixture
def outsider(make_user):
    return make_user("analyst")


def test_non_member_gets_404_everywhere(g, outsider):
    g.add(ent("a", "rastro.Domain", "secreto.com"))
    r = outsider.api.get(f"/api/graphs/{g.gid}/state")
    assert r.status_code == 404, r.text
    r = outsider.api.get(f"/api/graphs/{g.gid}/ops", params={"since": 0})
    assert r.status_code == 404, r.text
    r = outsider.api.post(
        f"/api/graphs/{g.gid}/ops",
        json={"base_version": 1, "ops": [add_ents(ent("b", "rastro.Domain", "x.com"))]},
    )
    assert r.status_code == 404, r.text
    assert "secreto" not in r.text


def test_non_member_404_is_indistinguishable_from_missing_graph(g, outsider):
    real = outsider.api.get(f"/api/graphs/{g.gid}/state")
    fake = outsider.api.get(f"/api/graphs/{uuid7()}/state")
    assert real.status_code == fake.status_code == 404
    assert real.json() == fake.json()


def test_non_member_cannot_write_even_with_valid_body(g, outsider):
    before = _snapshot(g)
    body = {"base_version": before[0], "ops": [add_ents(ent("b", "rastro.Domain", "x.com"))]}
    assert outsider.api.post(f"/api/graphs/{g.gid}/ops", json=body).status_code == 404
    assert _snapshot(g) == before


def test_non_member_with_invalid_body_still_404(g, outsider):
    r = outsider.api.post(f"/api/graphs/{g.gid}/ops", json={"basura": 1})
    assert r.status_code == 404, r.text


def test_admin_non_member_can_read(g, admin):
    g.add(ent("a", "rastro.Domain", "admin-ve.com"))
    r = admin.get(f"/api/graphs/{g.gid}/state")
    assert r.status_code == 200
    assert len(r.json()["entities"]) == 1


def test_case_viewer_reads_but_cannot_write(g, gcase, analyst, make_user):
    v = make_user("analyst")
    add_member(analyst.api, gcase["id"], v.id, "viewer")
    g.add(ent("a", "rastro.Domain", "lectura.com"))
    assert v.api.get(f"/api/graphs/{g.gid}/state").status_code == 200
    assert v.api.get(f"/api/graphs/{g.gid}/ops", params={"since": 0}).status_code == 200
    before = _snapshot(g)
    r = v.api.post(
        f"/api/graphs/{g.gid}/ops",
        json={"base_version": before[0], "ops": [add_ents(ent("b", "rastro.Domain", "no.com"))]},
    )
    assert r.status_code == 403, r.text
    assert _snapshot(g) == before


def test_case_viewer_cannot_write_with_invalid_body(g, gcase, analyst, make_user):
    v = make_user("analyst")
    add_member(analyst.api, gcase["id"], v.id, "viewer")
    r = v.api.post(f"/api/graphs/{g.gid}/ops", json={"x": 1})
    assert r.status_code == 403, r.text


def test_case_viewer_cannot_replay_known_op_id(g, gcase, analyst, make_user):
    v = make_user("analyst")
    add_member(analyst.api, gcase["id"], v.id, "viewer")
    o = add_ents(ent("a", "rastro.Domain", "idem.com"))
    g.ok([o])
    r = v.api.post(f"/api/graphs/{g.gid}/ops", json={"base_version": g.version, "ops": [o]})
    assert r.status_code == 403, r.text


@pytest.mark.parametrize("who", ["globalviewer", "auditor"])
def test_global_role_limits_beat_case_editor(g, team, who):
    u = team[who]
    g.add(ent("a", "rastro.Domain", "x.com"))
    assert u.api.get(f"/api/graphs/{g.gid}/state").status_code == 200
    before = _snapshot(g)
    r = u.api.post(
        f"/api/graphs/{g.gid}/ops",
        json={"base_version": before[0], "ops": [add_ents(ent("b", "rastro.Domain", "y.com"))]},
    )
    assert r.status_code == 403, r.text
    assert _snapshot(g) == before


def test_case_editor_can_write_and_is_author(g, team):
    ed = team["editor"]
    r = ed.api.post(
        f"/api/graphs/{g.gid}/ops",
        json={"base_version": 0, "ops": [add_ents(ent("a", "rastro.Domain", "ed.com"))]},
    )
    assert r.status_code == 200, r.text
    ops, _ = g.committed(0)
    assert ops[-1]["author"] == ed.username
    assert ops[-1]["author_kind"] == "user"


def test_removed_member_loses_access(g, gcase, analyst, make_user):
    u = make_user("analyst")
    add_member(analyst.api, gcase["id"], u.id, "editor")
    assert u.api.get(f"/api/graphs/{g.gid}/state").status_code == 200
    assert analyst.api.delete(f"/api/cases/{gcase['id']}/members/{u.id}").status_code == 204
    assert u.api.get(f"/api/graphs/{g.gid}/state").status_code == 404
    r = u.api.post(
        f"/api/graphs/{g.gid}/ops",
        json={"base_version": 0, "ops": [add_ents(ent("a", "rastro.Domain", "z.com"))]},
    )
    assert r.status_code == 404


def test_member_downgraded_to_viewer_cannot_write(g, gcase, analyst, make_user):
    u = make_user("analyst")
    add_member(analyst.api, gcase["id"], u.id, "editor")
    add_member(analyst.api, gcase["id"], u.id, "viewer")
    r = u.api.post(
        f"/api/graphs/{g.gid}/ops",
        json={"base_version": 0, "ops": [add_ents(ent("a", "rastro.Domain", "z.com"))]},
    )
    assert r.status_code == 403, r.text


def test_missing_csrf_on_post_rejected(g):
    r = g.api.post(
        f"/api/graphs/{g.gid}/ops",
        csrf=False,
        json={"base_version": 0, "ops": [add_ents(ent("a", "rastro.Domain", "c.com"))]},
    )
    assert r.status_code == 403
    assert r.json() == {"detail": "csrf"}
    assert g.version_now() == 0


@pytest.mark.parametrize("value", ["0", "true", "", "yes", "11"])
def test_wrong_csrf_values_rejected(g, value):
    r = g.api.post(
        f"/api/graphs/{g.gid}/ops",
        csrf=False,
        headers={"X-Rastro-CSRF": value},
        json={"base_version": 0, "ops": [add_ents(ent("a", "rastro.Domain", "c.com"))]},
    )
    assert r.status_code == 403, r.text
    assert g.version_now() == 0


def test_csrf_check_before_validation_and_permission(g, team):
    r = team["globalviewer"].api.post(f"/api/graphs/{g.gid}/ops", csrf=False, json={"x": 1})
    assert r.status_code == 403
    assert r.json() == {"detail": "csrf"}


def test_unauthenticated_requests_401(g):
    anon = Api(None)
    assert anon.get(f"/api/graphs/{g.gid}/state").status_code == 401
    assert anon.get(f"/api/graphs/{g.gid}/ops").status_code == 401
    r = anon.post(f"/api/graphs/{g.gid}/ops", json={"base_version": 0, "ops": []})
    assert r.status_code == 401
    assert anon.get("/api/catalog/entity-types").status_code == 401


def test_garbage_cookie_401(g):
    for ck in ["x", "A" * 5000, "../../etc", "'; --"]:
        r = Api(ck).get(f"/api/graphs/{g.gid}/state")
        assert r.status_code == 401, (ck, r.status_code)


def test_logged_out_session_cannot_write(g, analyst):
    u = analyst.relogin()
    assert u.get(f"/api/graphs/{g.gid}/state").status_code == 200
    assert u.post("/api/auth/logout").status_code == 204
    r = u.post(
        f"/api/graphs/{g.gid}/ops",
        json={"base_version": 0, "ops": [add_ents(ent("a", "rastro.Domain", "q.com"))]},
    )
    assert r.status_code == 401


@pytest.mark.parametrize("bad", BAD_IDS)
@pytest.mark.parametrize("suffix", ["state", "ops"])
def test_malformed_graph_ids_do_not_500_get(g, bad, suffix):
    r = g.api.get(f"/api/graphs/{bad}/{suffix}")
    no_server_error(r)
    assert r.status_code in (404, 422, 400, 405), r.status_code


@pytest.mark.parametrize("bad", BAD_IDS)
def test_malformed_graph_ids_do_not_500_post(g, bad):
    r = g.api.post(
        f"/api/graphs/{bad}/ops",
        json={"base_version": 0, "ops": [add_ents(ent("a", "rastro.Domain", "q.com"))]},
    )
    no_server_error(r)
    assert r.status_code in (404, 422, 400, 405)


def test_nil_uuid_graph_404(g):
    assert g.api.get(f"/api/graphs/{NIL}/state").status_code == 404


def test_wrong_methods_on_graph_routes(g):
    for m in ("PUT", "PATCH", "DELETE"):
        r = g.api.request(m, f"/api/graphs/{g.gid}/ops", json={})
        no_server_error(r)
        assert r.status_code in (404, 405)
    r = g.api.request("DELETE", f"/api/graphs/{g.gid}/state")
    assert r.status_code in (404, 405)


def test_post_on_state_not_allowed(g):
    r = g.api.post(f"/api/graphs/{g.gid}/state", json={"version": 5, "entities": [], "links": []})
    assert r.status_code in (404, 405)
    assert g.version_now() == 0


def test_state_of_deleted_graph_is_404(gcase, analyst):
    r = analyst.api.post(f"/api/cases/{gcase['id']}/graphs", json={"name": "efimero"})
    gid = r.json()["id"]
    assert analyst.api.delete(f"/api/graphs/{gid}").status_code == 204
    assert analyst.api.get(f"/api/graphs/{gid}/state").status_code == 404
    r = analyst.api.post(
        f"/api/graphs/{gid}/ops",
        json={"base_version": 0, "ops": [add_ents(ent("a", "rastro.Domain", "q.com"))]},
    )
    assert r.status_code == 404


def test_catalog_unknown_icon_404_and_public_cache_headers(g):
    r = g.api.get("/api/catalog/icons/rastro.NoExiste.svg")
    assert r.status_code == 404
    r = g.api.get("/api/catalog/icons/rastro.Domain.svg")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("image/svg+xml")
    assert "max-age=86400" in r.headers.get("cache-control", "")
    assert "<script" not in r.text.lower()


def test_catalog_icon_path_traversal(g):
    for p in ["..%2f..%2f..%2fetc%2fpasswd", "%2e%2e/%2e%2e/x", "rastro.Domain.svg/../../x"]:
        r = client().get(
            f"/api/catalog/icons/{p}.svg",
            headers={**CSRF, "Cookie": f"rastro_session={g.api.cookie}"},
        )
        no_server_error(r)
        assert r.status_code in (404, 400, 422)
