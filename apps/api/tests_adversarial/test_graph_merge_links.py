"""Fusión y enlaces: duplicados con count, reasignación al cambiar valor/tipo, autoenlaces (F1.md §3.1, §4.6)."""

import pytest
from graph_helpers import (
    add_ents,
    add_links,
    delete,
    ent,
    id_map,
    lnk,
    merged_flag,
    op,
    replay,
    upd,
)


def _doms(g, *vals):
    ids, _ = g.add(*[ent(f"t{i}", "rastro.Domain", v) for i, v in enumerate(vals)])
    return [ids[f"t{i}"] for i in range(len(vals))]


def test_duplicate_link_sums_count_and_returns_same_id(g):
    a, b = _doms(g, "a.com", "b.com")
    r1 = g.one(add_links(lnk("l1", a, b, label="x")))
    r2 = g.one(add_links(lnk("l2", a, b, label="x")))
    assert id_map(r1)["l1"] == id_map(r2)["l2"]
    assert merged_flag(r2, "l2") is True and merged_flag(r1, "l1") is False
    (lk,) = g.links().values()
    assert lk["count"] == 2


def test_duplicate_link_in_same_op(g):
    a, b = _doms(g, "a.com", "b.com")
    r = g.one(add_links(*[lnk(f"l{i}", a, b) for i in range(5)]))
    m = id_map(r)
    assert len(set(m.values())) == 1
    (lk,) = g.links().values()
    assert lk["count"] == 5
    ups = [e for e in r["effects"] if e["kind"] == "link_upsert"]
    assert len(ups) == 1 and ups[0]["before"] is None


def test_duplicate_link_across_ops_of_one_request(g):
    a, b = _doms(g, "a.com", "b.com")
    g.ok([add_links(lnk("l1", a, b)), add_links(lnk("l2", a, b))])
    assert next(iter(g.links().values()))["count"] == 2


def test_different_label_is_not_duplicate(g):
    a, b = _doms(g, "a.com", "b.com")
    g.one(add_links(lnk("l1", a, b, label="x"), lnk("l2", a, b, label="y"), lnk("l3", a, b)))
    assert len(g.links()) == 3


def test_reverse_direction_is_a_different_link(g):
    a, b = _doms(g, "a.com", "b.com")
    g.one(add_links(lnk("l1", a, b), lnk("l2", b, a)))
    assert len(g.links()) == 2


def test_duplicate_link_unions_properties(g):
    a, b = _doms(g, "a.com", "b.com")
    g.one(add_links(lnk("l1", a, b, properties={"p": 1, "q": "x"})))
    g.one(add_links(lnk("l2", a, b, properties={"q": "y", "r": True})))
    (lk,) = g.links().values()
    assert lk["properties"]["p"] == 1 and lk["properties"]["r"] is True
    assert lk["properties"]["q"] in ("x", "y")


def test_duplicate_link_keeps_manual_true_and_style(g):
    a, b = _doms(g, "a.com", "b.com")
    g.one(add_links(lnk("l1", a, b, style="dashed", thickness=3)))
    g.one(add_links(lnk("l2", a, b)))
    (lk,) = g.links().values()
    assert lk["manual"] is True
    assert lk["thickness"] >= 1


def test_link_via_tmp_ids_in_same_request(g):
    body = g.ok(
        [
            add_ents(ent("a", "rastro.Domain", "a.com"), ent("b", "rastro.Domain", "b.com")),
            add_links(lnk("l", "a", "b")),
        ]
    )
    ids = id_map(body["results"][0])
    (lk,) = g.links().values()
    assert (lk["source_id"], lk["target_id"]) == (ids["a"], ids["b"])


def test_link_to_tmp_that_merged_into_existing_resolves_to_survivor(g):
    (a,) = _doms(g, "a.com")
    g.ok(
        [
            add_ents(ent("n", "rastro.Domain", "A.com."), ent("b", "rastro.Domain", "b.com")),
            add_links(lnk("l", "n", "b")),
        ]
    )
    (lk,) = g.links().values()
    assert lk["source_id"] == a
    assert len(g.ents()) == 2


