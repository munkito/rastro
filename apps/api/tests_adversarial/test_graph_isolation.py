"""Aislamiento entre grafos y casos: ids ajenos nunca tocan el otro grafo (F1.md §3.1, RNF-01, IDOR)."""

import pytest
from graph_helpers import (
    G,
    add_ents,
    add_links,
    delete,
    ent,
    id_map,
    lnk,
    move,
    op,
    replay,
    upd,
    uuid7,
)
from helpers import case_payload


@pytest.fixture
def foreign(gcase, analyst2, make_user):
    """Un grafo de otro caso al que `analyst` NO tiene acceso (de analyst2)."""
    r = analyst2.api.post("/api/cases", json=case_payload())
    assert r.status_code == 201, r.text
    case = r.json()
    gid = analyst2.api.get(f"/api/cases/{case['id']}/graphs").json()[0]["id"]
    yield G(analyst2.api, case["id"], gid)
    analyst2.api.delete(f"/api/cases/{case['id']}", params={"confirm": case["name"]})


@pytest.fixture
def other_case_graph(analyst):
    """Un grafo de otro caso al que `analyst` SÍ tiene acceso."""
    r = analyst.api.post("/api/cases", json=case_payload())
    case = r.json()
    gid = analyst.api.get(f"/api/cases/{case['id']}/graphs").json()[0]["id"]
    yield G(analyst.api, case["id"], gid)
    analyst.api.delete(f"/api/cases/{case['id']}", params={"confirm": case["name"]})


def _victim(vg):
    ids, _ = vg.add(
        ent("a", "rastro.Domain", "victima.com", note="intacta", weight=7),
        ent("b", "rastro.Domain", "victima2.com"),
    )
    lid = id_map(vg.one(add_links(lnk("l", ids["a"], ids["b"], label="L"))))["l"]
    return ids["a"], ids["b"], lid


def _snap(vg):
    st = vg.state()
    return st["version"], st["entities"], st["links"], len(vg.committed(0)[0])


def _attacks(a, b, lid, mine):
    return {
        "update_entity": [upd(a, weight=1, note="hackeada", value="pwn.com")],
        "update_entity_type": [upd(a, type_id="rastro.Unknown")],
        "delete_entity": [delete([a])],
        "delete_link": [delete([], [lid])],
        "add_links_source": [add_links(lnk("x", a, mine))],
        "add_links_target": [add_links(lnk("x", mine, b))],
        "add_links_both": [add_links(lnk("x", a, b, label="otro"))],
        "move": [move((a, 999, 999))],
        "update_link": [op("update_link", {"id": lid, "set": {"label": "pwn"}})],
        "restore_entity": [
            op(
                "restore",
                {
                    "entities": [{"id": a, "type_id": "rastro.Domain", "value": "pwn.com"}],
                    "links": [],
                },
            )
        ],
        "delete_mixed": [delete([mine, b])],
    }


ATTACKS = list(_attacks("a", "b", "l", "m"))


@pytest.mark.parametrize("name", ATTACKS)
@pytest.mark.parametrize("kind", ["same_case_other_graph", "other_case_accessible", "no_access"])
def test_foreign_ids_never_touch_other_graph(g, g2, other_case_graph, foreign, name, kind):
    victim = {
        "same_case_other_graph": g2,
        "other_case_accessible": other_case_graph,
        "no_access": foreign,
    }[kind]
    a, b, lid = _victim(victim)
    mine_ids, _ = g.add(ent("m", "rastro.Domain", "mia.com"))
    snap = _snap(victim)
    my_before = _snap(g)
    batch = _attacks(a, b, lid, mine_ids["m"])[name]
    r = g.post(batch)
    assert r.status_code == 422, (name, kind, r.status_code, r.text[:300])
    assert _snap(victim) == snap, "el grafo ajeno cambió"
    assert _snap(g) == my_before, "la petición debería ser atómica"


@pytest.mark.parametrize(
    "name", ["update_entity", "delete_entity", "add_links_source", "move", "delete_link"]
)
def test_foreign_id_error_indistinguishable_from_random_id(g, g2, foreign, name):
    a, b, lid = _victim(foreign)
    mine_ids, _ = g.add(ent("m", "rastro.Domain", "mia.com"))
    r1 = g.post(_attacks(a, b, lid, mine_ids["m"])[name])
    fake = uuid7()
    r2 = g.post(_attacks(fake, uuid7(), uuid7(), mine_ids["m"])[name])
    assert r1.status_code == r2.status_code == 422
    t1 = [(d["loc"], d["type"], d["msg"]) for d in r1.json()["detail"]]
    t2 = [(d["loc"], d["type"], d["msg"]) for d in r2.json()["detail"]]
    assert t1 == t2, "la respuesta revela que el id existe en otro grafo"


def test_restore_of_id_existing_in_other_graph_is_already_exists(g, g2):
    a, _, _ = _victim(g2)
    victim_ent = g2.ents()[a]
    r = g.post([op("restore", {"entities": [victim_ent], "links": []})])
    assert r.status_code == 422 and "already_exists" in r.text
    assert a not in g.ents()
    assert g2.ents()[a] == victim_ent


def test_restore_of_id_existing_in_inaccessible_graph(g, foreign):
    a, _, _ = _victim(foreign)
    victim_ent = foreign.ents()[a]
    r = g.post([op("restore", {"entities": [victim_ent], "links": []})])
    assert r.status_code == 422 and "already_exists" in r.text
    assert a not in g.ents() and foreign.ents()[a] == victim_ent


