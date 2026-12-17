"""Concurrencia sobre el registro de operaciones (F1-10, F1-09, §3 «versión antigua»)."""

import threading
from concurrent.futures import ThreadPoolExecutor

from graph_helpers import add_ents, add_links, delete, ent, id_map, lnk, replay, upd, uuid7

N = 10


def _write_with_rebase(g, make_ops, base, max_tries=60):
    """Cliente correcto: ante 409 hace rebase con la versión que devuelve y reenvía las mismas ops."""
    ops = make_ops()
    conflicts = 0
    for _ in range(max_tries):
        r = g.api.post(g.path + "/ops", json={"base_version": base, "ops": ops})
        if r.status_code == 200:
            return r.json(), conflicts
        assert r.status_code == 409, (r.status_code, r.text[:300])
        conflicts += 1
        base = r.json()["version"]
    raise AssertionError("no converge")


def _check_log(g, expected_ops):
    ops, version = g.committed(0)
    seqs = [o["seq"] for o in ops]
    assert seqs == list(range(1, len(seqs) + 1)), "huecos o repeticiones en seq"
    assert len(seqs) == expected_ops and version == expected_ops == g.version_now()
    assert len({o["op_id"] for o in ops}) == len(ops)
    es, ls, _ = replay(g)
    assert es == g.ents() and ls == g.links()


def test_ten_writers_current_version_no_gaps(g):
    g.add(ent("seed", "rastro.Domain", "seed.com"))
    base = g.version_now()
    barrier = threading.Barrier(N)

    def work(i):
        barrier.wait()
        return _write_with_rebase(
            g, lambda: [add_ents(ent("t", "rastro.Domain", f"w{i}.com"))], base
        )

    with ThreadPoolExecutor(N) as ex:
        res = list(ex.map(work, range(N)))
    assert sum(1 for r in res if r)
    assert len(g.ents()) == N + 1
    _check_log(g, N + 1)
    assert sorted(r[0]["results"][0]["seq"] for r in res) == list(range(2, N + 2))


def test_ten_writers_stale_version(g):
    for i in range(3):
        g.add(ent("s", "rastro.Domain", f"seed{i}.com"))
    barrier = threading.Barrier(N)

    def work(i):
        barrier.wait()
        return _write_with_rebase(g, lambda: [add_ents(ent("t", "rastro.Domain", f"w{i}.com"))], 0)

    with ThreadPoolExecutor(N) as ex:
        res = list(ex.map(work, range(N)))
    assert all(c >= 1 for _, c in res), "con base 0 todos deben recibir al menos un 409"
    assert len(g.ents()) == 3 + N
    _check_log(g, 3 + N)


def test_stale_writers_without_retry_are_rejected_not_applied(g):
    g.add(ent("s", "rastro.Domain", "seed.com"))
    barrier = threading.Barrier(N)

    def work(i):
        barrier.wait()
        return g.api.post(
            g.path + "/ops",
            json={"base_version": 0, "ops": [add_ents(ent("t", "rastro.Domain", f"w{i}.com"))]},
        )

    with ThreadPoolExecutor(N) as ex:
        rs = list(ex.map(work, range(N)))
    assert [r.status_code for r in rs] == [409] * N
    assert len(g.ents()) == 1
    _check_log(g, 1)


def test_same_base_race_exactly_one_wins_per_round(g):
    barrier = threading.Barrier(N)

    def work(i):
        barrier.wait()
        return g.api.post(
            g.path + "/ops",
            json={"base_version": 0, "ops": [add_ents(ent("t", "rastro.Domain", f"w{i}.com"))]},
        )

    with ThreadPoolExecutor(N) as ex:
        rs = list(ex.map(work, range(N)))
    codes = sorted(r.status_code for r in rs)
    assert codes == [200] + [409] * (N - 1), codes
    assert len(g.ents()) == 1
    _check_log(g, 1)


def test_concurrent_edits_of_same_entity_converge_to_last_committed(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "a.com"))
    a = ids["a"]
    base = g.version_now()

    def work(i):
        return _write_with_rebase(g, lambda: [upd(a, weight=i + 1)], base)

    with ThreadPoolExecutor(N) as ex:
        res = list(ex.map(work, range(N)))
    last = max(res, key=lambda r: r[0]["results"][0]["seq"])
    assert g.ents()[a]["weight"] == next(
        e["entity"]["weight"]
        for e in last[0]["results"][0]["effects"]
        if e["kind"] == "entity_upsert"
    )
    _check_log(g, 1 + N)


def test_concurrent_adds_of_same_value_merge_to_one_entity(g):
    base = 0

    def work(i):
        return _write_with_rebase(
            g,
            lambda: [
                add_ents(
                    ent(
                        "t",
                        "rastro.Domain",
                        ["x.com", "X.COM.", "x.com"][i % 3],
                        note=f"n{i}",
                        weight=i,
                    )
                )
            ],
            base,
        )

    with ThreadPoolExecutor(N) as ex:
        res = list(ex.map(work, range(N)))
    assert len(g.ents()) == 1
    e = next(iter(g.ents().values()))
    assert e["weight"] == N - 1
    for i in range(N):
        assert f"n{i}" in e["note"]
    assert len({id_map(r[0]["results"][0])["t"] for r in res}) == 1
    _check_log(g, N)


def test_concurrent_duplicate_links_sum_count(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "a.com"), ent("b", "rastro.Domain", "b.com"))
    base = g.version_now()

    def work(i):
        return _write_with_rebase(g, lambda: [add_links(lnk("l", ids["a"], ids["b"]))], base)

    with ThreadPoolExecutor(N) as ex:
        list(ex.map(work, range(N)))
    (lk,) = g.links().values()
    assert lk["count"] == N
    _check_log(g, 1 + N)