def test_update_value_merge_reassigns_links_dedups_and_drops_selfloops(g):
    a, b, c, d = _doms(g, "a.com", "b.com", "c.com", "d.com")
    l_ac = id_map(g.one(add_links(lnk("x", a, c, label="L"))))["x"]
    l_bc = id_map(g.one(add_links(lnk("y", b, c, label="L"))))["y"]
    l_ab = id_map(g.one(add_links(lnk("z", a, b))))["z"]
    l_bd = id_map(g.one(add_links(lnk("w", b, d))))["w"]
    l_da = id_map(g.one(add_links(lnk("v", d, b))))["v"]
    res = g.one(upd(b, value="A.com"))
    es, ls = g.ents(), g.links()
    assert b not in es and a in es
    assert all(x["source_id"] != x["target_id"] for x in ls.values())
    assert l_ab not in ls, "autoenlace creado por la fusión: eliminado"
    ac = [x for x in ls.values() if (x["source_id"], x["target_id"], x["label"]) == (a, c, "L")]
    assert len(ac) == 1 and ac[0]["count"] == 2
    assert {l_ac, l_bc} & {ac[0]["id"]} and len({l_ac, l_bc} - {ac[0]["id"]}) == 1
    assert ls[l_bd]["source_id"] == a and ls[l_bd]["target_id"] == d, "reasignado conservando id"
    assert ls[l_da]["target_id"] == a and ls[l_da]["source_id"] == d
    assert b not in {x for lk in ls.values() for x in (lk["source_id"], lk["target_id"])}
    kinds = [e["kind"] for e in res["effects"]]
    assert kinds.index("entity_delete") > max(
        i for i, k in enumerate(kinds) if k.startswith("link_")
    )
    assert kinds.index("entity_upsert") > kinds.index("entity_delete")
    assert kinds[-1] == "id_map"
    ed = next(e for e in res["effects"] if e["kind"] == "entity_delete")
    assert ed["id"] == b and ed["before"]["value"] == "b.com", "before = estado previo a editar"
    im = next(e for e in res["effects"] if e["kind"] == "id_map")
    assert (im["tmp_id"], im["id"], im["merged"]) == (b, a, True)
    es_r, ls_r, _ = replay(g)
    assert es_r == es and ls_r == ls


def test_update_value_merge_survivor_keeps_id_and_position(g):
    ids, _ = g.add(
        ent("a", "rastro.Domain", "a.com", x=10, y=20),
        ent("b", "rastro.Domain", "b.com", x=50, y=60),
    )
    g.one(upd(ids["b"], value="a.com"))
    es = g.ents()
    assert list(es) == [ids["a"]]
    assert (es[ids["a"]]["x"], es[ids["a"]]["y"]) == (10, 20)


def test_update_value_merge_applies_merge_rules(g):
    ids, _ = g.add(
        ent("a", "rastro.Domain", "a.com", note="A", weight=3, properties={"registrar": "RA"}),
        ent(
            "b",
            "rastro.Domain",
            "b.com",
            note="B",
            weight=9,
            bookmark="red",
            properties={"registrar": "RB"},
        ),
    )
    g.one(upd(ids["b"], value="a.com"))
    e = g.ents()[ids["a"]]
    assert e["weight"] == 9 and e["bookmark"] == "red"
    assert e["note"].startswith("A") and "B" in e["note"]
    assert e["properties"]["registrar"] == "RB"


def test_update_type_id_can_trigger_merge(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "x.com"), ent("m", "rastro.MXRecord", "x.com"))
    assert len(g.ents()) == 2
    res = g.one(upd(ids["m"], type_id="rastro.DNSName"))
    es = g.ents()
    assert len(es) == 1 and ids["m"] not in es
    assert es[ids["a"]]["type_id"] == "rastro.Domain"
    assert any(
        e["kind"] == "id_map" and e["merged"] and e["tmp_id"] == ids["m"] for e in res["effects"]
    )


def test_update_type_id_to_unknown_breaks_line_no_merge(g):
    ids, _ = g.add(ent("a", "rastro.Phrase", "hola"), ent("u", "rastro.Unknown", "hola"))
    assert len(g.ents()) == 2


def test_update_value_same_value_is_noop(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "x.com"))
    res = g.one(upd(ids["a"], value="x.com"))
    assert res["effects"] == []
    res = g.one(upd(ids["a"], weight=0))
    assert res["effects"] == []


def test_update_value_to_different_case_same_norm_does_not_self_merge(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "x.com"))
    g.one(upd(ids["a"], value="X.COM."))
    es = g.ents()
    assert list(es) == [ids["a"]] and es[ids["a"]]["value"] == "X.COM."


def test_update_value_with_strict_conflict_does_not_merge(g):
    ids, _ = g.add(
        ent("a", "rastro.SocialProfile", "bob", properties={"platform": "x"}),
        ent("b", "rastro.SocialProfile", "ann", properties={"platform": "y"}),
    )
    g.one(upd(ids["b"], value="bob"))
    assert len(g.ents()) == 2


def test_update_value_invalid_for_type_rejected_no_change(g):
    ids, _ = g.add(ent("a", "rastro.IPv4Address", "1.2.3.4"))
    v = g.version_now()
    err = g.err([upd(ids["a"], value="no-ip")])
    assert err["detail"][0]["loc"][:2] == ["ops", 0]
    assert g.version_now() == v and g.ents()[ids["a"]]["value"] == "1.2.3.4"


