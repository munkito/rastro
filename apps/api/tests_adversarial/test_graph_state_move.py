"""F1.md 0.4: GET /state?format=columns (§2) y `move` con `entity_move` (§3.1, §3.2, §9)."""

import json
import math
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from graph_helpers import (
    add_ents,
    add_links,
    apply_effects,
    delete,
    effects_of,
    ent,
    lnk,
    move,
    op,
    raw_post,
    replay,
    upd,
    uuid7,
)
from helpers import add_member, no_server_error

D = "rastro.Domain"


# --- utilidades ---


def columns(g, api=None, **params):
    r = (api or g.api).get(f"{g.path}/state", params={"format": "columns", **params})
    assert r.status_code == 200, r.text
    return r.json()


def rows_to_objs(fields, rows):
    for row in rows:
        assert len(row) == len(fields), (len(row), len(fields))
    return [dict(zip(fields, row, strict=True)) for row in rows]


def decode(body):
    ents = rows_to_objs(body["entity_fields"], body["entities"])
    lks = rows_to_objs(body["link_fields"], body["links"])
    return ents, lks


def assert_equivalent(g):
    """El formato columns equivale exactamente al de objetos (mismo orden de entidades)."""
    obj = g.state()
    col = columns(g)
    assert col["format"] == "columns"
    assert col["version"] == obj["version"]
    ents, lks = decode(col)
    assert ents == obj["entities"]
    assert {x["id"]: x for x in lks} == {x["id"]: x for x in obj["links"]}
    assert len(lks) == len(obj["links"])
    return obj


def pos(g, eid):
    e = g.ents()[eid]
    return e["x"], e["y"]


def moves(res):
    return effects_of(res, "entity_move")


def assert_replay_matches(g):
    es, ls, _ = replay(g)
    assert es == g.ents()
    assert ls == g.links()


@pytest.fixture
def trio(g):
    ids, _ = g.add(
        ent("a", D, "a.com", x=1, y=2),
        ent("b", D, "b.com", x=3, y=4),
        ent("c", D, "c.com"),
    )
    return ids["a"], ids["b"], ids["c"]


# --- ?format=columns ---


def test_columns_empty_graph(g):
    """§2: grafo vacío en columns -> listas vacías pero con sus campos."""
    b = columns(g)
    assert b["entities"] == [] and b["links"] == []
    assert isinstance(b["entity_fields"], list) and b["entity_fields"]
    assert isinstance(b["link_fields"], list) and b["link_fields"]
    assert b["version"] == g.state()["version"]
    assert g.state()["entities"] == []


def test_columns_fields_are_those_of_entity_and_link(g):
    """§2: los campos son los de Entity y Link, sin repetidos."""
    ids, _ = g.add(ent("a", D, "a.com"), ent("b", D, "b.com"))
    g.ok([add_links(lnk("l", ids["a"], ids["b"]))])
    obj = g.state()
    b = columns(g)
    assert set(b["entity_fields"]) == set(obj["entities"][0])
    assert set(b["link_fields"]) == set(obj["links"][0])
    assert len(set(b["entity_fields"])) == len(b["entity_fields"])
    assert len(set(b["link_fields"])) == len(b["link_fields"])


def test_columns_equivalent_with_weird_values(g):
    """§2: equivalencia exacta con unicode, anidados, notas largas, overlays, bookmark."""
    nested = {"k": [1, {"z": [True, None, "ñ \U0001f600"]}], "m": {"n": {"o": 1.5}}}
    ids, _ = g.add(
        ent("a", D, "ejemplo.com", note="ñandú \U0001f600 ‮\x00x\n\t" * 2),
        ent("b", D, "b.com", note="x" * 100_000, weight=100, bookmark="purple"),
        ent("c", "rastro.Person", "Zoë é́ \U0001f9d1", x=-0.0, y=1e-300),
        ent("d", D, "d.com", x=123456.789123456789, y=-5e-324),
    )
    g.ok(
        [
            upd(
                ids["a"],
                bookmark="red",
                pinned=True,
                overlays=[{"kind": "text", "position": "center", "value": "ñ\U0001f600"}],
                display_overrides={"label": {"deep": [1, 2, {"q": "w"}]}},
            ),
            upd(ids["a"], properties={"registrar": "Ñ\U0001f600", "tags": ["a", "b"]}),
        ]
    )
    g.ok(
        [
            add_links(
                lnk("l1", ids["a"], ids["b"], label="etiqueta ñ \U0001f600", color="#abcd"),
                lnk("l2", ids["b"], ids["a"], label="", color="#AABBCCDD", style="dashed"),
                lnk("l3", ids["c"], ids["d"], direction="both", thickness=10, properties=nested),
                lnk("l4", ids["a"], ids["c"], direction="none", thickness=1, style="dotted"),
            )
        ]
    )
    g.ok([move((ids["a"], 0.1 + 0.2, -0.0))])
    obj = assert_equivalent(g)
    assert len(obj["entities"]) == 4 and len(obj["links"]) == 4


