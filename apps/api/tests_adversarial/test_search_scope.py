"""F3b-02: alcance de la búsqueda global (membresía, casos cerrados, admin, fugas, tope de 50)."""

import secrets

import pytest
from f3b_helpers import hits, search, values
from graph_helpers import G, ent
from helpers import add_member


def tok():
    return "zq" + secrets.token_hex(5)


@pytest.fixture
def mkcase(make_case, analyst):
    """Caso nuevo del analyst con un grafo propio; devuelve (caso, G)."""

    def _mk(owner=None):
        owner = owner or analyst
        c = make_case(owner)
        r = owner.api.post(f"/api/cases/{c['id']}/graphs", json={"name": f"s-{tok()}"})
        assert r.status_code == 201, r.text
        return c, G(owner.api, c["id"], r.json()["id"])

    return _mk


def seed(g, t, n=1):
    g.add(*(ent(f"e{i}", "rastro.Phrase", f"dato {t} {i}") for i in range(n)))


# ---- membresía ----------------------------------------------------------------------------------


def test_non_member_sees_nothing(mkcase, analyst2):
    """F3b-02: quien no es miembro recibe 200 con lista vacía, sin rastro del caso ajeno."""
    c, g = mkcase()
    t = tok()
    seed(g, t)
    r = search(analyst2.api, t)
    assert r.status_code == 200 and r.json() == {"results": [], "truncated": False}
    assert c["id"] not in r.text and c["name"] not in r.text


def test_admin_non_member_sees_nothing(mkcase, admin):
    """F3b-02: un admin que no es miembro no ve nada (aunque sí pueda leer el grafo por F0)."""
    _, g = mkcase()
    t = tok()
    seed(g, t)
    assert values(search(admin, t)) == []


def test_admin_member_sees_case(mkcase, admin, admin_me, analyst):
    """F3b-02: el admin, siendo miembro, sí lo ve."""
    c, g = mkcase()
    t = tok()
    seed(g, t)
    add_member(analyst.api, c["id"], admin_me["id"], "viewer")
    assert len(values(search(admin, t))) == 1


@pytest.mark.parametrize("role", ["viewer", "editor", "owner"])
def test_every_case_role_finds(mkcase, analyst, make_user, role):
    """F3b-02: cualquier rol de caso busca."""
    c, g = mkcase()
    t = tok()
    seed(g, t)
    u = make_user("analyst")
    add_member(analyst.api, c["id"], u.id, role)
    assert len(values(search(u.api, t))) == 1


@pytest.mark.parametrize("grole", ["viewer", "auditor"])
def test_global_viewer_and_auditor_members_find(mkcase, analyst, make_user, grole):
    """F3b-02: rol global viewer o auditor, siendo miembro, también (la búsqueda no cambia nada)."""
    c, g = mkcase()
    t = tok()
    seed(g, t)
    u = make_user(grole)
    add_member(analyst.api, c["id"], u.id, "editor")
    assert len(values(search(u.api, t))) == 1


def test_global_auditor_not_member_sees_nothing(mkcase, make_user):
    """F3b-02: el auditor global lee la auditoría, no los casos: sin pertenencia, nada."""
    _, g = mkcase()
    t = tok()
    seed(g, t)
    a = make_user("auditor")
    assert values(search(a.api, t)) == []


def test_removed_member_stops_seeing(mkcase, analyst, make_user):
    """F3b-02: al quitar la pertenencia, el caso deja de salir."""
    c, g = mkcase()
    t = tok()
    seed(g, t)
    u = make_user("analyst")
    add_member(analyst.api, c["id"], u.id, "viewer")
    assert values(search(u.api, t))
    r = analyst.api.delete(f"/api/cases/{c['id']}/members/{u.id}")
    assert r.status_code in (200, 204), r.text
    assert values(search(u.api, t)) == []


def test_only_own_cases_among_several(mkcase, analyst, analyst2):
    """F3b-02: con el mismo texto en dos casos de dueños distintos, cada uno ve solo el suyo."""
    t = tok()
    c1, g1 = mkcase(analyst)
    c2, g2 = mkcase(analyst2)
    seed(g1, t)
    seed(g2, t)
    r1 = hits(search(analyst.api, t))
    r2 = hits(search(analyst2.api, t))
    assert {h["case_id"] for h in r1} == {c1["id"]}
    assert {h["case_id"] for h in r2} == {c2["id"]}
    assert {h["entity_id"] for h in r1}.isdisjoint({h["entity_id"] for h in r2})


def test_results_group_several_cases_for_member(mkcase, analyst, make_user):
    """F3b-02: un miembro de dos casos recibe resultados de los dos."""
    t = tok()
    c1, g1 = mkcase()
    c2, g2 = mkcase()
    seed(g1, t)
    seed(g2, t)
    u = make_user("analyst")
    add_member(analyst.api, c1["id"], u.id, "viewer")
    add_member(analyst.api, c2["id"], u.id, "viewer")
    assert {h["case_id"] for h in hits(search(u.api, t))} == {c1["id"], c2["id"]}


def test_no_other_users_data_in_response(mkcase, analyst, analyst2):
    """F3b-02: nada de usuarios, miembros o ids de otros casos en la respuesta."""
    t = tok()
    c1, g1 = mkcase(analyst)
    c2, g2 = mkcase(analyst2)
    seed(g1, t)
    seed(g2, t)
    r = search(analyst.api, t)
    for leak in (c2["id"], g2.gid, c2["name"], analyst2.username, analyst2.id):
        assert leak not in r.text


