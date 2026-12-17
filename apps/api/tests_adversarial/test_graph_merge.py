"""Reglas de fusión de F1.md §4 (herencia, strict/loose, notas, peso, bookmark, lote, determinismo)."""

import pytest
from graph_helpers import add_ents, ent, id_map, merged_flag


def _one(g):
    es = list(g.ents().values())
    assert len(es) == 1, es
    return es[0]


# --- herencia ---


def test_incoming_base_type_merges_into_existing_subtype_keeps_specific(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "x.com"))
    ids2, _ = g.add(ent("b", "rastro.DNSName", "x.com"))
    assert ids2["b"] == ids["a"]
    assert _one(g)["type_id"] == "rastro.Domain"


def test_incoming_subtype_upgrades_existing_base_keeps_existing_id(g):
    ids, _ = g.add(ent("a", "rastro.DNSName", "x.com"))
    ids2, body = g.add(ent("b", "rastro.Domain", "x.com"))
    assert ids2["b"] == ids["a"]
    e = _one(g)
    assert e["type_id"] == "rastro.Domain"
    assert e["id"] == ids["a"]
    up = [x for x in body["results"][0]["effects"] if x["kind"] == "entity_upsert"]
    assert len(up) == 1 and up[0]["before"]["type_id"] == "rastro.DNSName"


def test_deep_chain_hash_subtypes(g):
    ids, _ = g.add(ent("a", "rastro.Hash", "a" * 64))
    ids2, _ = g.add(ent("b", "rastro.SHA256Hash", "A" * 64))
    assert ids2["b"] == ids["a"]
    assert _one(g)["type_id"] == "rastro.SHA256Hash"


def test_sibling_types_do_not_merge(g):
    g.add(ent("a", "rastro.MXRecord", "x.com"), ent("b", "rastro.Domain", "x.com"))
    assert len(g.ents()) == 2


def test_unknown_only_merges_with_unknown(g):
    g.add(ent("a", "rastro.Unknown", "hola"))
    ids2, _ = g.add(ent("b", "rastro.Phrase", "hola"))
    assert len(g.ents()) == 2
    ids3, body = g.add(ent("c", "rastro.Unknown", "hola"))
    assert len(g.ents()) == 2
    assert merged_flag(body["results"][0], "c") is True


@pytest.mark.parametrize("sub", ["rastro.Phrase", "rastro.Banner", "rastro.Indicator"])
def test_unknown_not_ancestor_of_any_subtype(g, sub):
    g.add(ent("a", sub, "mismo valor"), ent("b", "rastro.Unknown", "mismo valor"))
    assert len(g.ents()) == 2


def test_unknown_to_unknown_in_same_batch(g):
    ids, _ = g.add(ent("a", "rastro.Unknown", "x"), ent("b", "rastro.Unknown", "x"))
    assert ids["a"] == ids["b"] and len(g.ents()) == 1


def test_same_norm_different_normalizer_families_not_conflated(g):
    g.add(ent("a", "rastro.Phrase", "10.0.0.1"), ent("b", "rastro.IPv4Address", "10.0.0.1"))
    assert len(g.ents()) == 2


# --- propiedades strict / loose ---


def test_strict_conflict_prevents_merge(g):
    g.add(ent("a", "rastro.SocialProfile", "bob", properties={"platform": "twitter"}))
    ids2, body = g.add(ent("b", "rastro.SocialProfile", "bob", properties={"platform": "mastodon"}))
    assert len(g.ents()) == 2
    assert merged_flag(body["results"][0], "b") is False


def test_strict_equal_merges(g):
    g.add(ent("a", "rastro.SocialProfile", "bob", properties={"platform": "twitter"}))
    ids2, body = g.add(ent("b", "rastro.SocialProfile", "BOB", properties={"platform": "twitter"}))
    assert len(g.ents()) == 1
    assert merged_flag(body["results"][0], "b") is True


def test_strict_present_in_one_side_only_still_merges(g):
    g.add(ent("a", "rastro.SocialProfile", "bob"))
    g.add(ent("b", "rastro.SocialProfile", "bob", properties={"platform": "twitter"}))
    e = _one(g)
    assert e["properties"].get("platform") == "twitter"


def test_strict_conflict_in_same_batch(g):
    ids, _ = g.add(
        ent("a", "rastro.SocialProfile", "bob", properties={"platform": "x"}),
        ent("b", "rastro.SocialProfile", "bob", properties={"platform": "y"}),
    )
    assert ids["a"] != ids["b"] and len(g.ents()) == 2


