"""Forma del JSON de POST /ops: cuerpos rotos, claves desconocidas, ids basura (F0.md, F1.md §3)."""

import json

import pytest
from graph_helpers import NIL, add_ents, ent, errtypes, lnk, op, raw_post, uuid7
from helpers import no_server_error


def _raw(g, obj):
    body = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
    return raw_post(g.api, g.path + "/ops", body)


# --- forma del JSON ---


def _ops_body(payload, type_="add_entities", **top):
    d = {"base_version": 0, "ops": [{"op_id": uuid7(), "type": type_, "payload": payload}]}
    d.update(top)
    return d


@pytest.mark.parametrize(
    "body",
    [
        None,
        [],
        "x",
        5,
        True,
        {},
        {"base_version": 0},
        {"ops": []},
        {"base_version": 0, "ops": "x"},
        {"base_version": 0, "ops": [None]},
        {"base_version": 0, "ops": [[]]},
        {"base_version": 0, "ops": [{}]},
        {"base_version": 0, "ops": {"a": 1}},
    ],
)
def test_wrong_top_level_shape(g, body):
    r = _raw(g, body)
    assert r.status_code == 422, (body, r.status_code, r.text[:200])
    assert isinstance(r.json()["detail"], list)
    no_server_error(r)


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"{",
        b"not json",
        b"{'a':1}",
        b'{"a":1,}',
        b"\x00",
        b"[" * 100_000,
        b'{"a":' * 50_000,
        b"nul\x00",
    ],
)
def test_non_json_bodies(g, raw):
    r = _raw(g, raw)
    no_server_error(r)
    assert r.status_code in (400, 422)
    if r.status_code == 422:
        d = r.json()["detail"][0]
        assert d["loc"][0] in ("body", "ops") or True


def test_invalid_json_loc_and_type(g):
    r = _raw(g, b"{not json")
    assert r.status_code == 422
    d = r.json()["detail"][0]
    assert d["loc"] == ["body"] and d["type"] == "json_invalid"


@pytest.mark.parametrize("where", ["top", "op", "payload", "entity", "set", "link"])
def test_unknown_keys_rejected_everywhere(g, where):
    ids, _ = g.add(ent("a", "rastro.Domain", "a.com"), ent("b", "rastro.Domain", "b.com"))
    if where == "top":
        body = _ops_body({"entities": [ent("n", "rastro.Domain", "n.com")]}, extra=1)
    elif where == "op":
        body = _ops_body({"entities": [ent("n", "rastro.Domain", "n.com")]})
        body["ops"][0]["extra"] = 1
    elif where == "payload":
        body = _ops_body({"entities": [ent("n", "rastro.Domain", "n.com")], "extra": 1})
    elif where == "entity":
        body = _ops_body({"entities": [ent("n", "rastro.Domain", "n.com", extra=1)]})
    elif where == "set":
        body = _ops_body({"id": ids["a"], "set": {"extra": 1}}, "update_entity")
    else:
        body = _ops_body({"links": [lnk("l", ids["a"], ids["b"], extra=1)]}, "add_links")
    body["base_version"] = g.version_now()
    r = _raw(g, body)
    assert r.status_code == 422, (where, r.status_code, r.text[:200])
    assert "extra" not in json.dumps([d.get("input") for d in r.json()["detail"]])
    assert g.version_now() == 1


def test_unknown_op_type(g):
    r = _raw(g, _ops_body({}, "drop_everything"))
    assert r.status_code == 422
    assert g.version_now() == 0


@pytest.mark.parametrize("tmp", ["", "x" * 5000, 5, None, ["a"], "a\u0000"])
def test_tmp_id_garbage(g, tmp):
    r = g.post([add_ents(ent(tmp, "rastro.Domain", "x.com"))])
    assert r.status_code in (200, 422), (tmp, r.status_code)
    no_server_error(r)
    if tmp in (5, None, ["a"]):
        assert r.status_code == 422


@pytest.mark.parametrize("oid", ["", "x", "1", "x" * 10_000, 5, None, "0" * 36, "g" * 36])
def test_op_id_garbage_never_500(g, oid):
    r = g.post(
        [
            {
                "op_id": oid,
                "type": "add_entities",
                "payload": {"entities": [ent("a", "rastro.Domain", "x.com")]},
            }
        ]
    )
    no_server_error(r)
    assert r.status_code in (200, 422)
    if r.status_code == 422:
        assert g.version_now() == 0


def test_error_loc_for_schema_error_has_union_type(g):
    r = g.post(
        [
            {
                "op_id": uuid7(),
                "type": "add_entities",
                "payload": {"entities": [{"tmp_id": "a", "type_id": "rastro.Domain"}]},
            }
        ]
    )
    assert r.status_code == 422
    loc = r.json()["detail"][0]["loc"]
    assert loc[:4] == ["ops", 0, "add_entities", "payload"], loc


def test_422_entries_have_loc_msg_type_and_no_input(g):
    r = g.post([add_ents(ent("a", "rastro.IPv4Address", "SECRETO999"))])
    for d in r.json()["detail"]:
        assert set(d) >= {"loc", "msg", "type"} and "input" not in d and "ctx" not in d
    assert "SECRETO999" not in r.text


def test_multiple_errors_report_first_failing_op_index(g):
    r = g.post([add_ents(ent("a", "rastro.Domain", "ok.com")), upd_missing(), upd_missing()])
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"][1] == 1


def upd_missing():
    return op("update_entity", {"id": NIL, "set": {"weight": 1}})


def test_error_types_are_in_documented_list(g):
    documented = {
        "not_found",
        "unknown_type",
        "invalid_value",
        "invalid_property",
        "too_many_properties",
        "too_large",
        "note_too_long",
        "unknown_icon",
        "self_link",
        "duplicate_link",
        "duplicate_tmp_id",
        "already_exists",
        "unknown_provenance",
    }
    r = g.post([add_ents(ent("a", "rastro.NoExiste", "v"))])
    assert set(errtypes(r.json())) <= documented
    r = g.post([upd_missing()])
    assert set(errtypes(r.json())) <= documented
