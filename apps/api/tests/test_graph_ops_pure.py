"""Operaciones sobre el estado en memoria (sin BD): fusión en lote, enlaces y `effects`."""

import itertools
import uuid
from typing import Any

import pytest

from rastro_api.core.graph.model import Entity, Link
from rastro_api.core.graph.runner import IndexedOp, run_batch
from rastro_api.core.graph.state import GraphState, NeedMore, Snapshot
from rastro_api.core.graph.validate import Problem
from tests.graph_helpers import CAT, T1, make_entity, make_link


def new_state(
    entities: list[Entity] = (),  # type: ignore[assignment]
    links: list[Link] = (),  # type: ignore[assignment]
    complete: bool = True,
    records: dict[tuple[str, str], list[dict[str, Any]]] | None = None,
) -> GraphState:
    """`records`: estados anteriores registrados en `graph_ops` (lo que `restore` acepta)."""
    snap = Snapshot(
        entities={e["id"]: e for e in entities},
        links={lk["id"]: lk for lk in links},
        complete=complete,
        records=records or {},
    )
    ids = itertools.count(1000)
    return GraphState(snap, CAT, author="bea", now=T1, new_id=lambda: str(uuid.UUID(int=next(ids))))


def run(st: GraphState, *ops: tuple[str, dict[str, Any]]) -> list[list[dict[str, Any]]]:
    return run_batch(st, [IndexedOp(i, t, p) for i, (t, p) in enumerate(ops)])


def new(tmp: str, type_id: str, value: str, **kw: Any) -> dict[str, Any]:
    return {"tmp_id": tmp, "type_id": type_id, "value": value, **kw}


def id_maps(effects: list[dict[str, Any]]) -> dict[str, tuple[str, bool]]:
    return {f["tmp_id"]: (f["id"], f["merged"]) for f in effects if f["kind"] == "id_map"}


# --- add_entities --------------------------------------------------------------------------


def test_add_creates_entities_with_id_map() -> None:
    st = new_state()
    [fx] = run(
        st, ("add_entities", {"entities": [new("t1", "rastro.Domain", "A.com.", x=3, note="n")]})
    )
    up = fx[0]
    assert up["kind"] == "entity_upsert" and up["before"] is None
    e = up["entity"]
    assert (e["value"], e["value_norm"], e["properties"]) == ("A.com.", "a.com", {"fqdn": "a.com"})
    assert (e["x"], e["note"], e["created_by"], e["created_at"]) == (3.0, "n", "bea", T1)
    assert id_maps(fx) == {"t1": (e["id"], False)}


def test_add_merges_into_existing_subtype_kept() -> None:
    old = make_entity("rastro.DNSName", "a.com", weight=5, note="vieja")
    st = new_state([old])
    [fx] = run(
        st,
        (
            "add_entities",
            {"entities": [new("t", "rastro.Domain", "A.COM", weight=9, note="nueva")]},
        ),
    )
    [up, idm] = fx
    assert up["before"] == old
    assert up["entity"]["id"] == old["id"] and up["entity"]["type_id"] == "rastro.Domain"
    assert up["entity"]["weight"] == 9 and up["entity"]["note"] == "vieja\n\n---\nbea: nueva"
    assert idm == {"kind": "id_map", "tmp_id": "t", "id": old["id"], "merged": True}


def test_unknown_only_merges_with_unknown() -> None:
    st = new_state([make_entity("rastro.Domain", "a.com")])
    [fx] = run(st, ("add_entities", {"entities": [new("t", "rastro.Unknown", "a.com")]}))
    assert id_maps(fx)["t"][1] is False


def test_rule7_second_merges_into_first_within_batch() -> None:
    st = new_state()
    items = [
        new("t1", "rastro.DNSName", "a.com", note="uno"),
        new("t2", "rastro.Domain", "A.com.", note="dos"),
        new("t3", "rastro.Domain", "b.com"),
    ]
    [fx] = run(st, ("add_entities", {"entities": items}))
    maps = id_maps(fx)
    assert maps["t2"] == (maps["t1"][0], True) and maps["t3"][1] is False
    ups = [f for f in fx if f["kind"] == "entity_upsert"]
    assert len(ups) == 2  # agrupado: una sola upsert por entidad y operación
    first = next(f for f in ups if f["entity"]["id"] == maps["t1"][0])
    assert first["before"] is None
    assert (
        first["entity"]["type_id"] == "rastro.Domain"
        and first["entity"]["note"] == "uno\n\n---\nbea: dos"
    )