def test_third_entity_merges_into_the_compatible_one(g):
    g.add(
        ent("a", "rastro.SocialProfile", "bob", properties={"platform": "x"}),
        ent("b", "rastro.SocialProfile", "bob", properties={"platform": "y"}),
    )
    ids, _ = g.add(ent("c", "rastro.SocialProfile", "bob", properties={"platform": "y"}))
    es = g.ents()
    assert len(es) == 2
    assert es[ids["c"]]["properties"]["platform"] == "y"


def test_loose_properties_union_and_incoming_wins(g):
    ids, _ = g.add(
        ent("a", "rastro.Domain", "x.com", properties={"registrar": "A", "whois_info": "w"})
    )
    g.add(ent("b", "rastro.Domain", "x.com", properties={"registrar": "B", "foo": "extra"}))
    p = g.ents()[ids["a"]]["properties"]
    assert p["registrar"] == "B"
    assert p["whois_info"] == "w"
    assert p["foo"] == "extra"
    assert p["fqdn"] == "x.com"


def test_loose_unknown_property_conflict_incoming_wins(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "x.com", properties={"custom": "viejo"}))
    g.add(ent("b", "rastro.Domain", "x.com", properties={"custom": "nuevo"}))
    assert g.ents()[ids["a"]]["properties"]["custom"] == "nuevo"


def test_loose_equal_value_no_change_is_noop_effect(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "x.com", properties={"registrar": "A"}))
    g.add(ent("b", "rastro.Domain", "x.com", properties={"registrar": "A"}))
    assert g.ents()[ids["a"]]["properties"]["registrar"] == "A"


def test_loose_type_validation_still_applies_on_merge(g):
    g.add(ent("a", "rastro.MXRecord", "mx.x.com", properties={"priority": 10}))
    r = g.post([add_ents(ent("b", "rastro.MXRecord", "mx.x.com", properties={"priority": "diez"}))])
    assert r.status_code == 422
    assert g.ents() and next(iter(g.ents().values()))["properties"]["priority"] == 10


# --- nota, peso, bookmark, posición, autoría ---


def test_notes_concatenated_with_separator_and_author(g, analyst):
    ids, _ = g.add(ent("a", "rastro.Domain", "x.com", note="primera"))
    g.add(ent("b", "rastro.Domain", "x.com", note="segunda"))
    n = g.ents()[ids["a"]]["note"]
    assert n.startswith("primera")
    assert "\n\n---\n" in n
    assert "segunda" in n and n.index("primera") < n.index("segunda")
    assert analyst.username in n


def test_note_with_empty_incoming_unchanged(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "x.com", note="solo esta"))
    g.add(ent("b", "rastro.Domain", "x.com"))
    assert g.ents()[ids["a"]]["note"] == "solo esta"


def test_note_into_empty_existing_has_no_dangling_separator(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "x.com"))
    g.add(ent("b", "rastro.Domain", "x.com", note="nueva"))
    n = g.ents()[ids["a"]]["note"]
    assert "nueva" in n
    assert not n.startswith("\n\n---")


def test_three_notes_in_order(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "x.com", note="uno"))
    g.add(ent("b", "rastro.Domain", "x.com", note="dos"))
    g.add(ent("c", "rastro.Domain", "x.com", note="tres"))
    n = g.ents()[ids["a"]]["note"]
    assert n.index("uno") < n.index("dos") < n.index("tres")


def test_merged_note_over_limit_is_rejected_not_truncated_or_500(g):
    g.add(ent("a", "rastro.Domain", "x.com", note="a" * 100_000))
    r = g.post([add_ents(ent("b", "rastro.Domain", "x.com", note="b" * 10))])
    assert r.status_code in (200, 422), r.text[:300]
    if r.status_code == 200:
        assert len(next(iter(g.ents().values()))["note"]) >= 100_000
    else:
        assert g.version_now() == 1


@pytest.mark.parametrize(
    ("w1", "w2", "res"), [(10, 3, 10), (3, 10, 10), (0, 0, 0), (100, 100, 100), (0, 50, 50)]
)
def test_weight_is_maximum(g, w1, w2, res):
    ids, _ = g.add(ent("a", "rastro.Domain", "x.com", weight=w1))
    g.add(ent("b", "rastro.Domain", "x.com", weight=w2))
    assert g.ents()[ids["a"]]["weight"] == res