def test_similar_other_case_value_not_leaked(mkcase, analyst, analyst2):
    """F3b-02: un valor casi igual en un caso ajeno (similitud de trigramas) tampoco aparece."""
    t = tok()
    _, g1 = mkcase(analyst)
    _, g2 = mkcase(analyst2)
    g1.add(ent("a", "rastro.Phrase", f"{t}-propio"))
    g2.add(ent("a", "rastro.Phrase", f"{t}-ajeno"))
    vs = values(search(analyst.api, f"{t}-propio"))
    assert f"{t}-propio" in vs and f"{t}-ajeno" not in vs


# ---- estado del caso ----------------------------------------------------------------------------


@pytest.mark.parametrize("status", ["closed", "archived"])
def test_closed_case_excluded(mkcase, analyst, status):
    """F3b-02: solo casos abiertos: un caso cerrado o archivado no sale."""
    c, g = mkcase()
    t = tok()
    seed(g, t)
    assert len(values(search(analyst.api, t))) == 1
    r = analyst.api.patch(f"/api/cases/{c['id']}", json={"status": status})
    assert r.status_code == 200, r.text
    assert values(search(analyst.api, t)) == []


def test_reopened_case_found_again(mkcase, analyst):
    """F3b-02: al reabrir el caso, vuelve a salir."""
    c, g = mkcase()
    t = tok()
    seed(g, t)
    analyst.api.patch(f"/api/cases/{c['id']}", json={"status": "closed"})
    assert values(search(analyst.api, t)) == []
    r = analyst.api.patch(f"/api/cases/{c['id']}", json={"status": "open"})
    if r.status_code != 200:
        pytest.skip(f"no se puede reabrir: {r.status_code}")
    assert len(values(search(analyst.api, t))) == 1


def test_closed_case_excluded_for_owner_and_others_only_open_remain(mkcase, analyst):
    """F3b-02: con un caso abierto y otro cerrado con el mismo texto, solo sale el abierto."""
    t = tok()
    c1, g1 = mkcase()
    c2, g2 = mkcase()
    seed(g1, t)
    seed(g2, t)
    analyst.api.patch(f"/api/cases/{c2['id']}", json={"status": "closed"})
    assert {h["case_id"] for h in hits(search(analyst.api, t))} == {c1["id"]}


def test_deleted_case_not_found(mkcase, analyst, admin):
    """F3b-02: un caso borrado no sale."""
    c, g = mkcase()
    t = tok()
    seed(g, t)
    r = analyst.api.delete(f"/api/cases/{c['id']}", params={"confirm": c["name"]})
    assert r.status_code == 204, r.text
    assert values(search(analyst.api, t)) == []


# ---- tope de 50 -------------------------------------------------------------------------------------


def test_cap_50_truncated(mkcase, analyst):
    """F3b-02: más de 50 coincidencias, 50 resultados con `truncated` true, ordenados por score."""
    c, g = mkcase()
    t = tok()
    g.add(*(ent(f"e{i}", "rastro.Phrase", f"{t}-{i:03d}") for i in range(60)))
    body = search(analyst.api, t).json()
    assert len(body["results"]) == 50 and body["truncated"] is True
    s = [h["score"] for h in body["results"]]
    assert s == sorted(s, reverse=True)
    assert len({h["entity_id"] for h in body["results"]}) == 50


def test_exactly_50_not_truncated(mkcase, analyst):
    """F3b-02: justo 50 coincidencias, 50 resultados y `truncated` false."""
    c, g = mkcase()
    t = tok()
    g.add(*(ent(f"e{i}", "rastro.Phrase", f"{t}-{i:03d}") for i in range(50)))
    body = search(analyst.api, t).json()
    assert len(body["results"]) == 50 and body["truncated"] is False


def test_51_truncated(mkcase, analyst):
    """F3b-02: 51 coincidencias, 50 resultados y `truncated` true."""
    c, g = mkcase()
    t = tok()
    g.add(*(ent(f"e{i}", "rastro.Phrase", f"{t}-{i:03d}") for i in range(51)))
    body = search(analyst.api, t).json()
    assert len(body["results"]) == 50 and body["truncated"] is True


def test_cap_applies_across_cases(mkcase, analyst, make_user):
    """F3b-02: el tope de 50 es global, no por caso."""
    t = tok()
    u = make_user("analyst")
    for _ in range(2):
        c, g = mkcase()
        g.add(*(ent(f"e{i}", "rastro.Phrase", f"{t}-{i:03d}") for i in range(30)))
        add_member(analyst.api, c["id"], u.id, "viewer")
    body = search(u.api, t).json()
    assert len(body["results"]) == 50 and body["truncated"] is True


def test_limit_param_cannot_raise_cap(mkcase, analyst):
    """F3b-02: parámetros como `limit` no suben el tope."""
    c, g = mkcase()
    t = tok()
    g.add(*(ent(f"e{i}", "rastro.Phrase", f"{t}-{i:03d}") for i in range(60)))
    r = analyst.api.get("/api/search", params={"q": t, "limit": 500, "offset": 0})
    assert r.status_code in (200, 422)
    if r.status_code == 200:
        assert len(r.json()["results"]) <= 50
