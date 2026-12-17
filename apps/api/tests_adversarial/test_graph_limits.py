"""Límites de tamaño y de campos de entidades (F1.md §2, §3; RNF-01)."""

import json

import pytest
from graph_helpers import add_ents, catalog, ent, move, op, raw_post, uuid7
from helpers import no_server_error

MiB = 1024 * 1024


def _post_raw(g, content, **kw):
    return raw_post(g.api, g.path + "/ops", content, **kw)


# --- número de operaciones y tamaño del cuerpo ---


def test_5000_ops_accepted_and_5001_rejected_422(g):
    # Ajuste explicado: el contrato F1 v0.3 (§8) fija 422 `too_long` con
    # loc ["ops"] para más de 5.000 operaciones; 413 queda solo para el
    # cuerpo de más de 5 MiB (probado abajo).
    [
        op("update_entity", {"id": "00000000-0000-0000-0000-000000000000", "set": {}})
        for _ in range(0)
    ]
    ids, _ = g.add(ent("a", "rastro.Domain", "a.com"))
    a = ids["a"]
    r = g.post([move((a, i, 0)) for i in range(5000)])
    assert r.status_code == 200, r.text[:300]
    v = g.version_now()
    assert v == 5001
    r = g.post([move((a, i, 0)) for i in range(5001)])
    assert r.status_code == 422, (r.status_code, r.text[:200])
    assert "too_long" in r.text
    assert g.version_now() == v


def test_body_over_5mib_with_content_length_413(g):
    pad = "x" * (6 * MiB)
    body = json.dumps(
        {"base_version": 0, "ops": [add_ents(ent("a", "rastro.Unknown", "v", note=pad))]}
    )
    r = _post_raw(g, body.encode())
    assert r.status_code == 413, (r.status_code, r.text[:200])
    assert "body_too_large" in r.text
    assert g.version_now() == 0


def test_body_over_5mib_chunked_no_content_length_413(g):
    pad = "x" * (6 * MiB)
    body = json.dumps(
        {"base_version": 0, "ops": [add_ents(ent("a", "rastro.Unknown", "v", note=pad))]}
    ).encode()

    def gen():
        for i in range(0, len(body), 64 * 1024):
            yield body[i : i + 64 * 1024]

    r = _post_raw(g, gen())
    assert r.status_code == 413, (r.status_code, r.text[:200])
    assert g.version_now() == 0 and not g.ents()


def test_chunked_endless_stream_is_cut_off(g):
    def gen():
        yield b'{"base_version": 0, "ops": [], "x": "'
        for _ in range(200):
            yield b"a" * (64 * 1024)

    r = _post_raw(g, gen())
    assert r.status_code in (413, 422, 400), r.status_code
    assert g.version_now() == 0


def test_lying_content_length_smaller_than_body(g):
    body = json.dumps(
        {"base_version": 0, "ops": [add_ents(ent("a", "rastro.Unknown", "v"))]}
    ).encode()
    try:
        r = _post_raw(g, body, headers={"Content-Length": str(len(body) - 5)})
    except Exception:
        return
    assert r.status_code < 500
    assert not g.ents()


def test_general_route_limit_is_lower_than_ops_limit_does_not_apply_here(g):
    """El límite de 5 MiB solo es para esta ruta; un cuerpo grande y válido de ~4 MiB pasa."""
    ents = [ent(f"t{i}", "rastro.Unknown", f"v{i}", note="n" * 100_000) for i in range(38)]
    r = g.post([add_ents(*ents)])
    assert r.status_code == 200, (r.status_code, r.text[:200])
    assert len(g.ents()) == 38


def test_more_than_5000_entities_in_one_op(g):
    ents = [ent(f"t{i}", "rastro.Unknown", f"v{i}") for i in range(5001)]
    r = g.post([add_ents(*ents)])
    assert r.status_code in (413, 422), r.status_code
    assert not g.ents()


def test_exactly_5000_entities_in_one_op(g):
    ents = [ent(f"t{i}", "rastro.Unknown", f"v{i}") for i in range(5000)]
    r = g.post([add_ents(*ents)])
    assert r.status_code == 200, r.text[:300]
    assert len(g.ents()) == 5000


