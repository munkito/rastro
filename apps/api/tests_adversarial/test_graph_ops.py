"""Operaciones: todo o nada, idempotencia, 409, effects coherentes y reproducibles (F1-09, F1-10)."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from graph_helpers import (
    NIL,
    add_ents,
    add_links,
    delete,
    ent,
    lnk,
    move,
    op,
    upd,
    uuid7,
)

INVALID_SECOND_OPS = {
    "tipo inexistente": lambda ids: add_ents(ent("z", "rastro.NoExiste", "x")),
    "valor invalido": lambda ids: add_ents(ent("z", "rastro.IPv4Address", "nope")),
    "update inexistente": lambda ids: upd(NIL, weight=1),
    "delete inexistente": lambda ids: delete([NIL]),
    "autoenlace": lambda ids: add_links(lnk("z", ids["a"], ids["a"])),
    "enlace a inexistente": lambda ids: add_links(lnk("z", ids["a"], NIL)),
    "propiedad mal tipada": lambda ids: add_ents(
        ent("z", "rastro.MXRecord", "m.x.com", properties={"priority": "alta"})
    ),
    "restore de existente": lambda ids: op(
        "restore", {"entities": [{"id": ids["a"]}], "links": []}
    ),
    "move inexistente": lambda ids: move((NIL, 1, 1)),
    "weight fuera de rango": lambda ids: upd(ids["a"], weight=101),
}


def _snap(g):
    st = g.state()
    return st["version"], st["entities"], st["links"], len(g.committed(0)[0])


@pytest.mark.parametrize("name", list(INVALID_SECOND_OPS))
def test_all_or_nothing(g, name):
    ids, _ = g.add(ent("a", "rastro.Domain", "base.com"))
    before = _snap(g)
    batch = [
        add_ents(ent("n", "rastro.Domain", "nuevo.com")),
        upd(ids["a"], weight=50),
        INVALID_SECOND_OPS[name](ids),
    ]
    r = g.post(batch)
    assert r.status_code == 422, r.text
    loc = r.json()["detail"][0]["loc"]
    assert loc[0] == "ops" and loc[1] == 2, loc
    assert _snap(g) == before


def test_invalid_first_op_and_valid_rest_none_applied(g):
    before = _snap(g)
    r = g.post([upd(NIL, weight=1), add_ents(ent("n", "rastro.Domain", "x.com"))])
    assert r.status_code == 422 and r.json()["detail"][0]["loc"][1] == 0
    assert _snap(g) == before


def test_errors_do_not_echo_submitted_value(g):
    secret = "SECRETO-12345-XYZ"
    r = g.post([add_ents(ent("a", "rastro.IPv4Address", secret))])
    assert r.status_code == 422 and secret not in r.text
    r = g.post([add_ents(ent("a", "rastro.Domain", "x.com", weight=secret))])
    assert r.status_code == 422 and secret not in r.text


def test_failed_batch_does_not_burn_seq_or_op_ids(g):
    o = add_ents(ent("a", "rastro.Domain", "ok.com"))
    assert g.post([o, upd(NIL, weight=1)]).status_code == 422
    body = g.ok([o])
    assert body["results"][0]["seq"] == 1 and body["version"] == 1


def test_failed_batch_is_not_audited(g, admin):
    def n():
        r = admin.get("/api/audit", params={"action": "graph.ops", "limit": 500})
        return len([e for e in r.json() if (e.get("details") or {}).get("graph_id") == g.gid])

    g.add(ent("a", "rastro.Domain", "ok.com"))
    b = n()
    assert g.post([upd(NIL, weight=1)]).status_code == 422
    assert n() == b
    g.add(ent("b", "rastro.Domain", "ok2.com"))
    assert n() == b + 1


def test_audit_entry_counts_applied_vs_total(g, admin):
    o1 = add_ents(ent("a", "rastro.Domain", "ok.com"))
    g.ok([o1])
    g.ok([o1, add_ents(ent("b", "rastro.Domain", "ok2.com"))])
    r = admin.get("/api/audit", params={"action": "graph.ops", "limit": 500}).json()
    mine = [e for e in r if (e.get("details") or {}).get("graph_id") == g.gid]
    assert len(mine) == 2
    last = mine[0]["details"]
    assert last["count"] == 2 and last["applied"] == 1


# --- idempotencia ---


def test_same_op_id_not_applied_twice_returns_original(g):
    o = add_ents(ent("a", "rastro.Domain", "x.com"))
    r1 = g.ok([o])
    r2 = g.ok([o])
    assert r1["results"] == r2["results"]
    assert r2["version"] == r1["version"] == 1
    assert len(g.ents()) == 1 and len(g.committed(0)[0]) == 1


def test_resend_with_original_stale_base_after_own_apply_is_not_a_conflict(g):
    g.add(ent("a", "rastro.Domain", "pre.com"))
    base = g.version
    o = add_ents(ent("b", "rastro.Domain", "x.com"))
    r1 = g.ok([o], base=base)
    r2 = g.post([o], base=base)
    assert r2.status_code == 200, r2.text
    assert r2.json()["results"] == r1["results"]


def test_resend_same_op_id_with_different_payload_returns_original_not_new(g):
    oid = uuid7()
    g.ok([op("add_entities", {"entities": [ent("a", "rastro.Domain", "uno.com")]}, oid)])
    r = g.post([op("add_entities", {"entities": [ent("b", "rastro.Domain", "dos.com")]}, oid)])
    assert r.status_code == 200, r.text
    assert len(g.ents()) == 1 and next(iter(g.ents().values()))["value"] == "uno.com"


def test_mixed_batch_known_and_new_op_ids(g):
    o1 = add_ents(ent("a", "rastro.Domain", "a.com"))
    r1 = g.ok([o1])
    o2 = add_ents(ent("b", "rastro.Domain", "b.com"))
    body = g.ok([o1, o2])
    assert body["results"][0] == r1["results"][0]
    assert body["results"][1]["seq"] == 2 and len(g.ents()) == 2


def test_resend_after_foreign_op_conflicts(g):
    o = add_ents(ent("a", "rastro.Domain", "x.com"))
    g.ok([o], base=0)
    g.add(ent("b", "rastro.Domain", "y.com"))
    r = g.post([o], base=0)
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == "version_conflict"
    assert len(g.ents()) == 2


def test_duplicate_op_id_in_one_request_422(g):
    oid = uuid7()
    a = op("add_entities", {"entities": [ent("a", "rastro.Domain", "a.com")]}, oid)
    b = op("add_entities", {"entities": [ent("b", "rastro.Domain", "b.com")]}, oid)
    r = g.post([a, b])
    assert r.status_code == 422 and "duplicate_op_id" in r.text
    assert g.version_now() == 0 and not g.ents()


def test_same_op_id_in_two_graphs_independent(g, g2):
    oid = uuid7()
    pl = {"entities": [ent("a", "rastro.Domain", "x.com")]}
    g.ok([op("add_entities", pl, oid)])
    g2.ok([op("add_entities", pl, oid)])
    assert len(g.ents()) == 1 and len(g2.ents()) == 1
    assert next(iter(g.ents())) != next(iter(g2.ents()))


def test_concurrent_same_batch_ten_times_applies_once(g):
    batch = [
        add_ents(ent("a", "rastro.Domain", "par.com"), ent("b", "rastro.Domain", "par2.com")),
        add_links(lnk("l", "a", "b")),
    ]
    body = {"base_version": 0, "ops": batch}
    with ThreadPoolExecutor(10) as ex:
        rs = list(ex.map(lambda _: g.api.post(g.path + "/ops", json=body), range(10)))
    codes = sorted(r.status_code for r in rs)
    assert all(c in (200, 409) for c in codes), codes
    oks = [r.json() for r in rs if r.status_code == 200]
    assert oks, codes
    assert all(o["results"] == oks[0]["results"] for o in oks)
    assert len(g.ents()) == 2 and len(g.links()) == 1
    assert next(iter(g.links().values()))["count"] == 1
    assert g.version_now() == 2 and len(g.committed(0)[0]) == 2
    assert 409 not in codes, "las repeticiones de la misma petición no son conflicto (§3)"


def test_concurrent_same_op_id_different_graphs_requests_ok(g):
    o = add_ents(ent("a", "rastro.Domain", "x.com"))
    g.ok([o])
    with ThreadPoolExecutor(10) as ex:
        rs = list(
            ex.map(
                lambda _: g.api.post(g.path + "/ops", json={"base_version": 1, "ops": [o]}),
                range(10),
            )
        )
    assert [r.status_code for r in rs] == [200] * 10
    assert len(g.ents()) == 1 and g.version_now() == 1


# --- base_version y 409 ---


def test_stale_base_409_with_pending_ops(g):
    g.add(ent("a", "rastro.Domain", "a.com"))
    g.add(ent("b", "rastro.Domain", "b.com"))
    g.add(ent("c", "rastro.Domain", "c.com"))
    r = g.post([add_ents(ent("n", "rastro.Domain", "n.com"))], base=1)
    assert r.status_code == 409
    b = r.json()
    assert b["detail"] == "version_conflict" and b["more"] is False and b["version"] == 3
    assert [o["seq"] for o in b["ops"]] == [2, 3]
    assert g.version_now() == 3 and len(g.ents()) == 3


def test_409_ops_equal_committed_ops(g):
    g.add(ent("a", "rastro.Domain", "a.com"))
    g.add(ent("b", "rastro.Domain", "b.com"))
    r = g.post([add_ents(ent("n", "rastro.Domain", "n.com"))], base=0)
    assert r.json()["ops"] == g.committed(0)[0]


def test_409_then_rebase_converges(g):
    g.add(ent("a", "rastro.Domain", "a.com"))
    r = g.post([add_ents(ent("n", "rastro.Domain", "n.com"))], base=0)
    assert r.status_code == 409
    body = g.ok([add_ents(ent("n", "rastro.Domain", "n.com"))], base=r.json()["version"])
    assert body["version"] == 2


@pytest.mark.parametrize("delta", [1, 5, 10**6, 2**31, 2**62])
def test_future_base_version_409_with_no_ops(g, delta):
    g.add(ent("a", "rastro.Domain", "a.com"))
    r = g.post([add_ents(ent("n", "rastro.Domain", "n.com"))], base=1 + delta)
    assert r.status_code == 409, r.text
    assert r.json()["ops"] == []
    assert g.version_now() == 1


@pytest.mark.parametrize("bad", [-1, -(2**40), 1.5, "1", None, True, [], {}, 2**70, 1e999])
def test_invalid_base_version_never_applies_or_500s(g, bad):
    body = {"base_version": bad, "ops": [add_ents(ent("n", "rastro.Domain", "n.com"))]}
    r = (
        g.api.post(g.path + "/ops", json=body)
        if bad != 1e999
        else g.api.post(
            g.path + "/ops",
            content=b'{"base_version": 1e999, "ops": []}',
            headers={"Content-Type": "application/json"},
        )
    )
    assert r.status_code in (409, 422), (bad, r.status_code, r.text[:200])
    assert not g.ents()


def test_missing_base_version_422(g):
    r = g.api.post(g.path + "/ops", json={"ops": [add_ents(ent("n", "rastro.Domain", "n.com"))]})
    assert r.status_code == 422 and not g.ents()


def test_conflict_more_flag_with_many_pending_ops(g):
    g.add(ent("a", "rastro.Domain", "a.com"))
    ids = next(iter(g.ents()))
    for start in range(0, 5001, 5000):
        n = 5000 if start == 0 else 1
        g.ok([move((ids, i, i)) for i in range(n)])
    assert g.version_now() == 5002
    r = g.post([add_ents(ent("n", "rastro.Domain", "n.com"))], base=0)
    assert r.status_code == 409
    b = r.json()
    assert b["more"] is True and len(b["ops"]) == 5000
    assert b["version"] == b["ops"][-1]["seq"] == 5000
    r2 = g.post([add_ents(ent("n", "rastro.Domain", "n.com"))], base=b["version"])
    assert r2.status_code == 409 and r2.json()["more"] is False and len(r2.json()["ops"]) == 2
    assert r2.json()["version"] == 5002


# --- /ops ---


def test_ops_pagination_and_version_semantics(g):
    for i in range(7):
        g.add(ent("a", "rastro.Domain", f"d{i}.com"))
    seen, since = [], 0
    for _ in range(10):
        r = g.api.get(g.path + "/ops", params={"since": since, "limit": 3}).json()
        seen += [o["seq"] for o in r["ops"]]
        if len(r["ops"]) < 3:
            assert r["version"] == 7
            break
        assert r["version"] == r["ops"][-1]["seq"]
        since = r["version"]
    assert seen == list(range(1, 8))


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"limit": 5001},
        {"limit": -1},
        {"since": -1},
        {"since": "x"},
        {"limit": "x"},
        {"since": 2**70},
    ],
)
def test_ops_bad_params_no_500(g, params):
    g.add(ent("a", "rastro.Domain", "a.com"))
    r = g.api.get(g.path + "/ops", params=params)
    assert r.status_code in (200, 422), (params, r.status_code, r.text[:200])
    if r.status_code == 200:
        assert r.json()["ops"] == [] or params.get("since", 0) == 0


def test_ops_since_future_is_empty(g):
    g.add(ent("a", "rastro.Domain", "a.com"))
    r = g.api.get(g.path + "/ops", params={"since": 99})
    assert r.status_code in (200, 422)
    if r.status_code == 200:
        assert r.json()["ops"] == []


def test_ops_limit_5000_accepted(g):
    g.add(ent("a", "rastro.Domain", "a.com"))
    assert g.api.get(g.path + "/ops", params={"since": 0, "limit": 5000}).status_code == 200


def test_committed_op_shape_and_author(g, analyst):
    g.add(ent("a", "rastro.Domain", "a.com"))
    (o,) = g.committed(0)[0]
    assert set(o) >= {
        "seq",
        "op_id",
        "type",
        "payload",
        "effects",
        "author",
        "author_kind",
        "created_at",
    }
    assert o["author"] == analyst.username and o["author_kind"] == "user" and o["seq"] == 1
    assert o["type"] == "add_entities" and o["created_at"].endswith("+00:00")


def test_seq_consecutive_across_mixed_ops(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "a.com"), ent("b", "rastro.Domain", "b.com"))
    g.ok(
        [
            upd(ids["a"], weight=3),
            upd(ids["a"], weight=3),
            move((ids["b"], 1, 2)),
            delete([ids["b"]]),
        ]
    )
    seqs = [o["seq"] for o in g.committed(0)[0]]
    assert seqs == list(range(1, 6)) and g.version_now() == 5