def test_strict_conflict_creates_separately() -> None:
    old = make_entity("rastro.SocialProfile", "@ana", properties={"platform": "x"})
    st = new_state([old])
    item = new("t", "rastro.SocialProfile", "@ana", properties={"platform": "mastodon"})
    [fx] = run(st, ("add_entities", {"entities": [item]}))
    assert id_maps(fx)["t"][1] is False


def test_loose_conflict_goes_to_history() -> None:
    old = make_entity("rastro.Domain", "a.com", properties={"registrar": "R1"})
    st = new_state([old])
    run(
        st,
        (
            "add_entities",
            {"entities": [new("t", "rastro.Domain", "a.com", properties={"registrar": "R2"})]},
        ),
    )
    assert st.history == [(0, old["id"], "registrar", "R1")]


@pytest.mark.parametrize(
    ("item", "loc_tail", "kind"),
    [
        (new("t", "rastro.Nope", "x"), ("type_id",), "unknown_type"),
        (new("t", "rastro.Domain", "no es dominio"), ("value",), "invalid_value"),
        (new("t", "rastro.IPv4Address", "999.1.1.1"), ("value",), "invalid_value"),
        (new("t", "rastro.PhoneNumber", "sin cifras"), ("value",), "invalid_value"),
        (new("t", "rastro.Domain", "   "), ("value",), "invalid_value"),
        (
            new("t", "rastro.SocialProfile", "@a", properties={"followers": "mil"}),
            ("properties", "followers"),
            "invalid_property",
        ),
        (
            new("t", "rastro.Domain", "a.com", properties={"Mal": 1}),
            ("properties",),
            "invalid_property",
        ),
    ],
)
def test_invalid_add_reports_loc(
    item: dict[str, Any], loc_tail: tuple[str, ...], kind: str
) -> None:
    st = new_state()
    ok = new("ok", "rastro.Domain", "ok.com")
    with pytest.raises(Problem) as err:
        run(st, ("move", {"positions": []}), ("add_entities", {"entities": [ok, item]}))
    assert err.value.loc == ("ops", 1, "payload", "entities", 1, *loc_tail)
    assert err.value.kind == kind


def test_idn_value_is_valid_as_punycode() -> None:
    st = new_state()
    [fx] = run(st, ("add_entities", {"entities": [new("t", "rastro.Domain", "café.es")]}))
    assert fx[0]["entity"]["value_norm"] == "xn--caf-dma.es"


def test_duplicate_tmp_id_rejected() -> None:
    st = new_state()
    items = [new("t", "rastro.Domain", "a.com"), new("t", "rastro.Domain", "b.com")]
    with pytest.raises(Problem) as err:
        run(st, ("add_entities", {"entities": items}))
    assert err.value.kind == "duplicate_tmp_id"


def test_image_overlay_must_be_catalog_icon() -> None:
    e = make_entity("rastro.Domain", "a.com")
    st = new_state([e])
    bad = {
        "id": e["id"],
        "set": {"overlays": [{"kind": "image", "position": "n", "value": "https://x/y.png"}]},
    }
    with pytest.raises(Problem) as err:
        run(st, ("update_entity", bad))
    assert err.value.kind == "unknown_icon"
    good = {
        "id": e["id"],
        "set": {"overlays": [{"kind": "image", "position": "n", "value": "rastro.Domain"}]},
    }
    assert (
        run(new_state([e]), ("update_entity", good))[0][0]["entity"]["overlays"][0]["value"]
        == "rastro.Domain"
    )


# --- update_entity y regla 6 -----------------------------------------------------------------


def test_update_simple_fields_and_before() -> None:
    e = make_entity("rastro.Domain", "a.com")
    st = new_state([e])
    [fx] = run(
        st,
        ("update_entity", {"id": e["id"], "set": {"note": "hola", "bookmark": "red", "weight": 7}}),
    )
    [up] = fx
    assert up["before"] is e and up["entity"]["note"] == "hola" and up["entity"]["updated_at"] == T1


def test_update_without_changes_emits_nothing() -> None:
    e = make_entity("rastro.Domain", "a.com", note="x")
    assert run(new_state([e]), ("update_entity", {"id": e["id"], "set": {"note": "x"}})) == [[]]


