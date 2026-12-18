"""F1-09: `entities` y `links` se reconstruyen solo a partir de los `effects` del registro."""

import random
import uuid
from typing import Any

import pytest
from sqlalchemy import text

from rastro_api.core.graph import store
from rastro_api.db.base import get_engine
from tests.conftest import Client
from tests.graph_api_helpers import new_graph, op, post, state

VALUES = ["a.com", "A.com.", "b.com", "mx.a.com", "c.com", "café.es", "XN--CAF-DMA.ES", "d.com"]
TYPES = ["rastro.DNSName", "rastro.Domain", "rastro.MXRecord", "rastro.Website"]


def _random_op(rng: random.Random, st: dict[str, Any], n: int) -> dict[str, Any]:
    ents = [e["id"] for e in st["entities"]]
    links = [lk["id"] for lk in st["links"]]
    kind = rng.choice(
        ["add", "add", "add", "update", "update", "delete", "link", "link", "move", "uplink"]
    )
    if kind == "add" or not ents:
        items = [
            {
                "tmp_id": f"t{n}-{k}",
                "type_id": rng.choice(TYPES),
                "value": rng.choice(VALUES),
                "note": rng.choice(["", "", f"nota {n}"]),
                "weight": rng.randint(0, 100),
                "bookmark": rng.choice([None, "red", "blue"]),
                "properties": rng.choice([{}, {"registrar": f"R{rng.randint(1, 3)}"}]),
            }
            for k in range(rng.randint(1, 4))
        ]
        return op("add_entities", {"entities": items})
    if kind == "update":
        changes = rng.choice(
            [
                {"value": rng.choice(VALUES)},
                {"type_id": rng.choice(TYPES)},
                {"note": f"editada {n}", "bookmark": None, "pinned": True},
                {
                    "weight": rng.randint(0, 100),
                    "overlays": [{"kind": "text", "position": "n", "value": "x"}],
                },
            ]
        )
        return op("update_entity", {"id": rng.choice(ents), "set": changes})
    if kind == "delete":
        return op(
            "delete",
            {
                "entity_ids": rng.sample(ents, k=min(len(ents), rng.randint(0, 2))),
                "link_ids": rng.sample(links, k=min(len(links), 1)),
            },
        )
    if kind == "link" and len(ents) > 1:
        s, t = rng.sample(ents, 2)
        return op(
            "add_links",
            {
                "links": [
                    {
                        "tmp_id": f"l{n}",
                        "source_id": s,
                        "target_id": t,
                        "label": rng.choice(["", "r"]),
                    }
                ]
            },
        )
    if kind == "uplink" and links:
        return op(
            "update_link",
            {
                "id": rng.choice(links),
                "set": {"style": rng.choice(["solid", "dotted"]), "thickness": rng.randint(1, 5)},
            },
        )
    return op(
        "move",
        {
            "positions": [
                {"id": i, "x": rng.uniform(-100, 100), "y": rng.uniform(-100, 100)}
                for i in rng.sample(ents, k=min(3, len(ents)))
            ]
        },
    )


def _restore_from(effects: list[dict[str, Any]]) -> dict[str, Any]:
    return op(
        "restore",
        {
            "entities": [f["before"] for f in effects if f["kind"] == "entity_delete"],
            "links": [f["before"] for f in effects if f["kind"] == "link_delete"],
        },
    )


async def _rows(gid: uuid.UUID) -> tuple[list[Any], list[Any]]:
    async with get_engine().connect() as conn:
        ents = (
            await conn.execute(
                text("SELECT * FROM entities WHERE graph_id = :g ORDER BY id"), {"g": gid}
            )
        ).all()
        links = (
            await conn.execute(
                text("SELECT * FROM links WHERE graph_id = :g ORDER BY id"), {"g": gid}
            )
        ).all()
    return list(ents), list(links)


def _naive_replay(ops: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
    ents: dict[str, Any] = {}
    links: dict[str, Any] = {}
    for c in ops:
        for f in c["effects"]:
            if f["kind"] == "entity_upsert":
                ents[f["entity"]["id"]] = f["entity"]
            elif f["kind"] == "entity_move":
                ents[f["id"]] = {**ents[f["id"]], "x": f["x"], "y": f["y"]}
            elif f["kind"] == "entity_delete":
                del ents[f["id"]]
            elif f["kind"] == "link_upsert":
                links[f["link"]["id"]] = f["link"]
            elif f["kind"] == "link_delete":
                del links[f["id"]]
    return ents, links


@pytest.mark.parametrize("seed", [1, 2, 3])
async def test_rebuild_from_effects(admin: Client, seed: int) -> None:
    rng = random.Random(seed)  # noqa: S311  (secuencia reproducible, no criptográfica)
    _, gid = await new_graph(admin)
    applied = merges = restores = 0
    for n in range(70):
        st = await state(admin, gid)
        o = _random_op(rng, st, n)
        r = await post(admin, gid, st["version"], o)
        if r.status_code == 422:
            continue  # p. ej., un valor que no vale para el tipo elegido al azar
        assert r.status_code == 200, r.text
        applied += 1
        effects = r.json()["results"][0]["effects"]
        merges += sum(1 for f in effects if f["kind"] == "id_map" and f["merged"])
        if (
            any(f["kind"] in ("entity_delete", "link_delete") for f in effects)
            and rng.random() < 0.5
        ):
            r2 = await post(admin, gid, r.json()["version"], _restore_from(effects))
            assert r2.status_code == 200, r2.text
            restores += 1
    assert applied > 40 and merges > 3 and restores > 0

    graph_id = uuid.UUID(gid)
    before = await _rows(graph_id)
    final = await state(admin, gid)
    log = (await admin.get(f"/api/graphs/{gid}/ops", params={"since": 0, "limit": 5000})).json()
    assert log["version"] == final["version"]

    # 1. Repetición ingenua en memoria == GET /state.
    ents, links = _naive_replay(log["ops"])
    assert sorted(ents.values(), key=lambda e: e["id"]) == sorted(
        final["entities"], key=lambda e: e["id"]
    )
    assert sorted(links.values(), key=lambda lk: lk["id"]) == sorted(
        final["links"], key=lambda lk: lk["id"]
    )

    # 2. Se vacían las tablas y se reconstruyen en la BD desde los effects del registro.
    from sqlalchemy.ext.asyncio import AsyncSession

    async with AsyncSession(get_engine()) as db:
        await db.execute(text("DELETE FROM links WHERE graph_id = :g"), {"g": graph_id})
        await db.execute(text("DELETE FROM entities WHERE graph_id = :g"), {"g": graph_id})
        effects = (
            (
                await db.execute(
                    text("SELECT effects FROM graph_ops WHERE graph_id = :g ORDER BY seq"),
                    {"g": graph_id},
                )
            )
            .scalars()
            .all()
        )
        left = await db.scalar(
            text("SELECT count(*) FROM entities WHERE graph_id = :g"), {"g": graph_id}
        )
        assert left == 0 and before[0]
        await store.apply_effects(db, graph_id, (f for fx in effects for f in fx))
        await db.commit()
    assert await _rows(graph_id) == before