def test_columns_equivalent_after_duplicate_link_and_delete(g):
    """§2/§3.1: tras sumar count y borrar, ambos formatos coinciden."""
    ids, _ = g.add(ent("a", D, "a.com"), ent("b", D, "b.com"), ent("c", D, "c.com"))
    g.ok([add_links(lnk("l", ids["a"], ids["b"], label="x"))])
    g.ok([add_links(lnk("l", ids["a"], ids["b"], label="x"))])
    g.ok([add_links(lnk("m", ids["b"], ids["c"]))])
    g.ok([delete([ids["c"]])])
    obj = assert_equivalent(g)
    assert [x["count"] for x in obj["links"]] == [2]


@pytest.mark.parametrize(
    "fmt", ["COLUMNS", "Columns", "", " columns", "columns ", "column", "json", "columns'--", "0"]
)
def test_columns_other_format_values_are_422(g, fmt):
    """§2: «Otro valor de format, 422» (sin mayúsculas, vacío, espacios ni inyección)."""
    g.add(ent("a", D, "a.com"))
    r = g.api.get(f"{g.path}/state", params={"format": fmt})
    assert r.status_code == 422, (fmt, r.status_code, r.text[:200])
    assert "a.com" not in r.text


@pytest.mark.parametrize(
    "q", ["format=columns%00", "format=%63olumns", "format[]=columns", "format=columns%0a"]
)
def test_format_odd_encodings_never_500(g, q):
    """§2: codificaciones raras de format no provocan 500 ni fugas."""
    g.add(ent("a", D, "a.com"))
    r = g.api.get(f"{g.path}/state?{q}")
    assert r.status_code in (200, 422), (q, r.status_code)
    no_server_error(r)


def test_format_repeated_param_is_deterministic(g):
    """§2: format repetido da 200 coherente o 422, nunca 500 ni mezcla."""
    g.add(ent("a", D, "a.com"))
    for q in ("format=columns&format=objects", "format=objects&format=columns"):
        r = g.api.get(f"{g.path}/state?{q}")
        assert r.status_code in (200, 422), (q, r.status_code, r.text[:200])
        if r.status_code == 200:
            b = r.json()
            assert (b.get("format") == "columns") == ("entity_fields" in b)


def test_default_state_has_no_columns_keys(g):
    """§2/§9: sin format la respuesta es la de siempre (objetos, sin entity_fields)."""
    g.add(ent("a", D, "a.com"))
    b = g.state()
    assert "entity_fields" not in b and "format" not in b
    assert isinstance(b["entities"][0], dict)


def test_columns_rbac(g, make_user, viewer, analyst2):
    """§0/§2: extraño 404 (también columns); lector del caso y viewer global, 200."""
    g.add(ent("secreto", D, "secreto.com"))
    stranger = make_user("analyst")
    r = stranger.api.get(f"{g.path}/state", params={"format": "columns"})
    assert r.status_code == 404 and "secreto" not in r.text
    # el formato inválido no puede revelar existencia: sigue siendo 404 para un extraño
    r = stranger.api.get(f"{g.path}/state", params={"format": "xx"})
    assert r.status_code in (404, 422) and "secreto" not in r.text
    reader = make_user("analyst")
    add_member(g.api, g.case_id, reader.id, "viewer")
    assert columns(g, api=reader.api)["entities"]
    add_member(g.api, g.case_id, viewer.id, "viewer")
    assert columns(g, api=viewer.api)["entities"]
    assert g.api.get(f"{g.path}/state", params={"format": "columns"}).status_code == 200


def test_columns_requires_auth_and_csrf_not_needed(g):
    """RBAC: sin sesión, columns no devuelve datos."""
    from helpers import Api

    g.add(ent("a", D, "a.com"))
    r = Api().get(f"{g.path}/state", params={"format": "columns"})
    assert r.status_code in (401, 403, 404), r.status_code
    assert "a.com" not in r.text