def test_update_value_merges_and_reassigns_links() -> None:
    a = make_entity("rastro.Domain", "a.com", note="A")
    b = make_entity("rastro.DNSName", "b.com", note="B", x=5.0)
    c = make_entity("rastro.Domain", "c.com")
    l_ac = make_link(a, c, "dns", count=2)
    l_bc = make_link(b, c, "dns", count=1)
    l_ab = make_link(a, b, "r")
    l_ca = make_link(c, a, "other")
    st = new_state([a, b, c], [l_ac, l_bc, l_ab, l_ca])
    [fx] = run(st, ("update_entity", {"id": a["id"], "set": {"value": "B.com."}}))
    kinds = [f["kind"] for f in fx]
    assert kinds[-3:] == ["entity_delete", "entity_upsert", "id_map"]
    survivor = fx[-2]["entity"]
    assert (
        survivor["id"] == b["id"]
        and survivor["type_id"] == "rastro.Domain"
        and survivor["x"] == 5.0
    )
    assert survivor["note"] == "B\n\n---\nbea: A"
    assert fx[-1] == {"kind": "id_map", "tmp_id": a["id"], "id": b["id"], "merged": True}
    assert set(st.entities) == {b["id"], c["id"]}
    live = {
        (lk["source_id"], lk["target_id"], lk["label"]): lk["count"] for lk in st.links.values()
    }
    assert live == {(b["id"], c["id"], "dns"): 3, (c["id"], b["id"], "other"): 1}


def test_update_type_change_can_merge() -> None:
    a = make_entity("rastro.Website", "a.com")
    b = make_entity("rastro.Domain", "a.com")
    st = new_state([a, b])
    [fx] = run(st, ("update_entity", {"id": a["id"], "set": {"type_id": "rastro.DNSName"}}))
    assert fx[-1]["id"] == b["id"] and set(st.entities) == {b["id"]}


def test_update_to_invalid_type_value_reports_type_id() -> None:
    e = make_entity("rastro.Phrase", "hola mundo")
    with pytest.raises(Problem) as err:
        run(new_state([e]), ("update_entity", {"id": e["id"], "set": {"type_id": "rastro.Domain"}}))
    assert err.value.loc == ("ops", 0, "payload", "set", "type_id")


def test_update_missing_entity() -> None:
    with pytest.raises(Problem) as err:
        run(new_state(), ("update_entity", {"id": str(uuid.uuid4()), "set": {"note": "x"}}))
    assert err.value.loc == ("ops", 0, "payload", "id") and err.value.kind == "not_found"


# --- enlaces --------------------------------------------------------------------------------


def test_add_links_duplicates_sum_count_and_tmp_refs() -> None:
    st = new_state()
    fx = run(
        st,
        (
            "add_entities",
            {"entities": [new("a", "rastro.Domain", "a.com"), new("b", "rastro.Domain", "b.com")]},
        ),
        ("add_links", {"links": [{"tmp_id": "l1", "source_id": "a", "target_id": "b"}]}),
        ("add_links", {"links": [{"tmp_id": "l2", "source_id": "a", "target_id": "b"}]}),
    )
    l1 = id_maps(fx[1])["l1"][0]
    assert id_maps(fx[2])["l2"] == (l1, True)
    assert st.links[l1]["count"] == 2 and fx[2][0]["before"]["count"] == 1


def test_self_link_rejected() -> None:
    e = make_entity("rastro.Domain", "a.com")
    with pytest.raises(Problem) as err:
        run(
            new_state([e]),
            ("add_links", {"links": [{"tmp_id": "l", "source_id": e["id"], "target_id": e["id"]}]}),
        )
    assert err.value.kind == "self_link"


def test_update_link_label_collision() -> None:
    a, b = make_entity("rastro.Domain", "a.com"), make_entity("rastro.Domain", "b.com")
    x, y = make_link(a, b, "x"), make_link(a, b, "y")
    with pytest.raises(Problem) as err:
        run(new_state([a, b], [x, y]), ("update_link", {"id": y["id"], "set": {"label": "x"}}))
    assert err.value.kind == "duplicate_link"


# --- delete, move y restore ------------------------------------------------------------------


def test_delete_entity_removes_its_links_first() -> None:
    a, b = make_entity("rastro.Domain", "a.com"), make_entity("rastro.Domain", "b.com")
    lk = make_link(a, b)
    st = new_state([a, b], [lk])
    [fx] = run(st, ("delete", {"entity_ids": [a["id"], a["id"]], "link_ids": [lk["id"]]}))
    assert [f["kind"] for f in fx] == ["link_delete", "entity_delete"]
    assert fx[1]["before"] == a and not st.links