def test_move_over_50000_positions_rejected(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "a.com"))
    r = g.post([move(*[(ids["a"], i, 0) for i in range(50_001)])])
    assert r.status_code in (413, 422), r.status_code
    assert g.ents()[ids["a"]]["x"] == 0


# --- valor ---


@pytest.mark.parametrize("value", ["", " ", "\n\t "])
def test_empty_value_rejected(g, value):
    r = g.post([add_ents(ent("a", "rastro.Unknown", value))])
    assert r.status_code == 422 and g.version_now() == 0


def test_value_2048_ok_2049_rejected(g):
    ids, _ = g.add(ent("a", "rastro.Unknown", "a" * 2048))
    assert len(g.ents()[ids["a"]]["value"]) == 2048
    r = g.post([add_ents(ent("b", "rastro.Unknown", "b" * 2049))])
    assert r.status_code == 422 and len(g.ents()) == 1


def test_value_2049_via_update_rejected(g):
    ids, _ = g.add(ent("a", "rastro.Unknown", "a"))
    r = g.post([op("update_entity", {"id": ids["a"], "set": {"value": "z" * 2049}})])
    assert r.status_code == 422 and g.ents()[ids["a"]]["value"] == "a"


def test_value_length_counts_characters_not_bytes(g):
    ids, _ = g.add(ent("a", "rastro.Unknown", "é" * 2048))
    assert len(g.ents()[ids["a"]]["value"]) == 2048


def test_value_2048_emoji_codepoints(g):
    r = g.post([add_ents(ent("a", "rastro.Unknown", "😀" * 2048))])
    assert r.status_code == 200, r.text[:200]


@pytest.mark.parametrize("bad", ["a\u0000b", "\u0000", "x" * 10 + "\u0000"])
def test_nul_in_text_fields_rejected(g, bad):
    for field in ("value", "note"):
        e = ent("a", "rastro.Unknown", "ok")
        e[field] = bad
        r = g.post([add_ents(e)])
        assert r.status_code == 422, (field, r.status_code, r.text[:200])
    assert g.version_now() == 0


def test_nul_in_property_value_and_name_rejected(g):
    for props in ({"k": "a\u0000"}, {"a\u0000b": "v"}):
        r = g.post([add_ents(ent("a", "rastro.Unknown", "ok", properties=props))])
        assert r.status_code == 422, (props, r.status_code)
    assert g.version_now() == 0


WEIRD = [
    "‮evil.com",
    "é" * 50,
    "a​b‌‍﻿",
    "😀👨‍👩‍👧‍👦🏳️‍🌈",
    "مرحبا بالعالم",
    "\U0010ffff",
    "�",
    "<script>alert(1)</script>",
    "'; DROP TABLE entities; --",
    "%s%n${jndi:ldap://x}",
    "a" * 100 + "́" * 1000,
    "\x07\x1b[31m",
]


@pytest.mark.parametrize("value", WEIRD)
def test_weird_unicode_round_trips_exactly(g, value):
    r = g.post([add_ents(ent("a", "rastro.Unknown", value, note=value))])
    assert r.status_code in (200, 422), (r.status_code, r.text[:200])
    no_server_error(r)
    if r.status_code == 200:
        (e,) = g.ents().values()
        assert e["value"] == value.strip() and e["note"] == value
        assert json.dumps(e)  # serializable


def test_lone_surrogate_in_json_is_rejected_not_500(g):
    body = (
        b'{"base_version":0,"ops":[{"op_id":"%s","type":"add_entities","payload":{"entities":[{"tmp_id":"a","type_id":"rastro.Unknown","value":"\\ud800"}]}}]}'
        % uuid7().encode()
    )
    r = _post_raw(g, body)
    no_server_error(r)
    assert r.status_code in (200, 400, 422)


def test_invalid_utf8_body_is_rejected_not_500(g):
    r = _post_raw(g, b'{"base_version":0,"ops":[],"x":"\xff\xfe"}')
    no_server_error(r)
    assert r.status_code in (400, 422)