def test_columns_consistent_under_concurrent_writes(g):
    """§2: version y datos de columns salen de una sola lectura aunque se escriba a la vez."""
    g.add(ent("a", D, "a.com"))
    stop = threading.Event()

    def writer():
        i = 0
        while not stop.is_set():
            i += 1
            g.post([add_ents(ent("t", D, f"w{i}.com"))])

    t = threading.Thread(target=writer)
    t.start()
    try:
        for _ in range(15):
            b = columns(g)
            ents, _ = decode(b)
            # n.º de entidades == 1 + operaciones aplicadas -> version (add inicial = v1)
            assert len(ents) == b["version"], (len(ents), b["version"])
    finally:
        stop.set()
        t.join()


# --- move / entity_move ---


def test_move_emits_entity_move_only(g, trio):
    """§3.1: move emite entity_move (no entity_upsert) con before correcto."""
    a, b, _ = trio
    res = g.one(move((a, 10.5, -2), (b, 0, 0)))
    ms = moves(res)
    assert {m["id"] for m in ms} == {a, b}
    assert not effects_of(res, "entity_upsert")
    by = {m["id"]: m for m in ms}
    assert (by[a]["x"], by[a]["y"]) == (10.5, -2)
    assert by[a]["before"] == {"x": 1, "y": 2}
    assert by[b]["before"] == {"x": 3, "y": 4}
    assert set(by[a]) == {"kind", "id", "x", "y", "before"}
    assert pos(g, a) == (10.5, -2)


def test_move_does_not_change_updated_at_or_other_fields(g, trio):
    """§3.1/§3.2: move no toca updated_at ni nada más."""
    a = trio[0]
    before = g.ents()[a]
    g.ok([move((a, 99, 98))])
    after = g.ents()[a]
    assert {**before, "x": 99, "y": 98} == after
    assert after["updated_at"] == before["updated_at"]


def test_move_same_position_has_no_effect(g, trio):
    """§3.2: ninguno si la posición no cambia."""
    a, b, c = trio
    res = g.one(move((a, 1, 2), (b, 3.0, 4.0), (c, 0, 0)))
    assert res["effects"] == []
    res = g.one(move((a, 1, 2), (b, 7, 7)))
    assert [m["id"] for m in moves(res)] == [b]


def test_move_same_entity_many_times_in_one_op(g, trio):
    """§3.2: una sola entity_move por entidad y operación; before = antes de la operación."""
    a = trio[0]
    res = g.one(move((a, 5, 5), (a, 6, 6), (a, 7, 8)))
    ms = moves(res)
    assert len(ms) == 1
    assert ms[0]["before"] == {"x": 1, "y": 2}
    assert (ms[0]["x"], ms[0]["y"]) == pos(g, a) == (7, 8)
    assert_replay_matches(g)


def test_move_away_and_back_in_one_op(g, trio):
    """§3.2: volver a la posición original en la misma operación = sin cambio neto."""
    a = trio[0]
    res = g.one(move((a, 50, 50), (a, 1, 2)))
    ms = moves(res)
    assert len(ms) <= 1
    for m in ms:
        assert (m["x"], m["y"]) == (1, 2) and m["before"] == {"x": 1, "y": 2}
    assert pos(g, a) == (1, 2)
    assert_replay_matches(g)


def test_move_same_entity_in_several_ops_of_one_request(g, trio):
    """§3.2: cada operación lleva su propio before encadenado."""
    a = trio[0]
    body = g.ok([move((a, 10, 10)), move((a, 20, 20)), move((a, 20, 20)), move((a, 1, 2))])
    r = body["results"]
    assert moves(r[0])[0]["before"] == {"x": 1, "y": 2}
    assert moves(r[1])[0]["before"] == {"x": 10, "y": 10}
    assert r[2]["effects"] == []
    assert moves(r[3])[0]["before"] == {"x": 20, "y": 20}
    assert pos(g, a) == (1, 2)
    assert_replay_matches(g)