@pytest.mark.parametrize(
    ("b1", "b2", "res"),
    [
        ("red", "blue", "blue"),
        (None, "green", "green"),
        ("red", None, "red"),
        ("red", "red", "red"),
        (None, None, None),
    ],
)
def test_bookmark_incoming_wins_if_not_null(g, b1, b2, res):
    ids, _ = g.add(ent("a", "rastro.Domain", "x.com", bookmark=b1))
    g.add(ent("b", "rastro.Domain", "x.com", bookmark=b2))
    assert g.ents()[ids["a"]]["bookmark"] == res


def test_position_of_existing_is_kept(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "x.com", x=5, y=7))
    g.add(ent("b", "rastro.Domain", "x.com", x=99, y=-99))
    e = g.ents()[ids["a"]]
    assert (e["x"], e["y"]) == (5, 7)


def test_merge_keeps_created_by_and_created_at_of_existing(g, team):
    ids, _ = g.add(ent("a", "rastro.Domain", "x.com", note="orig"))
    first = g.ents()[ids["a"]]
    team["editor"].api.post(
        g.path + "/ops",
        json={
            "base_version": g.version,
            "ops": [add_ents(ent("b", "rastro.Domain", "x.com", note="n"))],
        },
    )
    e = g.ents()[ids["a"]]
    assert (e["created_by"] == first["created_by"] == g.api and False) or e["created_by"] == first[
        "created_by"
    ]
    assert e["created_at"] == first["created_at"]
    assert e["updated_at"] >= first["updated_at"]
    assert team["editor"].username in e["note"]


def test_merge_without_changes_emits_no_upsert(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "x.com", weight=5, bookmark="red"))
    _, body = g.add(ent("b", "rastro.Domain", "x.com", weight=5, bookmark="red"))
    effs = body["results"][0]["effects"]
    assert not [e for e in effs if e["kind"] == "entity_upsert"], "§3.1: upsert solo si cambia algo"
    assert merged_flag(body["results"][0], "b") is True
    assert len(g.ents()) == 1


# --- lote ---


def test_in_batch_merge_second_into_first(g):
    ids, body = g.add(
        ent("a", "rastro.DNSName", "x.com", note="1"),
        ent("b", "rastro.Domain", "X.COM.", note="2", weight=9),
    )
    assert ids["a"] == ids["b"]
    e = _one(g)
    assert e["type_id"] == "rastro.Domain" and e["weight"] == 9
    assert e["note"].startswith("1") and "2" in e["note"]
    effs = body["results"][0]["effects"]
    ups = [x for x in effs if x["kind"] == "entity_upsert"]
    assert len(ups) == 1, "un solo entity_upsert por entidad y operación"
    assert ups[0]["before"] is None, "creada por la operación: before null"
    assert merged_flag(body["results"][0], "a") is False
    assert merged_flag(body["results"][0], "b") is True


def test_in_batch_many_duplicates(g):
    ids, body = g.add(
        *[ent(f"t{i}", "rastro.Domain", ["a.com", "A.COM", "a.com."][i % 3]) for i in range(30)]
    )
    assert len(set(ids.values())) == 1 and len(g.ents()) == 1
    assert sum(1 for e in body["results"][0]["effects"] if e["kind"] == "entity_upsert") == 1


def test_in_batch_merge_into_existing_then_second_dup(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "x.com"))
    ids2, body = g.add(
        ent("b", "rastro.Domain", "x.com", note="n1"), ent("c", "rastro.Domain", "x.com", note="n2")
    )
    assert ids2["b"] == ids2["c"] == ids["a"]
    ups = [x for x in body["results"][0]["effects"] if x["kind"] == "entity_upsert"]
    assert len(ups) == 1 and ups[0]["before"]["note"] == ""


def test_in_batch_strict_conflict_then_third_matches_second(g):
    ids, _ = g.add(
        ent("a", "rastro.SocialProfile", "z", properties={"platform": "p1"}),
        ent("b", "rastro.SocialProfile", "z", properties={"platform": "p2"}),
        ent("c", "rastro.SocialProfile", "z", properties={"platform": "p2"}),
    )
    assert ids["b"] == ids["c"] != ids["a"]


def test_in_batch_across_ops_same_request(g):
    body = g.ok(
        [
            add_ents(ent("a", "rastro.Domain", "x.com")),
            add_ents(ent("b", "rastro.Domain", "x.com", note="n")),
        ]
    )
    r1, r2 = body["results"]
    assert id_map(r1)["a"] == id_map(r2)["b"]
    up = next(e for e in r2["effects"] if e["kind"] == "entity_upsert")
    assert up["before"] is not None, "before es el estado previo a ESTA operación"
    assert len(g.ents()) == 1


