"""Fusión de entidades como función pura (F1-08; docs/api/F1.md §4, reglas 1 a 6)."""

import copy

import pytest
from hypothesis import given
from hypothesis import strategies as st

from rastro_api.core.graph.merge import (
    can_merge,
    merge,
    merge_note,
    pick_target,
    reassign_links,
)
from tests.graph_helpers import CAT, T1, make_entity, make_link, prov

# --- Regla 1: candidatas (valor normalizado y misma línea de herencia) -----------------------


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        ("rastro.Domain", "rastro.Domain", True),
        ("rastro.DNSName", "rastro.Domain", True),  # padre e hijo
        ("rastro.Domain", "rastro.DNSName", True),  # hijo y padre
        ("rastro.DNSName", "rastro.MXRecord", True),
        ("rastro.Domain", "rastro.Website", False),  # hermanos
        ("rastro.Domain", "rastro.Phrase", False),
        ("rastro.Unknown", "rastro.Domain", False),  # Unknown no cuenta como antepasado común
        ("rastro.Domain", "rastro.Unknown", False),
        ("rastro.Unknown", "rastro.Unknown", True),
    ],
)
def test_candidates_by_lineage(a: str, b: str, expected: bool) -> None:
    assert can_merge(CAT, make_entity(a, "ejemplo.com"), make_entity(b, "ejemplo.com")) is expected


def test_normalized_value_must_match() -> None:
    assert can_merge(
        CAT,
        make_entity("rastro.Domain", "Ejemplo.COM."),
        make_entity("rastro.Domain", "ejemplo.com"),
    )
    assert not can_merge(
        CAT, make_entity("rastro.Domain", "ejemplo.com"), make_entity("rastro.Domain", "ejemplo.es")
    )


@pytest.mark.parametrize(
    ("type_id", "a", "b"),
    [
        ("rastro.Domain", "café.es", "XN--CAF-DMA.ES."),
        ("rastro.IPv6Address", "2001:DB8:0:0::1", "2001:db8::1"),
        ("rastro.IPv4Address", "010.000.000.001", "10.0.0.1"),
        ("rastro.EmailAddress", "Ana@Ejemplo.com", "ana@ejemplo.COM"),
        ("rastro.PhoneNumber", "612 345 678", "+34612345678"),
    ],
)
def test_normalization_drives_merge(type_id: str, a: str, b: str) -> None:
    assert can_merge(CAT, make_entity(type_id, a), make_entity(type_id, b))


# --- Regla 2: conflicto `strict` ----------------------------------------------------------------


def test_strict_conflict_prevents_merge() -> None:
    a = make_entity("rastro.SocialProfile", "@ana", properties={"platform": "x"})
    b = make_entity("rastro.SocialProfile", "@ana", properties={"platform": "mastodon"})
    assert not can_merge(CAT, a, b)


def test_strict_present_in_only_one_does_not_block() -> None:
    a = make_entity("rastro.SocialProfile", "@ana", properties={"platform": "x"})
    b = make_entity("rastro.SocialProfile", "@ana")
    assert can_merge(CAT, a, b)
    assert merge(a, b, CAT, author="bea").entity["properties"]["platform"] == "x"
    assert merge(b, a, CAT, author="bea").entity["properties"]["platform"] == "x"


def test_loose_difference_does_not_block() -> None:
    a = make_entity("rastro.Domain", "a.com", properties={"registrar": "R1"})
    b = make_entity("rastro.Domain", "a.com", properties={"registrar": "R2"})
    assert can_merge(CAT, a, b)


# --- Regla 3: tipo más específico e id de la existente -----------------------------------------


