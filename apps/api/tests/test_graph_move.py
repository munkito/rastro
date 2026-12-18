"""`move` registra solo posiciones (`entity_move`, F1.md §3.2): poco registro y se guarda bien."""

from tests.conftest import Client
from tests.graph_api_helpers import add, id_map, new_graph, op, post_ok, state


def positions(ids: list[str], dx: float) -> dict[str, object]:
    return {"positions": [{"id": i, "x": k + dx, "y": -k} for k, i in enumerate(ids)]}


async def test_moving_many_entities_records_only_positions(admin: Client) -> None:
    _, gid = await new_graph(admin)
    names = [f"h{k}.mover.example" for k in range(2000)]
    res = await post_ok(admin, gid, 0, add(*names))
    ids = list(id_map(res["results"][0]).values())
    before = {e["id"]: e for e in (await state(admin, gid))["entities"]}

    r = await admin.post(
        f"/api/graphs/{gid}/ops",
        json={"base_version": 1, "ops": [op("move", positions(ids, 0.5))]},
        headers={"X-Rastro-CSRF": "1"},
    )
    assert r.status_code == 200, r.text
    [result] = r.json()["results"]
    assert len(result["effects"]) == len(ids)
    for k, fx in enumerate(result["effects"]):
        e = before[fx["id"]]
        assert fx == {
            "kind": "entity_move",
            "id": ids[k],
            "x": k + 0.5,
            "y": float(-k),
            "before": {"x": e["x"], "y": e["y"]},
        }
    # ≈ 110 bytes por entidad (con la entidad entera eran ≈ 900)
    assert len(r.content) < 200 * len(ids)

    after = {e["id"]: e for e in (await state(admin, gid))["entities"]}
    for k, i in enumerate(ids):
        assert (after[i]["x"], after[i]["y"]) == (k + 0.5, -k)
        assert after[i] == {**before[i], "x": k + 0.5, "y": -k}  # nada más cambia


async def test_move_with_other_ops_in_the_same_request(admin: Client) -> None:
    _, gid = await new_graph(admin)
    res = await post_ok(admin, gid, 0, add("a.com", "b.com", "c.com"))
    ids = id_map(res["results"][0])
    a, b, c = ids["t0-a.com"], ids["t1-b.com"], ids["t2-c.com"]
    pos = [{"id": i, "x": 10.0, "y": 20.0} for i in (a, b, c)]
    await post_ok(
        admin,
        gid,
        1,
        op("update_entity", {"id": a, "set": {"note": "antes"}}),
        op("move", {"positions": pos}),
        op("update_entity", {"id": b, "set": {"note": "después"}}),
        op("delete", {"entity_ids": [c], "link_ids": []}),
    )
    st = {e["id"]: e for e in (await state(admin, gid))["entities"]}
    assert set(st) == {a, b}
    assert (st[a]["x"], st[a]["y"], st[a]["note"]) == (10.0, 20.0, "antes")
    assert (st[b]["x"], st[b]["y"], st[b]["note"]) == (10.0, 20.0, "después")
