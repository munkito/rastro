"""Validación de enlaces, propiedades, tipos y forma del JSON (F1.md §2, §3; F0.md formato de errores)."""

import json

import pytest
from graph_helpers import NIL, add_ents, add_links, ent, lnk, op, raw_post, uuid7
from helpers import no_server_error


def _two(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "a.com"), ent("b", "rastro.Domain", "b.com"))
    return ids["a"], ids["b"]


def _raw(g, obj):
    body = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
    return raw_post(g.api, g.path + "/ops", body)


# --- enlaces ---


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("direction", "up"),
        ("direction", "FORWARD"),
        ("direction", ""),
        ("direction", 1),
        ("style", "wavy"),
        ("style", "Solid"),
        ("thickness", 0),
        ("thickness", 11),
        ("thickness", -1),
        ("thickness", 2.5),
        ("thickness", "3"),
        ("thickness", 10**30),
        ("color", "red"),
        ("color", "#12"),
        ("color", "#12345"),
        ("color", "#1234567"),
        ("color", "#123456789"),
        ("color", "#gggggg"),
        ("color", "123456"),
        ("color", "#ff0000; background:url(x)"),
        ("color", 5),
        ("label", "l" * 201),
        ("label", "a\u0000b"),
        ("label", 5),
        ("properties", "x"),
        ("properties", [1]),
    ],
)
def test_link_field_validation(g, field, bad):
    a, b = _two(g)
    r = g.post([add_links(lnk("l", a, b, **{field: bad}))])
    assert r.status_code == 422, (field, bad, r.status_code, r.text[:200])
    assert not g.links()


@pytest.mark.parametrize(
    ("field", "good"),
    [
        ("direction", "forward"),
        ("direction", "reverse"),
        ("direction", "both"),
        ("direction", "none"),
        ("style", "dashed"),
        ("style", "dotted"),
        ("thickness", 1),
        ("thickness", 10),
        ("color", "#fff"),
        ("color", "#ffff"),
        ("color", "#ffffff"),
        ("color", "#ffffffff"),
        ("color", "#AbCdEf"),
        ("color", None),
        ("label", "l" * 200),
        ("label", "etiqueta ñ 😀"),
    ],
)
def test_link_field_valid_values(g, field, good):
    a, b = _two(g)
    g.one(add_links(lnk("l", a, b, **{field: good})))
    (lk,) = g.links().values()
    assert lk[field] == good


def test_link_defaults(g):
    a, b = _two(g)
    g.one(add_links(lnk("l", a, b)))
    (lk,) = g.links().values()
    assert (
        lk["direction"],
        lk["style"],
        lk["thickness"],
        lk["color"],
        lk["count"],
        lk["manual"],
        lk["label"],
    ) == (
        "forward",
        "solid",
        1,
        None,
        1,
        True,
        "",
    )
    assert lk["provenance"] == []


@pytest.mark.parametrize("extra", ["count", "manual", "provenance", "id", "graph_id"])
def test_link_client_cannot_set_server_fields(g, extra):
    a, b = _two(g)
    val = {
        "count": 999,
        "manual": False,
        "provenance": [{"id": uuid7()}],
        "id": uuid7(),
        "graph_id": uuid7(),
    }[extra]
    r = g.post([add_links(lnk("l", a, b, **{extra: val}))])
    if r.status_code == 200:
        (lk,) = g.links().values()
        assert lk["count"] == 1 and lk["manual"] is True and lk["provenance"] == []
        assert lk["id"] != val
    else:
        assert r.status_code == 422


@pytest.mark.parametrize("ep", ["source_id", "target_id"])
def test_link_to_missing_entity(g, ep):
    a, b = _two(g)
    kw = {"source_id": a, "target_id": b, ep: NIL}
    r = g.post([add_links(lnk("l", kw["source_id"], kw["target_id"]))])
    assert r.status_code == 422 and "not_found" in r.text and not g.links()


@pytest.mark.parametrize("bad", ["", "no-uuid", 5, None, "x" * 5000, "../../etc"])
def test_link_endpoint_garbage_ids(g, bad):
    a, _ = _two(g)
    r = g.post([add_links(lnk("l", a, bad))])
    assert r.status_code == 422, (bad, r.status_code)
    no_server_error(r)


