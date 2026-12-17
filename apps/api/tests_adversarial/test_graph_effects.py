"""effects coherentes y reproducibles: replay de GET /ops contra GET /state (F1-09, F1.md §3.2)."""

import pytest
from graph_helpers import (
    NIL,
    add_ents,
    add_links,
    apply_effects,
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

# --- effects coherentes y reproducibles ---


def _scenario(g):
    ids, _ = g.add(
        ent("a", "rastro.Domain", "a.com", note="n", weight=3, x=1, y=2),
        ent("b", "rastro.Domain", "b.com"),
        ent("c", "rastro.IPv4Address", "10.0.0.1"),
    )
    a, b, c = ids["a"], ids["b"], ids["c"]
    g.ok([add_links(lnk("l1", a, b, label="x"), lnk("l2", a, c), lnk("l3", b, c))])
    g.ok(
        [
            upd(
                a,
                bookmark="red",
                overlays=[{"kind": "text", "position": "n", "value": "hola"}],
                pinned=True,
            )
        ]
    )
    g.ok([upd(a, note="otra", properties={"registrar": "R", "x": 1})])
    g.ok([move((a, 5, 6), (b, 7, 8))])
    g.ok([upd(a, bookmark=None)])
    g.ok([add_ents(ent("d", "rastro.DNSName", "A.com.", note="fus", weight=9))])
    g.ok([upd(b, value="a.com")])
    g.ok([delete([c])])
    g.ok([add_ents(ent("e", "rastro.Domain", "e.com"))])


def test_replaying_effects_equals_state_after_every_op(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "a.com"), ent("b", "rastro.Domain", "b.com"))
    es, ls = {}, {}
    steps = [
        [add_links(lnk("l", ids["a"], ids["b"]))],
        [upd(ids["a"], weight=5)],
        [add_ents(ent("n", "rastro.Domain", "a.com", note="x"))],
        [upd(ids["b"], value="A.COM")],
        [delete([ids["a"]])],
    ]
    for s in steps:
        g.ok(s)
        es, ls, _ = replay(g)
        assert es == g.ents(), s[0]["type"]
        assert ls == g.links(), s[0]["type"]


def test_f1_09_replay_since_zero_equals_state(g):
    _scenario(g)
    es, ls, ops = replay(g)
    assert es == g.ents()
    assert ls == g.links()
    assert [o["seq"] for o in ops] == list(range(1, len(ops) + 1))


def test_results_effects_equal_committed_effects(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "a.com"))
    body = g.ok([upd(ids["a"], weight=4), add_ents(ent("b", "rastro.Domain", "b.com"))])
    ops, _ = g.committed(0)
    by_seq = {o["seq"]: o for o in ops}
    for r in body["results"]:
        assert by_seq[r["seq"]]["effects"] == r["effects"]
        assert by_seq[r["seq"]]["op_id"] == r["op_id"]


def test_before_is_state_previous_to_op_and_one_upsert_per_entity(g):
    state = {}
    links = {}
    ids, _ = g.add(ent("a", "rastro.Domain", "a.com"), ent("b", "rastro.Domain", "b.com"))
    ops, _ = g.committed(0)
    for o in ops:
        apply_effects(state, links, o["effects"])
    steps = [
        upd(ids["a"], weight=2),
        add_ents(
            ent("n", "rastro.Domain", "a.com", note="q"),
            ent("m", "rastro.Domain", "a.com", note="r"),
        ),
        upd(ids["b"], value="a.com"),
        move((ids["a"], 3, 3)),
    ]
    for s in steps:
        res = g.one(s)
        seen_e, seen_l = set(), set()
        for e in res["effects"]:
            if e["kind"] == "entity_upsert":
                i = e["entity"]["id"]
                assert i not in seen_e
                seen_e.add(i)
                assert e["before"] == state.get(i)
            elif e["kind"] == "entity_delete":
                assert e["before"] == state[e["id"]]
            elif e["kind"] == "link_upsert":
                i = e["link"]["id"]
                assert i not in seen_l
                seen_l.add(i)
                assert e["before"] == links.get(i)
            elif e["kind"] == "link_delete":
                assert e["before"] == links[e["id"]]
        apply_effects(state, links, res["effects"])
    assert state == g.ents() and links == g.links()


def test_update_without_real_change_registers_op_with_empty_effects(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "a.com", weight=5))
    res = g.one(upd(ids["a"], weight=5))
    assert res["effects"] == [] and res["seq"] == 2 and g.version_now() == 2