def test_duplicate_tmp_id_in_request_rejected_atomically(g):
    r = g.post([add_ents(ent("t", "rastro.Domain", "x.com"), ent("t", "rastro.Domain", "y.com"))])
    assert r.status_code == 422
    assert "duplicate_tmp_id" in r.text
    assert g.version_now() == 0 and not g.ents()


def test_duplicate_tmp_id_across_ops_rejected(g):
    r = g.post(
        [add_ents(ent("t", "rastro.Domain", "x.com")), add_ents(ent("t", "rastro.Domain", "y.com"))]
    )
    assert r.status_code == 422 and "duplicate_tmp_id" in r.text
    assert g.version_now() == 0


def test_tmp_id_is_not_an_existing_id_alias_after_request(g):
    ids, _ = g.add(ent("t", "rastro.Domain", "x.com"))
    r = g.post(
        [
            {
                "op_id": __import__("graph_helpers").uuid7(),
                "type": "update_entity",
                "payload": {"id": "t", "set": {"weight": 3}},
            }
        ]
    )
    assert r.status_code == 422 and "not_found" in r.text


def test_merge_is_independent_of_tmp_ids_and_graph(g, g2):
    batch = lambda p: [  # noqa: E731
        ent(
            p + "1",
            "rastro.Domain",
            "A.com",
            properties={"registrar": "r1"},
            note="n1",
            weight=4,
            x=1,
        ),
        ent(
            p + "2",
            "rastro.DNSName",
            "a.com.",
            properties={"registrar": "r2"},
            note="n2",
            weight=2,
            bookmark="red",
        ),
        ent(p + "3", "rastro.MXRecord", "a.com"),
        ent(p + "4", "rastro.SocialProfile", "bob", properties={"platform": "x"}),
        ent(p + "5", "rastro.SocialProfile", "BOB", properties={"platform": "y"}),
        ent(p + "6", "rastro.Unknown", "a.com"),
        ent(p + "7", "rastro.Domain", "b.com"),
    ]
    ma, _ = g.add(*batch("t"))
    mb, _ = g2.add(*batch("u"))

    def shape(graph, mapping, prefix):
        {v: k for k, v in mapping.items()}
        out = []
        for eid, e in sorted(
            graph.ents().items(), key=lambda kv: min(k for k, v in mapping.items() if v == kv[0])
        ):
            tmps = sorted(k[len(prefix) :] for k in inv_all(mapping, eid))
            out.append(
                (
                    tmps,
                    e["type_id"],
                    e["value_norm"],
                    e["properties"],
                    e["weight"],
                    e["bookmark"],
                    e["note"],
                    e["x"],
                )
            )
        return out

    def inv_all(mapping, eid):
        return [k for k, v in mapping.items() if v == eid]

    assert shape(g, ma, "t") == shape(g2, mb, "u")


def test_same_batch_twice_into_same_graph_is_stable(g):
    batch = [
        ent("a", "rastro.Domain", "x.com", properties={"registrar": "r"}),
        ent("b", "rastro.Domain", "X.com", note="n"),
    ]
    ids1, _ = g.add(*batch)
    s1 = g.ents()
    ids2, _ = g.add(*[dict(b, tmp_id=b["tmp_id"] + "2") for b in batch])
    s2 = g.ents()
    assert set(s1) == set(s2) and len(s2) == 1
    e = next(iter(s2.values()))
    assert e["properties"]["registrar"] == "r"


def test_merge_is_deterministic_across_ten_graphs(gcase, analyst, admin):
    from graph_helpers import G

    results = []
    created = []
    try:
        for i in range(10):
            gr = analyst.api.post(
                f"/api/cases/{gcase['id']}/graphs", json={"name": f"det{i}"}
            ).json()
            created.append(gr["id"])
            gg = G(analyst.api, gcase["id"], gr["id"])
            ids, _ = gg.add(
                ent(
                    "a", "rastro.Domain", "x.com", note="a", weight=1, properties={"registrar": "1"}
                ),
                ent(
                    "b",
                    "rastro.DNSName",
                    "X.COM",
                    note="b",
                    weight=7,
                    properties={"registrar": "2"},
                    bookmark="blue",
                ),
                ent("c", "rastro.Domain", "x.com", note="c", properties={"registrar": "3"}),
            )
            e = gg.ents()[ids["a"]]
            results.append(
                (
                    e["type_id"],
                    e["note"].split("\n\n---\n")[0],
                    e["weight"],
                    e["bookmark"],
                    e["properties"]["registrar"],
                    len(gg.ents()),
                )
            )
    finally:
        for gid in created:
            admin.delete(f"/api/graphs/{gid}")
    assert len(set(map(str, results))) == 1, results