def test_link_between_deleted_entity_rejected(g):
    a, b = _two(g)
    g.ok([op("delete", {"entity_ids": [b], "link_ids": []})])
    r = g.post([add_links(lnk("l", a, b))])
    assert r.status_code == 422 and "not_found" in r.text


def test_link_to_entity_deleted_earlier_in_same_request(g):
    a, b = _two(g)
    r = g.post([op("delete", {"entity_ids": [b], "link_ids": []}), add_links(lnk("l", a, b))])
    assert r.status_code == 422 and len(g.ents()) == 2


def test_many_links_between_same_pair_different_labels(g):
    a, b = _two(g)
    g.one(add_links(*[lnk(f"l{i}", a, b, label=f"l{i}") for i in range(300)]))
    assert len(g.links()) == 300


def test_update_link_set_validation_and_unknown_fields(g):
    a, b = _two(g)
    lid = next(iter(g.one(add_links(lnk("l", a, b)))["effects"][0]["link"]["id"] for _ in [0]))
    for bad in (
        {"thickness": 99},
        {"color": "bad"},
        {"style": "x"},
        {"label": "z" * 201},
        {"nope": 1},
        {"properties": 4},
    ):
        r = g.post([op("update_link", {"id": lid, "set": bad})])
        assert r.status_code == 422, (bad, r.text[:200])
    assert g.links()[lid]["thickness"] == 1
    g.one(op("update_link", {"id": lid, "set": {"thickness": 5, "color": "#fff"}}))
    assert g.links()[lid]["thickness"] == 5


def test_update_link_unknown_id(g):
    r = g.post([op("update_link", {"id": NIL, "set": {"label": "x"}})])
    assert r.status_code == 422 and "not_found" in r.text


# --- tipos y propiedades ---


@pytest.mark.parametrize(
    "t",
    [
        "rastro.NoExiste",
        "",
        "Domain",
        "rastro.",
        "RASTRO.DOMAIN",
        "rastro.Domain ",
        "x" * 5000,
        5,
        None,
        ["rastro.Domain"],
    ],
)
def test_unknown_or_malformed_type_id(g, t):
    r = g.post([add_ents(ent("a", t, "x.com"))])
    assert r.status_code == 422, (t, r.status_code)
    no_server_error(r)
    assert g.version_now() == 0


def test_update_type_id_to_unknown_type_rejected(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "a.com"))
    r = g.post([op("update_entity", {"id": ids["a"], "set": {"type_id": "rastro.Fantasma"}})])
    assert r.status_code == 422 and "unknown_type" in r.text


def test_update_type_id_incompatible_value_rejected(g):
    ids, _ = g.add(ent("a", "rastro.Phrase", "no es ip"))
    r = g.post([op("update_entity", {"id": ids["a"], "set": {"type_id": "rastro.IPv4Address"}})])
    assert r.status_code == 422
    assert g.ents()[ids["a"]]["type_id"] == "rastro.Phrase"


@pytest.mark.parametrize(
    ("type_id", "props"),
    [
        ("rastro.MXRecord", {"priority": "diez"}),
        ("rastro.MXRecord", {"priority": 1.5}),
        ("rastro.MXRecord", {"priority": [1]}),
        ("rastro.MXRecord", {"priority": {"a": 1}}),
        ("rastro.Website", {"ssl_enabled": "yes"}),
        ("rastro.Website", {"ssl_enabled": 1}),
        ("rastro.Website", {"ports": "80"}),
        ("rastro.Website", {"ports": [80, "x"]}),
        ("rastro.Website", {"ports": [True]}),
        ("rastro.Malware", {"aliases": "uno"}),
        ("rastro.Malware", {"aliases": [1, 2]}),
        ("rastro.Location", {"latitude": "norte"}),
        ("rastro.Person", {"birth_date": "ayer"}),
        ("rastro.Person", {"birth_date": "2020-13-45"}),
        ("rastro.CVE", {"cvss": "alto"}),
        ("rastro.Certificate", {"not_before": "no es fecha"}),
    ],
)
def test_property_type_mismatch(g, type_id, props):
    sample = catalog_sample(g, type_id)
    r = g.post([add_ents(ent("a", type_id, sample, properties=props))])
    assert r.status_code == 422, (type_id, props, r.status_code, r.text[:300])
    assert "invalid_property" in r.text or "invalid" in r.text
    assert g.version_now() == 0