@pytest.mark.parametrize(
    ("existing", "incoming", "result"),
    [
        ("rastro.DNSName", "rastro.Domain", "rastro.Domain"),
        ("rastro.Domain", "rastro.DNSName", "rastro.Domain"),
        ("rastro.DNSName", "rastro.MXRecord", "rastro.MXRecord"),
        ("rastro.Domain", "rastro.Domain", "rastro.Domain"),
    ],
)
def test_keeps_most_specific_type_and_existing_id(
    existing: str, incoming: str, result: str
) -> None:
    old = make_entity(existing, "a.com")
    new = make_entity(incoming, "A.com.")
    out = merge(old, new, CAT, author="bea").entity
    assert out["type_id"] == result
    assert out["id"] == old["id"]
    assert out["value"] == old["value"]
    assert out["value_norm"] == "a.com"
    assert out["created_by"] == old["created_by"] and out["created_at"] == old["created_at"]


def test_value_property_follows_value_norm() -> None:
    out = merge(
        make_entity("rastro.DNSName", "a.com"),
        make_entity("rastro.Domain", "A.COM"),
        CAT,
        author="x",
    )
    assert out.entity["properties"]["fqdn"] == "a.com"


# --- Regla 4: `loose` se unen; en conflicto gana la entrante y la anterior va al historial ------


def test_loose_union_and_history() -> None:
    old = make_entity("rastro.Domain", "a.com", properties={"registrar": "R1", "whois_info": "w"})
    new = make_entity("rastro.Domain", "a.com", properties={"registrar": "R2", "extra": 1})
    result = merge(old, new, CAT, author="bea")
    props = result.entity["properties"]
    assert props == {"fqdn": "a.com", "registrar": "R2", "whois_info": "w", "extra": 1}
    assert result.history == [("registrar", "R1")]


def test_equal_loose_values_produce_no_history() -> None:
    old = make_entity("rastro.Domain", "a.com", properties={"registrar": "R1"})
    new = make_entity("rastro.Domain", "a.com", properties={"registrar": "R1"})
    assert merge(old, new, CAT, author="bea").history == []


def test_append_only_never_changes_type_or_values() -> None:
    """Fusión de un agente (F7-mcp §4.9; escaneo CLAUDE-SECURITY-20261222-003033, F9)."""
    old = make_entity("rastro.DNSName", "a.com", properties={"registrar": "R1"})
    new = make_entity("rastro.Domain", "a.com", properties={"registrar": "R2", "extra": 1})
    result = merge(old, new, CAT, author="agent:bea", append_only=True)
    assert result.entity["type_id"] == "rastro.DNSName"
    assert result.entity["properties"] == {"fqdn": "a.com", "registrar": "R1", "extra": 1}
    assert result.history == []


def test_unknown_properties_are_loose() -> None:
    old = make_entity("rastro.Domain", "a.com", properties={"tag": [1]})
    new = make_entity("rastro.Domain", "a.com", properties={"tag": [2]})
    result = merge(old, new, CAT, author="bea")
    assert result.entity["properties"]["tag"] == [2]
    assert result.history == [("tag", [1])]


# --- Regla 5: nota, bookmark, peso, procedencia y posición ---------------------------------------


def test_note_concatenated_with_author() -> None:
    assert merge_note("vieja", "nueva", "bea") == "vieja\n\n---\nbea: nueva"
    assert merge_note("", "nueva", "bea") == "nueva"
    assert merge_note("vieja", "", "bea") == "vieja"
    assert merge_note("igual", "igual", "bea") == "igual"
    twice = merge_note(merge_note("vieja", "nueva", "bea"), "nueva", "bea")
    assert twice == "vieja\n\n---\nbea: nueva"


def test_note_too_long_raises() -> None:
    from rastro_api.core.graph.validate import Problem

    with pytest.raises(Problem):
        merge_note("a" * 60_000, "b" * 60_000, "bea")


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [("red", "blue", "blue"), ("red", None, "red"), (None, "green", "green")],
)
def test_bookmark_incoming_wins_if_not_null(
    old: str | None, new: str | None, expected: str | None
) -> None:
    out = merge(
        make_entity("rastro.Domain", "a.com", bookmark=old),
        make_entity("rastro.Domain", "a.com", bookmark=new),
        CAT,
        author="x",
    )
    assert out.entity["bookmark"] == expected