def test_move_does_not_touch_updated_at_and_replays(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "a.com"))
    before = g.ents()[ids["a"]]
    g.one(move((ids["a"], 10.5, -3)))
    after = g.ents()[ids["a"]]
    assert (after["x"], after["y"]) == (10.5, -3)
    assert after["updated_at"] == before["updated_at"]


def test_update_entity_properties_replaces_whole_dict_and_null_removes(g):
    ids, _ = g.add(
        ent("a", "rastro.Domain", "a.com", properties={"registrar": "R", "foo": "1", "bar": "2"})
    )
    g.one(upd(ids["a"], properties={"foo": "9", "bar": None}))
    p = g.ents()[ids["a"]]["properties"]
    assert p == {"fqdn": "a.com", "foo": "9"}


@pytest.mark.parametrize(
    "field",
    ["value", "type_id", "weight", "note", "overlays", "pinned", "display_overrides", "properties"],
)
def test_null_not_allowed_except_bookmark(g, field):
    ids, _ = g.add(ent("a", "rastro.Domain", "a.com"))
    r = g.post([upd(ids["a"], **{field: None})])
    assert r.status_code == 422, r.text
    assert g.version_now() == 1


@pytest.mark.parametrize(
    "field",
    ["id", "created_by", "created_at", "updated_at", "value_norm", "x", "provenance", "nope"],
)
def test_update_entity_unknown_or_forbidden_fields_rejected(g, field):
    ids, _ = g.add(ent("a", "rastro.Domain", "a.com"))
    r = g.post([upd(ids["a"], **{field: "zzz"})])
    assert r.status_code == 422, r.text
    assert g.ents()[ids["a"]]["created_by"] != "zzz"


def test_update_with_empty_set_is_noop_or_rejected(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "a.com"))
    r = g.post([op("update_entity", {"id": ids["a"], "set": {}})])
    assert r.status_code in (200, 422)
    if r.status_code == 200:
        assert r.json()["results"][0]["effects"] == []


def test_restore_after_delete_brings_back_same_id_and_replays(g):
    ids, _ = g.add(
        ent("a", "rastro.Domain", "a.com", note="n", weight=2), ent("b", "rastro.Domain", "b.com")
    )
    g.one(add_links(lnk("l", ids["a"], ids["b"], label="L")))
    snap_e, snap_l = g.ents(), g.links()
    res = g.one(delete([ids["a"]]))
    gone_e = [e["before"] for e in res["effects"] if e["kind"] == "entity_delete"]
    gone_l = [e["before"] for e in res["effects"] if e["kind"] == "link_delete"]
    g.one(op("restore", {"entities": gone_e, "links": gone_l}))
    now_e, now_l = g.ents(), g.links()
    assert set(now_e) == set(snap_e) and set(now_l) == set(snap_l)
    for k in snap_e:
        for f in (
            "value",
            "value_norm",
            "note",
            "weight",
            "type_id",
            "properties",
            "created_by",
            "created_at",
        ):
            assert now_e[k][f] == snap_e[k][f], f
    es, ls, _ = replay(g)
    assert es == now_e and ls == now_l


def test_restore_does_not_merge_with_equal_value_entity(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "a.com"))
    gone = g.one(delete([ids["a"]]))["effects"][0]["before"]
    g.add(ent("b", "rastro.Domain", "a.com"))
    g.one(op("restore", {"entities": [gone], "links": []}))
    assert len(g.ents()) == 2


def test_restore_existing_id_422_already_exists(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "a.com"))
    e = g.ents()[ids["a"]]
    r = g.post([op("restore", {"entities": [e], "links": []})])
    assert r.status_code == 422 and "already_exists" in r.text
    assert g.version_now() == 1


def test_restore_link_duplicate_or_missing_endpoint_rejected(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "a.com"), ent("b", "rastro.Domain", "b.com"))
    lid = id_map(g.one(add_links(lnk("l", ids["a"], ids["b"]))))["l"]
    # Ajuste explicado: desde F1 v0.3 solo se restauran estados registrados
    # en este grafo; un id inventado da antes `not_restorable`. Para probar
    # `duplicate_link` se borra el enlace, se crea otro igual y se restaura
    # el primero.
    gone = g.one(delete([], [lid]))["effects"][0]["before"]
    g.one(add_links(lnk("l2", ids["a"], ids["b"])))
    r = g.post([op("restore", {"entities": [], "links": [gone]})])
    assert r.status_code == 422 and "duplicate_link" in r.text
    lk2 = dict(gone, id=uuid7(), label="otra", target_id=NIL)
    r = g.post([op("restore", {"entities": [], "links": [lk2]})])
    assert r.status_code == 422