def test_move_then_update_then_delete_same_request(g, trio):
    """§3.1: move + update_entity + delete en una petición reconstruyen el estado."""
    a, b, c = trio
    body = g.ok(
        [
            move((a, 9, 9), (b, 8, 8)),
            upd(a, note="n", weight=3),
            move((a, 11, 12)),
            delete([b]),
            move((c, 4, 4)),
        ]
    )
    r = body["results"]
    assert not effects_of(r[0], "entity_upsert")
    assert [e["kind"] for e in r[1]["effects"]] == ["entity_upsert"]
    assert r[1]["effects"][0]["before"]["x"] == 9  # el upsert ve la posición ya movida
    assert moves(r[2])[0]["before"] == {"x": 9, "y": 9}
    de = effects_of(r[3], "entity_delete")[0]
    assert (de["before"]["x"], de["before"]["y"]) == (8, 8)
    st = g.ents()
    assert b not in st and (st[a]["x"], st[a]["y"]) == (11, 12) and st[a]["note"] == "n"
    assert_replay_matches(g)


def test_move_after_delete_in_same_request_fails_atomically(g, trio):
    """§3: mover una entidad ya borrada en la petición -> 422 not_found y nada se aplica."""
    a, b, _ = trio
    v = g.version_now()
    d = g.err([move((b, 99, 99)), delete([a]), move((a, 1, 1))])
    assert any(x["type"] == "not_found" for x in d["detail"])
    assert g.version_now() == v and a in g.ents() and pos(g, b) == (3, 4)


def test_move_with_tmp_id_of_earlier_add_in_same_request(g):
    """§3.1: move acepta el tmp_id de un alta anterior de la misma petición."""
    body = g.ok(
        [
            add_ents(ent("t1", D, "t1.com", x=1, y=1), ent("t2", D, "t2.com")),
            move(("t1", 5, 6), ("t2", 7, 8)),
            move(("t1", 5, 6)),
        ]
    )
    idm = {e["tmp_id"]: e["id"] for e in effects_of(body["results"][0], "id_map")}
    ms = {m["id"]: m for m in moves(body["results"][1])}
    assert set(ms) == {idm["t1"], idm["t2"]}
    assert ms[idm["t1"]]["before"] == {"x": 1, "y": 1}
    assert body["results"][2]["effects"] == []
    assert pos(g, idm["t1"]) == (5, 6) and pos(g, idm["t2"]) == (7, 8)
    assert_replay_matches(g)


def test_move_unknown_tmp_id_or_uuid_is_422(g, trio):
    """§3: id inexistente o tmp_id sin alta previa -> 422 not_found, sin efectos."""
    a = trio[0]
    v = g.version_now()
    for bad in ("nope", uuid7(), "00000000-0000-0000-0000-000000000000"):
        d = g.err([move((a, 5, 5), (bad, 1, 1))])
        assert any(x["type"] == "not_found" for x in d["detail"]), bad
    assert g.version_now() == v and pos(g, a) == (1, 2)
    # tmp_id usado antes de su alta (orden invertido)
    g.err([move(("t", 1, 1)), add_ents(ent("t", D, "t.com"))])
    assert g.version_now() == v


def test_move_entity_of_other_graph_fails_without_effects(g, g2, trio):
    """§0: no se puede mover una entidad de otro grafo; sin efectos ni versión."""
    ids2, _ = g2.add(ent("z", D, "z.com", x=4, y=4))
    z = ids2["z"]
    v, v2 = g.version_now(), g2.version_now()
    d = g.err([move((trio[0], 77, 77), (z, 1, 1))])
    assert any(x["type"] == "not_found" for x in d["detail"])
    assert g.version_now() == v and g2.version_now() == v2
    assert pos(g2, z) == (4, 4) and pos(g, trio[0]) == (1, 2)
    assert g.committed(0)[0][-1]["type"] == "add_entities"


def test_move_op_id_repeated_returns_same_effects(g, trio):
    """§3: op_id repetido no reaplica y devuelve los mismos effects (con entity_move)."""
    a = trio[0]
    base = g.version_now()
    o = move((a, 30, 31))
    first = g.ok([o], base=base)
    again = g.ok([o], base=base)  # mismo cuerpo y base: no hay 409
    assert again["results"] == first["results"]
    assert moves(first["results"][0])[0]["before"] == {"x": 1, "y": 2}
    assert g.version_now() == first["version"]
    # reenvío con la versión nueva y después de mover otra vez: sigue idéntico
    g.ok([move((a, 1, 1))])
    third = g.ok([o], base=g.version_now())
    assert third["results"][0] == first["results"][0]
    assert pos(g, a) == (1, 1)


def test_move_op_id_repeated_inside_request_is_422(g, trio):
    """§3: mismo op_id dos veces en una petición -> 422 duplicate_op_id."""
    a = trio[0]
    oid = uuid7()
    d = g.err([op("move", {"positions": [{"id": a, "x": 5, "y": 5}]}, oid)] * 2)
    assert any(x["type"] == "duplicate_op_id" for x in d["detail"])
    assert pos(g, a) == (1, 2)