@pytest.mark.parametrize(("old", "new"), [(10, 70), (70, 10), (0, 0), (100, 3)])
def test_weight_is_max(old: int, new: int) -> None:
    out = merge(
        make_entity("rastro.Domain", "a.com", weight=old),
        make_entity("rastro.Domain", "a.com", weight=new),
        CAT,
        author="x",
    )
    assert out.entity["weight"] == max(old, new)


def test_provenance_accumulates_without_duplicates() -> None:
    old = make_entity("rastro.Domain", "a.com", provenance=[prov(1), prov(2)])
    new = make_entity("rastro.Domain", "a.com", provenance=[prov(2), prov(3)])
    out = merge(old, new, CAT, author="x").entity
    assert [p["id"] for p in out["provenance"]] == [prov(1)["id"], prov(2)["id"], prov(3)["id"]]


def test_position_and_other_fields() -> None:
    old = make_entity(
        "rastro.Domain",
        "a.com",
        x=1.5,
        y=-2.0,
        display_overrides={"color": "#f00", "size": 2},
        overlays=[{"kind": "text", "position": "n", "value": "A"}],
    )
    new = make_entity(
        "rastro.Domain",
        "a.com",
        x=99.0,
        y=99.0,
        pinned=True,
        display_overrides={"color": "#0f0"},
        overlays=[
            {"kind": "text", "position": "n", "value": "A"},
            {"kind": "color", "position": "se", "value": "#00f"},
        ],
        updated_at=T1,
    )
    out = merge(old, new, CAT, author="x").entity
    assert (out["x"], out["y"]) == (1.5, -2.0)
    assert out["pinned"] is True
    assert out["display_overrides"] == {"color": "#0f0", "size": 2}
    assert len(out["overlays"]) == 2
    assert out["updated_at"] == T1


def test_overlays_are_capped_at_8() -> None:
    ov = [{"kind": "text", "position": "n", "value": str(i)} for i in range(8)]
    old = make_entity("rastro.Domain", "a.com", overlays=ov[:6])
    new = make_entity(
        "rastro.Domain",
        "a.com",
        overlays=[*ov[4:], {"kind": "text", "position": "s", "value": "z"}],
    )
    assert len(merge(old, new, CAT, author="x").entity["overlays"]) == 8


def test_merge_does_not_mutate_inputs() -> None:
    old = make_entity(
        "rastro.Domain", "a.com", properties={"registrar": "R1"}, provenance=[prov(1)]
    )
    new = make_entity(
        "rastro.Domain", "a.com", properties={"registrar": "R2"}, provenance=[prov(2)]
    )
    snap = copy.deepcopy((old, new))
    merge(old, new, CAT, author="x")
    assert (old, new) == snap


# --- Elección de la candidata ------------------------------------------------------------------


def test_pick_target_skips_strict_conflicts_and_keeps_order() -> None:
    x = make_entity("rastro.SocialProfile", "@ana", properties={"platform": "x"})
    m = make_entity("rastro.SocialProfile", "@ana", properties={"platform": "mastodon"})
    new = make_entity("rastro.SocialProfile", "@Ana", properties={"platform": "mastodon"})
    assert pick_target(CAT, new, [x, m]) is m
    loose = make_entity("rastro.SocialProfile", "@ana")
    assert pick_target(CAT, loose, [x, m]) is x  # la primera compatible
    assert pick_target(CAT, make_entity("rastro.Phrase", "@ana"), [x, m]) is None


# --- Regla 6: reasignación de enlaces ---------------------------------------------------


def test_reassign_moves_links_to_survivor() -> None:
    a, b, c = (make_entity("rastro.Domain", v) for v in ("a.com", "b.com", "c.com"))
    l1 = make_link(a, c, "dns")
    plan = reassign_links(a["id"], b["id"], [l1], [])
    assert plan.deletes == []
    [(moved, before)] = plan.upserts
    assert before is l1
    assert (
        moved["id"] == l1["id"] and moved["source_id"] == b["id"] and moved["target_id"] == c["id"]
    )