def test_delete_missing_is_invalid() -> None:
    with pytest.raises(Problem) as err:
        run(new_state(), ("delete", {"entity_ids": ["no-es-uuid"], "link_ids": []}))
    assert err.value.loc == ("ops", 0, "payload", "entity_ids", 0)


def test_move_keeps_updated_at() -> None:
    e = make_entity("rastro.Domain", "a.com")
    st = new_state([e])
    [fx] = run(st, ("move", {"positions": [{"id": e["id"], "x": 1, "y": 2}]}))
    assert fx == [
        {"kind": "entity_move", "id": e["id"], "x": 1.0, "y": 2.0, "before": {"x": 0.0, "y": 0.0}}
    ]
    assert st.entities[e["id"]] == {**e, "x": 1.0, "y": 2.0}  # sin tocar `updated_at`


def test_move_twice_in_one_op_keeps_the_first_before() -> None:
    e = make_entity("rastro.Domain", "a.com", x=5, y=6)
    pos = [{"id": e["id"], "x": 1, "y": 2}, {"id": e["id"], "x": 3, "y": 4}]
    [fx] = run(new_state([e]), ("move", {"positions": pos}))
    assert fx == [
        {"kind": "entity_move", "id": e["id"], "x": 3.0, "y": 4.0, "before": {"x": 5.0, "y": 6.0}}
    ]


def test_move_without_change_has_no_effect_and_later_ops_see_the_position() -> None:
    a = make_entity("rastro.Domain", "a.com", x=5, y=6)
    st = new_state([a])
    same, moved, upd = run(
        st,
        ("move", {"positions": [{"id": a["id"], "x": 5, "y": 6}]}),
        ("move", {"positions": [{"id": a["id"], "x": 7, "y": 8}]}),
        ("update_entity", {"id": a["id"], "set": {"note": "n"}}),
    )
    assert same == [] and [f["kind"] for f in moved] == ["entity_move"]
    assert (upd[0]["entity"]["x"], upd[0]["entity"]["y"], upd[0]["before"]["x"]) == (7.0, 8.0, 7.0)


def test_restore_recreates_and_rejects_existing() -> None:
    a, b = make_entity("rastro.Domain", "a.com", note="n"), make_entity("rastro.Domain", "b.com")
    lk = make_link(a, b, count=3)
    st = new_state([a, b], [lk])
    [deleted] = run(st, ("delete", {"entity_ids": [a["id"]], "link_ids": []}))
    st2 = new_state([b], records={("entity", a["id"]): [a], ("link", lk["id"]): [lk]})
    [fx] = run(st2, ("restore", {"entities": [a], "links": [lk]}))
    assert st2.entities[a["id"]] == {**a, "updated_at": T1}
    assert st2.links[lk["id"]] == lk
    with pytest.raises(Problem) as err:
        run(new_state([a, b]), ("restore", {"entities": [a], "links": []}))
    assert err.value.kind == "already_exists"
    assert len(deleted) == 2 and len(fx) == 2


def test_restore_does_not_merge() -> None:
    a = make_entity("rastro.Domain", "a.com")
    twin = make_entity("rastro.Domain", "a.com")
    st = new_state([twin], records={("entity", a["id"]): [a]})
    run(st, ("restore", {"entities": [a], "links": []}))
    assert set(st.entities) == {a["id"], twin["id"]}


# --- carga perezosa y determinismo -----------------------------------------------------------


def test_need_more_when_snapshot_incomplete() -> None:
    st = new_state(complete=False)
    with pytest.raises(NeedMore) as need:
        run(st, ("add_entities", {"entities": [new("t", "rastro.Domain", "a.com")]}))
    assert need.value.norms == {"a.com"}


def test_batch_is_deterministic() -> None:
    base = [make_entity("rastro.Domain", f"d{i}.com") for i in range(5)]
    ops = (
        (
            "add_entities",
            {"entities": [new(f"t{i}", "rastro.Domain", f"D{i % 7}.com") for i in range(10)]},
        ),
        ("update_entity", {"id": base[0]["id"], "set": {"value": "d1.com"}}),
    )
    assert run(new_state(base), *ops) == run(new_state(base), *ops)