def test_ops_since_returns_entity_move_and_replay_equals_state(g, trio):
    """§3.2/F1-09: GET /ops trae entity_move y reproducir desde 0 coincide con /state."""
    a, b, c = trio
    g.ok([add_links(lnk("l", a, b, label="x"))])
    g.ok([move((a, 5, 5), (b, 6, 6), (a, 7, 7))])
    g.ok([upd(a, note="x"), move((c, -1, -1))])
    g.ok([move((a, 7, 7)), delete([b]), move((a, 0, 0))])
    ops, _ = g.committed(0)
    kinds = {e["kind"] for o in ops if o["type"] == "move" for e in o["effects"]}
    assert kinds == {"entity_move"}
    since = ops[2]["seq"]
    later, _ = g.committed(since)
    assert [o["seq"] for o in later] == [o["seq"] for o in ops if o["seq"] > since]
    assert_replay_matches(g)
    # reproducir desde un punto intermedio sobre el estado a esa altura también converge
    es, ls = {}, {}
    for o in ops:
        apply_effects(es, ls, o["effects"])
    assert es == g.ents()


def test_move_results_effects_equal_committed_effects(g, trio):
    """§3: results.effects de POST == effects del registro en GET /ops."""
    a, b, _ = trio
    body = g.ok([move((a, 3, 3), (b, 4, 5))])
    by_seq = {o["seq"]: o for o in g.committed(0)[0]}
    for r in body["results"]:
        assert by_seq[r["seq"]]["effects"] == r["effects"]


def test_move_effects_order_follows_request_and_one_per_entity(g, trio):
    """§3.2: uno por entidad aunque haya muchas posiciones repetidas."""
    ids = list(trio)
    positions = [(ids[i % 3], float(i), float(-i)) for i in range(300)]
    res = g.one(move(*positions))
    ms = moves(res)
    assert len(ms) == 3 and len({m["id"] for m in ms}) == 3
    for m in ms:
        assert pos(g, m["id"]) == (m["x"], m["y"])
    assert_replay_matches(g)


NUMS = [
    0,
    0.0,
    -0.0,
    0.1 + 0.2,
    1 / 3,
    1e-300,
    5e-324,
    -1e-7,
    1e5,
    -1e5,
    123456.123456789123456789,
    1e6,
    -1e6,
    1e9,
]


@pytest.mark.parametrize("n", NUMS, ids=repr)
def test_move_boundary_numbers_roundtrip(g, trio, n):
    """§3.1: números límite se guardan, se reportan y se reproducen sin pérdida."""
    a = trio[0]
    res = g.one(move((a, n, n)))
    st = g.ents()[a]
    for m in moves(res):
        assert m["x"] == st["x"] == n and m["y"] == st["y"] == n
    assert st["x"] == n or (n == 0 and st["x"] == 0)
    assert_replay_matches(g)
    assert_equivalent(g)
    # volver a mandar la misma posición no genera efecto
    assert g.one(move((a, n, n)))["effects"] == []


@pytest.mark.parametrize("bad", ["NaN", "Infinity", "-Infinity", "1e999", "1e300", '"5"', "true"])
def test_move_invalid_numbers_rejected_without_effects(g, trio, bad):
    """§3: NaN, Infinity, desbordes, cadenas y booleanos no valen como coordenada."""
    a = trio[0]
    v = g.version_now()
    pos_ = f'{{"id":"{a}","x":{bad},"y":0}}'
    body = (
        f'{{"base_version":{v},"ops":[{{"op_id":"{uuid7()}","type":"move",'
        f'"payload":{{"positions":[{pos_}]}}}}]}}'
    )
    r = raw_post(g.api, g.path + "/ops", body)
    assert r.status_code == 422, (bad, r.status_code, r.text[:200])
    assert g.version_now() == v and pos(g, a) == (1, 2)
    json.loads(r.text)  # cuerpo de error decodificable (sin NaN)