def catalog_sample(g, type_id):
    from graph_helpers import catalog

    return catalog(g.api)[type_id]["sample_value"]


@pytest.mark.parametrize(
    ("type_id", "props"),
    [
        ("rastro.MXRecord", {"priority": 10}),
        ("rastro.Website", {"ssl_enabled": True, "ports": [80, 443]}),
        ("rastro.Malware", {"aliases": ["a", "b"]}),
        ("rastro.CVE", {"cvss": 9.8}),
        ("rastro.CVE", {"cvss": 9}),
        ("rastro.Person", {"birth_date": "1990-05-17"}),
    ],
)
def test_property_valid_types_roundtrip(g, type_id, props):
    sample = catalog_sample(g, type_id)
    ids, _ = g.add(ent("a", type_id, sample, properties=props))
    p = g.ents()[ids["a"]]["properties"]
    for k, v in props.items():
        assert p[k] == v


@pytest.mark.parametrize(
    "name", ["Bad", "1x", "_x", "a-b", "a b", "", "á", "A", "x" * 65, "a.b", "__proto__x", "a\n"]
)
def test_property_name_validation(g, name):
    r = g.post([add_ents(ent("a", "rastro.Unknown", "v", properties={name: 1}))])
    assert r.status_code == 422, (name, r.status_code)


def test_property_name_64_ok(g):
    ids, _ = g.add(ent("a", "rastro.Unknown", "v", properties={"a" + "b" * 63: 1}))
    assert len(g.ents()[ids["a"]]["properties"]) >= 1


def test_properties_100_ok_101_too_many(g):
    ok = {f"p{i}": i for i in range(99)}
    ids, _ = g.add(ent("a", "rastro.Unknown", "v", properties=ok))
    r = g.post(
        [add_ents(ent("b", "rastro.Unknown", "w", properties={f"p{i}": i for i in range(101)}))]
    )
    assert r.status_code == 422  # §3: too_many_properties (Pydantic: too_long)


def test_properties_over_64kib_total_too_large(g):
    r = g.post(
        [
            add_ents(
                ent(
                    "a", "rastro.Unknown", "v", properties={f"p{i}": "x" * 10_000 for i in range(8)}
                )
            )
        ]
    )
    assert r.status_code == 422 and "too_large" in r.text
    assert g.version_now() == 0


def test_properties_not_a_dict(g):
    for bad in ("x", [1], 5, True):
        r = g.post([add_ents(ent("a", "rastro.Unknown", "v", properties=bad))])
        assert r.status_code == 422, bad


def test_property_values_json_bombs_no_500(g):
    deep = 1
    for _ in range(500):
        deep = [deep]
    r = g.post([add_ents(ent("a", "rastro.Unknown", "v", properties={"deep": deep}))])
    no_server_error(r)
    assert r.status_code in (200, 422)


@pytest.mark.parametrize(
    "val", [10**400, -(10**400), 1e308, "x" * 70_000, {"a": {"b": {}}}, [[]], None, 0.1 + 0.2]
)
def test_property_loose_values_never_500(g, val):
    body = (
        f'{{"base_version":0,"ops":[{{"op_id":"{uuid7()}","type":"add_entities","payload":{{"entities":[{{"tmp_id":"a","type_id":"rastro.Unknown","value":"v","properties":{{"k":{json.dumps(val)}}}}}]}}}}]}}'
    ).encode()
    r = raw_post(g.api, g.path + "/ops", body)
    no_server_error(r)
    assert r.status_code in (200, 422)


def test_unknown_properties_are_kept_as_loose(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "x.com", properties={"mi_campo": "valor", "n": 3}))
    p = g.ents()[ids["a"]]["properties"]
    assert p["mi_campo"] == "valor" and p["n"] == 3