def test_concurrent_delete_and_update_same_entity_atomic_outcomes(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "a.com"))
    a = ids["a"]
    base = g.version_now()
    barrier = threading.Barrier(2)

    def work(kind):
        barrier.wait()
        ops = [delete([a])] if kind == "d" else [upd(a, weight=9)]
        return g.api.post(g.path + "/ops", json={"base_version": base, "ops": ops})

    with ThreadPoolExecutor(2) as ex:
        rs = list(ex.map(work, ["d", "u"]))
    assert sorted(r.status_code for r in rs) == [200, 409]
    _check_log(g, 2)


def test_concurrent_delete_of_same_entity_applied_once(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "a.com"), ent("b", "rastro.Domain", "b.com"))
    g.ok([add_links(lnk("l", ids["a"], ids["b"]))])
    base = g.version_now()

    def work(_):
        return g.api.post(g.path + "/ops", json={"base_version": base, "ops": [delete([ids["a"]])]})

    with ThreadPoolExecutor(N) as ex:
        rs = list(ex.map(work, range(N)))
    assert sorted(r.status_code for r in rs).count(200) == 1
    assert all(r.status_code in (200, 409, 422) for r in rs)
    assert set(g.ents()) == {ids["b"]} and not g.links()
    _check_log(g, 3)


def test_reads_are_coherent_while_writing(g):
    """state.version coincide con el número de entidades (cada op añade una) en toda lectura."""
    stop = threading.Event()
    bad = []

    def reader():
        while not stop.is_set():
            r = g.api.get(g.path + "/state")
            st = r.json()
            if len(st["entities"]) != st["version"]:
                bad.append((st["version"], len(st["entities"])))
            r2 = g.api.get(g.path + "/ops", params={"since": 0, "limit": 5000})
            b = r2.json()
            if len(b["ops"]) != b["version"]:
                bad.append(("ops", b["version"], len(b["ops"])))

    def writer(i):
        for j in range(5):
            _write_with_rebase(
                g,
                lambda j=j: [add_ents(ent("t", "rastro.Domain", f"w{i}-{j}.com"))],
                g.version_now(),
            )

    rt = [threading.Thread(target=reader) for _ in range(3)]
    for t in rt:
        t.start()
    try:
        with ThreadPoolExecutor(5) as ex:
            list(ex.map(writer, range(5)))
    finally:
        stop.set()
        for t in rt:
            t.join()
    assert not bad, bad[:5]
    _check_log(g, 25)


def test_two_clients_diverge_then_converge_via_409_ops(g):
    """F1-10: el cliente con versión antigua recibe las operaciones pendientes y converge al mismo estado."""
    from graph_helpers import apply_effects

    ids, _ = g.add(ent("a", "rastro.Domain", "a.com"))
    base = g.version_now()
    mine_es, mine_ls = dict(g.ents()), {}
    g.ok([add_ents(ent("b", "rastro.Domain", "b.com"))])  # otro cliente
    g.ok([upd(ids["a"], note="del otro")])
    r = g.post([add_ents(ent("c", "rastro.Domain", "c.com"))], base=base)
    assert r.status_code == 409
    for o in r.json()["ops"]:
        apply_effects(mine_es, mine_ls, o["effects"])
    body = g.ok([add_ents(ent("c", "rastro.Domain", "c.com"))], base=r.json()["version"])
    for o in body["results"]:
        apply_effects(mine_es, mine_ls, o["effects"])
    assert mine_es == g.ents()


def test_parallel_requests_with_many_ops_keep_seq_contiguous(g):
    def work(i):
        ops = [add_ents(ent(f"t{k}", "rastro.Domain", f"p{i}-{k}.com")) for k in range(20)]
        return _write_with_rebase(g, lambda: ops, g.version_now())

    with ThreadPoolExecutor(6) as ex:
        res = list(ex.map(work, range(6)))
    assert len(g.ents()) == 120
    _check_log(g, 120)
    seqs = sorted(r["seq"] for body, _ in res for r in body["results"])
    assert seqs == list(range(1, 121))
    for body, _ in res:
        s = [r["seq"] for r in body["results"]]
        assert s == list(range(s[0], s[0] + 20)), "las ops de un lote son consecutivas"


def test_concurrent_writers_two_graphs_independent_versions(g, g2):
    def work(args):
        gg, i = args
        return _write_with_rebase(
            gg, lambda: [add_ents(ent("t", "rastro.Domain", f"w{i}.com"))], gg.version_now()
        )

    jobs = [(g if i % 2 == 0 else g2, i) for i in range(12)]
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(work, jobs))
    _check_log(g, 6)
    _check_log(g2, 6)


def test_concurrent_restore_same_id_only_one_succeeds(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "a.com"))
    before = g.one(delete([ids["a"]]))["effects"][0]["before"]
    base = g.version_now()
    from graph_helpers import op

    def work(_):
        return g.api.post(
            g.path + "/ops",
            json={
                "base_version": base,
                "ops": [op("restore", {"entities": [before], "links": []}, uuid7())],
            },
        )

    with ThreadPoolExecutor(N) as ex:
        rs = list(ex.map(work, range(N)))
    assert sorted(r.status_code for r in rs).count(200) == 1
    assert [r.status_code for r in rs if r.status_code != 200] == [409] * (N - 1)
    assert list(g.ents()) == [ids["a"]]
    _check_log(g, 3)