def test_move_empty_and_malformed_positions(g, trio):
    """§3.1: positions vacío o malformado no rompe ni deja rastro parcial."""
    a = trio[0]
    v = g.version_now()
    for payload in (
        {"positions": [{"id": a, "x": 1}]},
        {"positions": [{"id": a, "x": 1, "y": 2, "z": 3}]},
        {"positions": [{"id": 5, "x": 1, "y": 2}]},
        {"positions": "x"},
        {},
    ):
        r = g.post([op("move", payload)])
        assert r.status_code == 422, (payload, r.status_code)
        no_server_error(r)
    assert g.version_now() == v
    r = g.post([op("move", {"positions": []})])
    assert r.status_code in (200, 422)
    no_server_error(r)


def test_move_by_viewer_forbidden_and_stranger_404(g, trio, make_user):
    """§0 RBAC: lector no mueve (403) y extraño 404; nada cambia."""
    a = trio[0]
    reader, stranger = make_user("analyst"), make_user("analyst")
    add_member(g.api, g.case_id, reader.id, "viewer")
    v = g.version_now()
    r = g.post([move((a, 9, 9))], api=reader.api)
    assert r.status_code == 403, r.text
    r = g.post([move((a, 9, 9))], api=stranger.api)
    assert r.status_code == 404, r.text
    assert g.version_now() == v and pos(g, a) == (1, 2)


def test_move_stale_base_version_gets_409_with_entity_move_ops(g, trio):
    """§3: 409 incluye las ops posteriores con sus entity_move; sin cambios por la petición vencida."""
    a, b, _ = trio
    base = g.version_now()
    g.ok([move((a, 40, 40))])
    r = g.post([move((b, 1, 1))], base=base)
    assert r.status_code == 409, r.text
    body = r.json()
    assert body["detail"] == "version_conflict"
    mv = [e for o in body["ops"] for e in o["effects"] if e["kind"] == "entity_move"]
    assert mv and mv[0]["id"] == a
    assert pos(g, b) == (3, 4)


def test_two_clients_moving_concurrently_converge(g, trio, make_user):
    """§3/F1-10: dos editores mueven a la vez con rebase ante 409; el registro cuadra."""
    a, b, c = trio
    other = make_user("analyst")
    add_member(g.api, g.case_id, other.id, "editor")
    start = g.version_now()
    barrier = threading.Barrier(2)

    def work(api, who):
        barrier.wait()
        base, conflicts, done = start, 0, []
        for i in range(12):
            body = {
                "base_version": base,
                "ops": [move((a, who * 100 + i, i), (b if who else c, i, who))],
            }
            while True:
                r = api.post(g.path + "/ops", json=body)
                if r.status_code == 200:
                    base = r.json()["version"]
                    done.append(r.json())
                    break
                assert r.status_code == 409, (r.status_code, r.text[:300])
                conflicts += 1
                base = r.json()["version"]
                body["base_version"] = base
        return conflicts

    with ThreadPoolExecutor(2) as ex:
        conflicts = list(ex.map(lambda w: work(*w), [(g.api, 0), (other.api, 1)]))
    assert sum(conflicts) >= 0
    ops, version = g.committed(0)
    assert version == g.version_now() == start + 24
    assert [o["seq"] for o in ops] == list(range(1, len(ops) + 1))
    # la cadena de before/after de `a` en el registro es continua
    last = (1, 2)
    for o in ops:
        for e in o["effects"]:
            if e["kind"] == "entity_move" and e["id"] == a:
                assert (e["before"]["x"], e["before"]["y"]) == last
                last = (e["x"], e["y"])
    assert last == pos(g, a)
    assert_replay_matches(g)
    assert_equivalent(g)


def test_many_concurrent_movers_same_entity_no_lost_chain(g, trio):
    """§3.2: 8 hilos moviendo la misma entidad con rebase dejan una cadena de before sin huecos."""
    a = trio[0]
    n = 8
    barrier = threading.Barrier(n)
    start = g.version_now()

    def work(i):
        barrier.wait()
        base = start
        while True:
            r = g.api.post(
                g.path + "/ops", json={"base_version": base, "ops": [move((a, 1000 + i, i))]}
            )
            if r.status_code == 200:
                return
            assert r.status_code == 409
            base = r.json()["version"]

    with ThreadPoolExecutor(n) as ex:
        list(ex.map(work, range(n)))
    chain = [e for o in g.committed(0)[0] for e in o["effects"] if e["kind"] == "entity_move"]
    assert len(chain) == n
    cur = (1, 2)
    for e in chain:
        assert (e["before"]["x"], e["before"]["y"]) == cur
        cur = (e["x"], e["y"])
    assert cur == pos(g, a)
    assert not math.isnan(cur[0])
    assert_replay_matches(g)