# --- nota, peso, bookmark, overlays ---


def test_note_100000_ok_100001_rejected(g):
    ids, _ = g.add(ent("a", "rastro.Unknown", "a", note="n" * 100_000))
    assert len(g.ents()[ids["a"]]["note"]) == 100_000
    r = g.post([add_ents(ent("b", "rastro.Unknown", "b", note="n" * 100_001))])
    assert r.status_code == 422  # §3 cita note_too_long; Pydantic puede dar string_too_long
    r = g.post([op("update_entity", {"id": ids["a"], "set": {"note": "n" * 100_001}})])
    assert r.status_code == 422
    assert len(g.ents()[ids["a"]]["note"]) == 100_000


@pytest.mark.parametrize(
    "w", [-1, 101, 1000, 10**30, -(10**30), 1.5, "5", True, [], {}, float("1e308")]
)
def test_weight_out_of_range_or_wrong_type(g, w):
    r = g.post([add_ents(ent("a", "rastro.Unknown", "a", weight=w))])
    assert r.status_code == 422, (w, r.status_code, r.text[:200])
    assert g.version_now() == 0


@pytest.mark.parametrize("w", [0, 1, 99, 100])
def test_weight_boundaries_ok(g, w):
    ids, _ = g.add(ent("a", "rastro.Unknown", "a", weight=w))
    assert g.ents()[ids["a"]]["weight"] == w


@pytest.mark.parametrize("b", ["pink", "RED", "Red", "", " red", 1, True, [], {}, "red\u0000"])
def test_bookmark_invalid(g, b):
    r = g.post([add_ents(ent("a", "rastro.Unknown", "a", bookmark=b))])
    assert r.status_code == 422, (b, r.status_code)


@pytest.mark.parametrize("b", ["red", "orange", "yellow", "green", "blue", "purple", None])
def test_bookmark_valid(g, b):
    ids, _ = g.add(ent("a", "rastro.Unknown", "a", bookmark=b))
    assert g.ents()[ids["a"]]["bookmark"] == b


def _ov(**kw):
    d = {"kind": "text", "position": "n", "value": "x"}
    d.update(kw)
    return d


def _set(g, ids, **kw):
    return g.post([op("update_entity", {"id": ids["a"], "set": kw})])


def test_overlays_up_to_8_ok_9_rejected(g):
    ids, _ = g.add(ent("a", "rastro.Unknown", "a"))
    assert _set(g, ids, overlays=[_ov(value=str(i)) for i in range(8)]).status_code == 200
    assert len(g.ents()[ids["a"]]["overlays"]) == 8
    r = _set(g, ids, overlays=[_ov() for _ in range(9)])
    assert r.status_code == 422 and len(g.ents()[ids["a"]]["overlays"]) == 8


@pytest.mark.parametrize("pos", ["n", "ne", "e", "se", "s", "sw", "w", "nw", "center"])
def test_overlay_all_positions(g, pos):
    ids, _ = g.add(ent("a", "rastro.Unknown", "a"))
    assert _set(g, ids, overlays=[_ov(position=pos)]).status_code == 200


@pytest.mark.parametrize("pos", ["top", "N", "", "centre", 1, None, "n e", "nne", "center\u0000"])
def test_overlay_weird_positions_rejected(g, pos):
    ids, _ = g.add(ent("a", "rastro.Unknown", "a"))
    r = _set(g, ids, overlays=[_ov(position=pos)])
    assert r.status_code == 422, (pos, r.status_code)


@pytest.mark.parametrize("kind", ["video", "Color", "", None, 3])
def test_overlay_bad_kind(g, kind):
    ids, _ = g.add(ent("a", "rastro.Unknown", "a"))
    assert _set(g, ids, overlays=[_ov(kind=kind)]).status_code == 422


def test_overlay_value_200_ok_201_rejected(g):
    ids, _ = g.add(ent("a", "rastro.Unknown", "a"))
    assert _set(g, ids, overlays=[_ov(value="v" * 200)]).status_code == 200
    assert _set(g, ids, overlays=[_ov(value="v" * 201)]).status_code == 422