def test_update_value_merge_then_delete_in_same_request(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "a.com"), ent("b", "rastro.Domain", "b.com"))
    g.ok([upd(ids["b"], value="a.com"), delete([ids["a"]])])
    assert g.ents() == {}


def test_edit_after_merge_of_absorbed_id_in_same_request(g):
    """Ambiguo en el contrato: o 422 not_found (atómico) o el servidor lo traslada a la superviviente."""
    ids, _ = g.add(ent("a", "rastro.Domain", "a.com"), ent("b", "rastro.Domain", "b.com"))
    v = g.version_now()
    r = g.post([upd(ids["b"], value="a.com"), upd(ids["b"], weight=3)])
    assert r.status_code in (200, 422), r.text
    if r.status_code == 422:
        assert "not_found" in r.text and g.version_now() == v and len(g.ents()) == 2
    else:
        assert list(g.ents()) == [ids["a"]]
        assert g.ents()[ids["a"]]["weight"] == 3


def test_update_link_label_to_duplicate_rejected(g):
    a, b = _doms(g, "a.com", "b.com")
    r = g.one(add_links(lnk("l1", a, b, label="x"), lnk("l2", a, b, label="y")))
    l2 = id_map(r)["l2"]
    err = g.err([op("update_link", {"id": l2, "set": {"label": "x"}})])
    assert "duplicate_link" in str(err)
    assert len(g.links()) == 2


@pytest.mark.parametrize("field", ["count", "source_id", "target_id", "id", "manual"])
def test_update_link_cannot_change_count_or_endpoints(g, field):
    a, b = _doms(g, "a.com", "b.com")
    lid = id_map(g.one(add_links(lnk("l", a, b))))["l"]
    r = g.post([op("update_link", {"id": lid, "set": {field: 7 if field == "count" else a}})])
    assert r.status_code == 422, r.text
    assert g.links()[lid]["count"] == 1


def test_delete_entity_removes_its_links_in_order(g):
    a, b, c = _doms(g, "a.com", "b.com", "c.com")
    g.one(add_links(lnk("l1", a, b), lnk("l2", c, a), lnk("l3", b, c)))
    res = g.one(delete([a]))
    kinds = [e["kind"] for e in res["effects"]]
    assert kinds == ["link_delete", "link_delete", "entity_delete"]
    assert len(g.links()) == 1


def test_delete_link_ids_before_entities_and_repeats_ignored(g):
    a, b = _doms(g, "a.com", "b.com")
    lid = id_map(g.one(add_links(lnk("l", a, b))))["l"]
    res = g.one(delete([a, a], [lid, lid]))
    kinds = [e["kind"] for e in res["effects"]]
    assert kinds == ["link_delete", "entity_delete"], kinds
    assert set(g.ents()) == {b}


def test_delete_nonexistent_is_atomic_not_found(g):
    a, b = _doms(g, "a.com", "b.com")
    v = g.version_now()
    err = g.err([delete([a, "11111111-1111-4111-8111-111111111111"])])
    assert "not_found" in str(err)
    assert g.version_now() == v and len(g.ents()) == 2


def test_self_link_rejected(g):
    (a,) = _doms(g, "a.com")
    err = g.err([add_links(lnk("l", a, a))])
    assert "self_link" in str(err) and not g.links()


def test_self_link_via_tmp_ids_and_merged_alias_rejected(g):
    (a,) = _doms(g, "a.com")
    err = g.err([add_ents(ent("n", "rastro.Domain", "a.com")), add_links(lnk("l", "n", a))])
    assert "self_link" in str(err), "n se fusiona con a: el enlace sería un autoenlace"
    assert not g.links()


def test_add_entities_merge_does_not_create_self_links_or_change_links(g):
    a, b = _doms(g, "a.com", "b.com")
    g.one(add_links(lnk("l", a, b)))
    g.one(add_ents(ent("n", "rastro.Domain", "A.COM")))
    (lk,) = g.links().values()
    assert lk["count"] == 1


def test_effects_replay_after_merge_scenario(g):
    a, b, c = _doms(g, "a.com", "b.com", "c.com")
    g.one(add_links(lnk("l1", a, c), lnk("l2", b, c), lnk("l3", a, b)))
    g.one(upd(b, value="a.com"))
    g.one(add_ents(ent("n", "rastro.Domain", "c.com", note="x")))
    es, ls, _ = replay(g)
    assert es == g.ents() and ls == g.links()
    (lk,) = ls.values()
    assert lk["count"] == 2


def test_idempotent_merge_replay_returns_same_effects(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "a.com"))
    o = add_ents(ent("b", "rastro.Domain", "A.com", note="n"))
    r1 = g.one(o)
    r2 = g.one(o)
    assert r1 == r2
    assert g.ents()[ids["a"]]["note"] == "n"