def test_restore_link_with_foreign_entity_ids_rejected(g, g2):
    a, b, lid = _victim(g2)
    link = g2.links()[lid]
    r = g.post([op("restore", {"entities": [], "links": [dict(link, id=uuid7())]})])
    assert r.status_code == 422
    assert not g.links() and len(g2.links()) == 1


def test_restore_link_id_existing_in_other_graph(g, g2):
    ids, _ = g.add(ent("x", "rastro.Domain", "x.com"), ent("y", "rastro.Domain", "y.com"))
    _, _, lid = _victim(g2)
    link = dict(g2.links()[lid], source_id=ids["x"], target_id=ids["y"])
    r = g.post([op("restore", {"entities": [], "links": [link]})])
    assert r.status_code == 422, r.text[:300]
    assert g2.links()[lid]["label"] == "L" and not g.links()


def test_restore_with_foreign_provenance_id_rejected(g, g2):
    # Ajuste explicado: desde F1 v0.3 `restore` solo acepta estados
    # registrados en este grafo y toma la procedencia del registro. Se parte
    # de una entidad borrada de `g` y se le inyecta una procedencia ajena:
    # debe rechazarse (422, `unknown_provenance` o `not_restorable`) sin
    # crear nada, y una entidad de `g2` nunca se restaura en `g`.
    ids, _ = g.add(ent("p", "rastro.Domain", "p.com"))
    gone = g.one(delete([ids["p"]], []))["effects"][0]["before"]
    e = dict(gone, provenance=[{"id": uuid7()}])
    r = g.post([op("restore", {"entities": [e], "links": []})])
    assert r.status_code == 422
    assert "unknown_provenance" in r.text or "not_restorable" in r.text
    assert not g.ents()
    i2, _ = g2.add(ent("q", "rastro.Domain", "q.com"))
    r = g.post([op("restore", {"entities": [g2.ents()[i2["q"]]], "links": []})])
    assert r.status_code == 422 and not g.ents()


def test_same_value_in_two_graphs_never_merges_across(g, g2):
    ia, _ = g.add(ent("a", "rastro.Domain", "igual.com", note="g1"))
    ib, body = g2.add(ent("a", "rastro.Domain", "igual.com", note="g2"))
    assert ia["a"] != ib["a"]
    assert g.ents()[ia["a"]]["note"] == "g1" and g2.ents()[ib["a"]]["note"] == "g2"
    assert id_map(body["results"][0])["a"] == ib["a"]


def test_update_value_does_not_merge_with_other_graph(g, g2):
    g2.add(ent("a", "rastro.Domain", "x.com"))
    ids, _ = g.add(ent("b", "rastro.Domain", "y.com"))
    g.one(upd(ids["b"], value="x.com"))
    assert len(g.ents()) == 1 and len(g2.ents()) == 1
    assert next(iter(g.ents())) == ids["b"]


def test_ops_feed_contains_only_own_graph(g, g2):
    g.add(ent("a", "rastro.Domain", "a.com"))
    g2.add(ent("b", "rastro.Domain", "b.com"))
    ops, _ = g.committed(0)
    assert len(ops) == 1
    assert "b.com" not in str(ops)
    es, ls, _ = replay(g)
    assert [e["value"] for e in es.values()] == ["a.com"]


def test_tmp_id_namespace_does_not_leak_between_requests(g):
    g.add(ent("t", "rastro.Domain", "a.com"))
    ids, _ = g.add(ent("u", "rastro.Domain", "b.com"))
    r = g.post([add_links(lnk("l", "t", ids["u"]))])
    assert r.status_code == 422 and "not_found" in r.text


def test_op_id_uniqueness_is_per_graph_but_cannot_read_foreign_results(g, foreign):
    oid = uuid7()
    pl = {"entities": [ent("a", "rastro.Domain", "secreta.com")]}
    foreign.ok([op("add_entities", pl, oid)])
    r = g.post([op("add_entities", {"entities": [ent("z", "rastro.Domain", "mia.com")]}, oid)])
    assert r.status_code == 200
    assert "secreta" not in r.text
    assert [e["value"] for e in g.ents().values()] == ["mia.com"]


def test_delete_case_removes_graph_data(gcase, analyst, admin, make_user):
    r = analyst.api.post("/api/cases", json=case_payload())
    case = r.json()
    gid = analyst.api.get(f"/api/cases/{case['id']}/graphs").json()[0]["id"]
    gg = G(analyst.api, case["id"], gid)
    gg.add(ent("a", "rastro.Domain", "a.com"))
    assert (
        analyst.api.delete(f"/api/cases/{case['id']}", params={"confirm": case["name"]}).status_code
        == 204
    )
    assert analyst.api.get(f"/api/graphs/{gid}/state").status_code == 404
    assert admin.get(f"/api/graphs/{gid}/state").status_code == 404
    assert admin.get(f"/api/graphs/{gid}/ops").status_code == 404


def test_graph_ids_in_path_cannot_be_combined_with_body_graph_id(g, g2):
    r = g.api.post(
        g.path + "/ops",
        json={
            "base_version": 0,
            "graph_id": g2.gid,
            "ops": [add_ents(ent("a", "rastro.Domain", "a.com"))],
        },
    )
    assert r.status_code == 422 and not g2.ents() and not g.ents()
    r = g.post([add_ents(ent("a", "rastro.Domain", "a.com", graph_id=g2.gid))])
    assert r.status_code == 422 and not g2.ents()