@pytest.mark.parametrize(
    "url",
    [
        "http://evil.example/x.png",
        "https://evil.example/x.png",
        "//evil.example/x.png",
        "data:image/png;base64,AAAA",
        "javascript:alert(1)",
        "file:///etc/passwd",
        "/api/x",
        "../x.svg",
        "x.png",
    ],
)
def test_overlay_image_never_accepts_urls(g, url):
    ids, _ = g.add(ent("a", "rastro.Unknown", "a"))
    r = _set(g, ids, overlays=[_ov(kind="image", value=url)])
    assert r.status_code == 422, (url, r.status_code, r.text[:200])
    assert g.ents()[ids["a"]]["overlays"] == []


def test_overlay_image_accepts_catalog_icon_and_rejects_unknown(g):
    ids, _ = g.add(ent("a", "rastro.Unknown", "a"))
    icon = next(iter(catalog(g.api).values()))["icon"]
    assert _set(g, ids, overlays=[_ov(kind="image", value=icon)]).status_code == 200
    r = _set(g, ids, overlays=[_ov(kind="image", value="rastro.NoExiste")])
    assert r.status_code == 422 and "unknown_icon" in r.text


@pytest.mark.parametrize(
    "ov", ["texto", 5, [[]], [None], [{}], [{"kind": "text"}], [_ov(extra=1)], {"kind": "text"}]
)
def test_overlay_malformed_shapes(g, ov):
    ids, _ = g.add(ent("a", "rastro.Unknown", "a"))
    r = _set(g, ids, overlays=ov)
    assert r.status_code == 422, (ov, r.status_code)
    no_server_error(r)


def test_overlay_text_with_markup_is_stored_verbatim_not_executed(g):
    ids, _ = g.add(ent("a", "rastro.Unknown", "a"))
    assert _set(g, ids, overlays=[_ov(value="<img src=x onerror=alert(1)>")]).status_code == 200
    assert g.ents()[ids["a"]]["overlays"][0]["value"] == "<img src=x onerror=alert(1)>"


@pytest.mark.parametrize("k", ["pinned"])
def test_pinned_must_be_bool(g, k):
    ids, _ = g.add(ent("a", "rastro.Unknown", "a"))
    for bad in ("yes", 1, "true", [], {}):
        assert _set(g, ids, pinned=bad).status_code == 422, bad
    assert _set(g, ids, pinned=True).status_code == 200


@pytest.mark.parametrize(
    "x", ["abc", None, [], {}, True, 10**400, "NaN", float("1e308") * 10 if False else 1e400]
)
def test_position_garbage(g, x):
    body = '{{"base_version":0,"ops":[{{"op_id":"{}","type":"add_entities","payload":{{"entities":[{{"tmp_id":"a","type_id":"rastro.Unknown","value":"v","x":{}}}]}}}}]}}'.format(
        uuid7(),
        json.dumps(x) if x != 1e400 else "1e400",
    )
    r = _post_raw(g, body.encode())
    no_server_error(r)
    assert r.status_code in (200, 400, 422)
    if r.status_code == 200:
        (e,) = g.ents().values()
        assert isinstance(e["x"], int | float) and e["x"] == e["x"] and abs(e["x"]) != float("inf")


@pytest.mark.parametrize("raw", ["NaN", "Infinity", "-Infinity"])
def test_nan_infinity_literals_in_json(g, raw):
    body = (
        '{{"base_version":0,"ops":[{{"op_id":"{}","type":"move","payload":{{"positions":[{{"id":"{}","x":{},"y":0}}]}}}}]}}'.format(
            uuid7(), "00000000-0000-0000-0000-000000000000", raw
        )
    ).encode()
    r = _post_raw(g, body)
    no_server_error(r)
    assert r.status_code in (400, 422)


def test_position_extreme_floats_roundtrip_or_reject(g):
    r = g.post([add_ents(ent("a", "rastro.Unknown", "a", x=1e300, y=-1e300))])
    assert r.status_code in (200, 422), r.text[:200]
    if r.status_code == 200:
        (e,) = g.ents().values()
        assert e["x"] == 1e300 and e["y"] == -1e300
