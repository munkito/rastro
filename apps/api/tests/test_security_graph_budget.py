"""Presupuestos en bytes de `POST /ops` (escaneo de F8, con BD).

- F8: los `effects` de una petición tienen tope (422 `effects_too_large`).
- F10: reenviar `op_id` ya aplicados tiene tope (422 `replay_too_large`).
- F15: `restore` lee como mucho los últimos estados de cada id y con tope (422
  `restore_too_large`), y nada del historial de lo que ya existe.
- F25: el trabajo de medir propiedades se cuenta en bytes entre relanzados (422
  `batch_too_complex`).
"""

import uuid
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.graph import oplog
from rastro_api.core.graph import ops as ops_mod
from rastro_api.db.base import get_engine
from tests.conftest import Client
from tests.graph_api_helpers import add, id_map, new_graph, op, post, post_ok, state


def _detail(r: Any) -> dict[str, Any]:
    d: dict[str, Any] = r.json()["detail"][0]
    return d


async def _version(client: Client, gid: str) -> int:
    page = (await client.get(f"/api/graphs/{gid}/ops", params={"since": 0})).json()
    return int(page["version"])


# --- F8 ---------------------------------------------------------------------------------------


async def test_effects_of_a_request_have_a_byte_budget(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, gid = await new_graph(admin)
    res = await post_ok(admin, gid, 0, add("a.com", note="n" * 5000))
    eid = next(iter(id_map(res["results"][0]).values()))
    toggles = [op("update_entity", {"id": eid, "set": {"weight": i % 2 + 1}}) for i in range(10)]
    monkeypatch.setattr(ops_mod, "EFFECTS_MAX_BYTES", 30_000)
    r = await post(admin, gid, 1, *toggles)
    assert r.status_code == 422, r.text
    d = _detail(r)
    assert d["type"] == "effects_too_large" and d["loc"][0] == "ops" and 0 < d["loc"][1] < 10
    assert await _version(admin, gid) == 1  # nada escrito
    monkeypatch.setattr(ops_mod, "EFFECTS_MAX_BYTES", 10_000_000)
    assert (await post_ok(admin, gid, 1, *toggles))["version"] == 11


# --- F10 --------------------------------------------------------------------------------------


async def test_replay_of_known_op_ids_has_a_byte_budget(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, gid = await new_graph(admin)
    sent = [add(f"r{i}.com", note="z" * 2000) for i in range(3)]
    first = await post_ok(admin, gid, 0, *sent)
    monkeypatch.setattr(oplog, "REPLAY_MAX_BYTES", 3000)
    r = await post(admin, gid, 3, *sent)
    assert r.status_code == 422, r.text
    assert _detail(r)["type"] == "replay_too_large"
    monkeypatch.setattr(oplog, "REPLAY_MAX_BYTES", 10_000_000)
    again = await post_ok(admin, gid, 3, *sent)
    assert again["results"] == first["results"]


# --- F15 --------------------------------------------------------------------------------------


async def _link_with_history(client: Client, n: int) -> tuple[str, list[str], str]:
    """Un enlace con `n` estados anteriores registrados (cada repetido suma su `count`)."""
    _, gid = await new_graph(client)
    res = await post_ok(client, gid, 0, add("a.com", "b.com"))
    ids = list(id_map(res["results"][0]).values())
    item = {"tmp_id": "l", "source_id": ids[0], "target_id": ids[1]}
    lres = await post_ok(client, gid, 1, op("add_links", {"links": [item]}))
    lid = id_map(lres["results"][0])["l"]
    for i in range(n):
        await post_ok(client, gid, 2 + i, op("add_links", {"links": [item]}))
    return gid, ids, lid


async def test_recorded_states_keep_only_the_latest_per_id(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    gid, _, lid = await _link_with_history(admin, 6)
    monkeypatch.setattr(oplog, "RECORDS_PER_ID", 3)
    async with AsyncSession(get_engine()) as db:
        states = await oplog.recorded_states(db, uuid.UUID(gid), [lid])
    assert [s["count"] for _, _, s in states] == [4, 5, 6]
    monkeypatch.setattr(oplog, "RECORDS_MAX_BYTES", 100)
    async with AsyncSession(get_engine()) as db:
        with pytest.raises(oplog.RecordsTooLarge):
            await oplog.recorded_states(db, uuid.UUID(gid), [lid])


async def test_restore_of_an_existing_link_reads_no_history(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    gid, _, lid = await _link_with_history(admin, 3)
    asked: list[list[str]] = []
    real = oplog.recorded_states

    async def spy(db: Any, g: Any, ids: list[str]) -> Any:
        asked.append(list(ids))
        return await real(db, g, ids)

    monkeypatch.setattr(oplog, "recorded_states", spy)
    [link] = (await state(admin, gid))["links"]
    r = await post(admin, gid, 5, op("restore", {"links": [link]}))
    assert r.status_code == 422 and _detail(r)["type"] == "already_exists"
    assert all(lid not in ids for ids in asked)


async def test_restore_over_the_history_budget_is_422(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    gid, _, lid = await _link_with_history(admin, 3)
    [link] = (await state(admin, gid))["links"]
    await post_ok(admin, gid, 5, op("delete", {"link_ids": [lid]}))
    monkeypatch.setattr(oplog, "RECORDS_MAX_BYTES", 100)
    r = await post(admin, gid, 6, op("restore", {"links": [link]}))
    assert r.status_code == 422, r.text
    assert _detail(r)["type"] == "restore_too_large"
    monkeypatch.setattr(oplog, "RECORDS_MAX_BYTES", 10_000_000)
    await post_ok(admin, gid, 6, op("restore", {"links": [link]}))


# --- F25 --------------------------------------------------------------------------------------


async def test_measuring_work_is_bounded_in_bytes(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, gid = await new_graph(admin)
    res = await post_ok(admin, gid, 0, add("w.com"))
    eid = next(iter(id_map(res["results"][0]).values()))
    batch = [
        op("update_entity", {"id": eid, "set": {"properties": {"p": f"{i}" * 20_000}}})
        for i in range(5)
    ]
    monkeypatch.setattr(ops_mod, "WORK_BUDGET_BYTES", 50_000)
    r = await post(admin, gid, 1, *batch)
    assert r.status_code == 422, r.text
    assert _detail(r)["type"] == "batch_too_complex"
    monkeypatch.setattr(ops_mod, "WORK_BUDGET_BYTES", 10_000_000)
    assert (await post_ok(admin, gid, 1, *batch))["version"] == 6