def test_reassign_merges_duplicates_summing_count() -> None:
    a, b, c = (make_entity("rastro.Domain", v) for v in ("a.com", "b.com", "c.com"))
    la = make_link(a, c, "dns", count=2, properties={"p": 1}, provenance=[prov(1)], manual=False)
    lb = make_link(b, c, "dns", count=3, provenance=[prov(2)], manual=False)
    plan = reassign_links(a["id"], b["id"], [la], [lb])
    assert plan.deletes == [la]
    [(merged, before)] = plan.upserts
    assert before is lb
    assert merged["id"] == lb["id"] and merged["count"] == 5
    assert merged["properties"] == {"p": 1}
    assert [p["id"] for p in merged["provenance"]] == [prov(2)["id"], prov(1)["id"]]


def test_reassign_different_label_is_not_duplicate() -> None:
    a, b, c = (make_entity("rastro.Domain", v) for v in ("a.com", "b.com", "c.com"))
    plan = reassign_links(a["id"], b["id"], [make_link(a, c, "x")], [make_link(b, c, "y")])
    assert plan.deletes == [] and len(plan.upserts) == 1


def test_reassign_drops_self_links() -> None:
    a, b = make_entity("rastro.Domain", "a.com"), make_entity("rastro.Domain", "b.com")
    ab, ba = make_link(a, b, "r"), make_link(b, a, "r")
    plan = reassign_links(a["id"], b["id"], [ab, ba], [ab, ba])
    assert sorted(lk["id"] for lk in plan.deletes) == sorted([ab["id"], ba["id"]])
    assert plan.upserts == []


def test_reassign_incoming_direction_and_chained_duplicates() -> None:
    a, b, c = (make_entity("rastro.Domain", v) for v in ("a.com", "b.com", "c.com"))
    ca = make_link(c, a, "r", count=1)
    cb = make_link(c, b, "r", count=4)
    plan = reassign_links(a["id"], b["id"], [ca], [cb])
    [(merged, _)] = plan.upserts
    assert merged["id"] == cb["id"] and merged["count"] == 5 and plan.deletes == [ca]


def test_reassign_is_deterministic_regardless_of_input_order() -> None:
    a, b, c, d = (make_entity("rastro.Domain", v) for v in ("a.com", "b.com", "c.com", "d.com"))
    links = [make_link(a, c, "r"), make_link(a, d, "r"), make_link(d, a, "s")]
    p1 = reassign_links(a["id"], b["id"], links, [])
    p2 = reassign_links(a["id"], b["id"], list(reversed(links)), [])
    assert p1 == p2


# --- Determinismo (propiedades) --------------------------------------------------------------

_TYPES = st.sampled_from(["rastro.DNSName", "rastro.Domain", "rastro.MXRecord", "rastro.Website"])
_PROPS = st.dictionaries(
    st.sampled_from(["registrar", "whois_info", "tag"]), st.text(max_size=3), max_size=3
)


@given(
    _TYPES, _TYPES, _PROPS, _PROPS, st.integers(0, 100), st.integers(0, 100), st.text(max_size=5)
)
def test_merge_is_deterministic(
    t1: str, t2: str, p1: dict[str, str], p2: dict[str, str], w1: int, w2: int, note: str
) -> None:
    old = make_entity(
        t1, "a.com", properties=p1, weight=w1, id="00000000-0000-0000-0000-000000000001"
    )
    new = make_entity(
        t2, "A.com", properties=p2, weight=w2, note=note, id="00000000-0000-0000-0000-000000000002"
    )
    if not can_merge(CAT, old, new):
        return
    r1, r2 = (
        merge(old, new, CAT, author="x"),
        merge(copy.deepcopy(old), copy.deepcopy(new), CAT, author="x"),
    )
    assert r1 == r2
    assert r1.entity["weight"] == max(w1, w2)
    assert set(r1.entity["properties"]) == set(p1) | set(p2) | {"fqdn"}
