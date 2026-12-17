"""Concurrencia (F1-10, servidor), idempotencia y registro append-only (F1-09)."""

import asyncio
import uuid
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from rastro_api.db.base import get_engine
from tests.conftest import ADMIN, Client, login
from tests.graph_api_helpers import add, id_map, new_graph, op, post, post_ok, state


async def test_stale_client_gets_409_with_pending_ops_and_converges(admin: Client) -> None:
    _, gid = await new_graph(admin)
    other = await login(*ADMIN)
    base = (await state(other, gid))["version"]
    mine = add("a.com", "b.com")
    await post_ok(admin, gid, base, mine)
    theirs = add("B.COM.", "c.com")
    r = await post(other, gid, base, theirs)
    assert r.status_code == 409
    body = r.json()
    assert body["detail"] == "version_conflict" and body["version"] == 1 and body["more"] is False
    assert [c["op_id"] for c in body["ops"]] == [mine["op_id"]]
    # El cliente hace rebase y reenvía con la versión nueva.
    res = await post_ok(other, gid, body["version"], theirs)
    assert res["version"] == 2
    s1, s2 = await state(admin, gid), await state(other, gid)
    assert s1 == s2 and len(s1["entities"]) == 3
    await other.aclose()


async def test_resending_same_op_id_does_not_duplicate(admin: Client) -> None:
    _, gid = await new_graph(admin)
    o = add("a.com")
    first = await post_ok(admin, gid, 0, o)
    again = await post_ok(admin, gid, 0, o)  # respuesta perdida: reenvío con la versión vieja
    assert again == first
    assert (await state(admin, gid))["version"] == 1
    # Mezcla de ya aplicada y nueva: la aplicada no cuenta como conflicto.
    o2 = add("b.com")
    mixed = await post_ok(admin, gid, 0, o, o2)
    assert mixed["results"][0] == first["results"][0] and mixed["results"][1]["seq"] == 2
    st = await state(admin, gid)
    assert st["version"] == 2 and len(st["entities"]) == 2


async def test_known_op_does_not_hide_foreign_ops(admin: Client) -> None:
    _, gid = await new_graph(admin)
    o = add("a.com")
    await post_ok(admin, gid, 0, o)
    await post_ok(admin, gid, 1, add("b.com"))
    r = await post(admin, gid, 0, o, add("c.com"))
    assert r.status_code == 409 and len(r.json()["ops"]) == 2


async def test_future_base_version_is_conflict(admin: Client) -> None:
    _, gid = await new_graph(admin)
    r = await post(admin, gid, 7, add("a.com"))
    assert r.status_code == 409 and r.json()["version"] == 0 and r.json()["ops"] == []


async def _writer(client: Client, gid: str, ops: list[dict[str, Any]]) -> None:
    base = 0
    for _ in range(100):
        r = await post(client, gid, base, *ops)
        if r.status_code == 200:
            return
        assert r.status_code == 409, r.text
        base = r.json()["version"]
    raise AssertionError("no converge")


async def test_simultaneous_posts_keep_seq_contiguous(admin: Client) -> None:
    _, gid = await new_graph(admin)
    clients = [await login(*ADMIN) for _ in range(8)]
    batches = [[add(f"w{i}-{j}.com") for j in range(3)] for i in range(len(clients))]
    await asyncio.gather(*(_writer(c, gid, b) for c, b in zip(clients, batches, strict=True)))
    async with get_engine().connect() as conn:
        seqs = (
            (
                await conn.execute(
                    text("SELECT seq FROM graph_ops WHERE graph_id = :g ORDER BY seq"),
                    {"g": uuid.UUID(gid)},
                )
            )
            .scalars()
            .all()
        )
    assert list(seqs) == list(range(1, 25))
    st = await state(admin, gid)
    assert st["version"] == 24 and len(st["entities"]) == 24
    for c in clients:
        await c.aclose()


async def test_simultaneous_same_op_id_applies_once(admin: Client) -> None:
    _, gid = await new_graph(admin)
    clients = [await login(*ADMIN) for _ in range(5)]
    o = add("a.com")
    results = await asyncio.gather(*(post(c, gid, 0, o) for c in clients))
    assert {r.status_code for r in results} == {200}
    assert all(r.json() == results[0].json() for r in results)
    assert (await state(admin, gid))["version"] == 1
    for c in clients:
        await c.aclose()


@pytest.mark.parametrize(
    "sql", ["UPDATE graph_ops SET author = 'x'", "DELETE FROM graph_ops", "TRUNCATE graph_ops"]
)
async def test_graph_ops_is_append_only(admin: Client, sql: str) -> None:
    _, gid = await new_graph(admin)
    await post_ok(admin, gid, 0, add("a.com"))
    with pytest.raises(DBAPIError, match="append-only"):
        async with get_engine().begin() as conn:
            await conn.execute(text(sql))


async def test_deleting_graph_or_case_cascades(admin: Client) -> None:
    case_id, gid = await new_graph(admin)
    res = await post_ok(
        admin,
        gid,
        0,
        add("a.com", "b.com"),
        op(
            "add_links",
            {"links": [{"tmp_id": "l", "source_id": "t0-a.com", "target_id": "t1-b.com"}]},
        ),
    )
    assert id_map(res["results"][1])
    assert (await admin.delete(f"/api/graphs/{gid}")).status_code == 204
    case2, gid2 = await new_graph(admin)
    await post_ok(admin, gid2, 0, add("x.com"))
    r = await admin.delete(f"/api/cases/{case2}", params={"confirm": "Caso de prueba"})
    assert r.status_code == 204
    async with get_engine().connect() as conn:
        for table in ("graph_ops", "entities", "links"):
            n = await conn.scalar(text(f"SELECT count(*) FROM {table}"))  # noqa: S608
            assert n == 0, table
    assert case_id
