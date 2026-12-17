"""F1-13 (servidor): el estado se conserva tal como se guardó; procedencia; rendimiento."""

import os
import time
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import insert, text

from rastro_api.db.base import get_engine
from rastro_api.db.graph_models import Provenance
from tests.conftest import ADMIN, Client, login
from tests.graph_api_helpers import add, id_map, new_graph, op, post, post_ok, state


async def test_state_survives_reload(admin: Client) -> None:
    _, gid = await new_graph(admin)
    res = await post_ok(
        admin,
        gid,
        0,
        add("a.com", "b.com", note="**markdown**", bookmark="green", weight=40, x=1.25, y=-3.5),
        op(
            "add_links",
            {
                "links": [
                    {
                        "tmp_id": "l",
                        "source_id": "t0-a.com",
                        "target_id": "t1-b.com",
                        "label": "dns",
                        "direction": "both",
                        "thickness": 3,
                    }
                ]
            },
        ),
    )
    ids = id_map(res["results"][0])
    a = ids["t0-a.com"]
    await post_ok(
        admin,
        gid,
        2,
        op("move", {"positions": [{"id": a, "x": 100.5, "y": 200.25}]}),
        op(
            "update_entity",
            {
                "id": a,
                "set": {
                    "overlays": [{"kind": "text", "position": "ne", "value": "!"}],
                    "pinned": True,
                    "display_overrides": {"size": 2},
                },
            },
        ),
    )
    fresh = await login(*ADMIN)  # «recargar la página»: otra sesión lee el estado
    st = await state(fresh, gid)
    ea = next(e for e in st["entities"] if e["id"] == a)
    assert (ea["x"], ea["y"], ea["note"], ea["bookmark"], ea["weight"]) == (
        100.5,
        200.25,
        "**markdown**",
        "green",
        40,
    )
    assert (
        ea["overlays"] == [{"kind": "text", "position": "ne", "value": "!"}]
        and ea["pinned"] is True
    )
    assert ea["display_overrides"] == {"size": 2}
    [lk] = st["links"]
    assert (lk["label"], lk["direction"], lk["thickness"], lk["count"], lk["manual"]) == (
        "dns",
        "both",
        3,
        1,
        True,
    )
    await fresh.aclose()


async def test_restore_uses_canonical_provenance(admin: Client) -> None:
    _, gid = await new_graph(admin)
    res = await post_ok(admin, gid, 0, add("a.com"))
    eid = id_map(res["results"][0])["t0-a.com"]
    pid = uuid.uuid4()
    async with get_engine().begin() as conn:
        await conn.execute(
            insert(Provenance.__table__).values(
                id=pid,
                graph_id=uuid.UUID(gid),
                subject_kind="entity",
                subject_id=uuid.UUID(eid),
                transform_id="core.dns.domain_to_ipv4",
                transform_version="1.0.0",
                parameters={},
                executed_by="root",
                executed_at=datetime(2026, 12, 17, tzinfo=UTC),
                source_name="dns",
            )
        )
        # Como hará un transform (F2): la entidad cita ese registro de procedencia.
        await conn.execute(
            text("UPDATE entities SET provenance = CAST(:p AS jsonb) WHERE id = :id"),
            {"p": f'[{{"id": "{pid}", "transform_id": "copia.antigua"}}]', "id": uuid.UUID(eid)},
        )
    deleted = await post_ok(admin, gid, 1, op("delete", {"entity_ids": [eid], "link_ids": []}))
    before = deleted["results"][0]["effects"][0]["before"]
    # Solo cuenta el id: el contenido de la procedencia sale de la tabla, no del cuerpo.
    sent = {**before, "provenance": [{"id": str(pid), "transform_id": "falsificado"}]}
    await post_ok(admin, gid, 2, op("restore", {"entities": [sent], "links": []}))
    [e] = (await state(admin, gid))["entities"]
    assert e["id"] == eid and e["created_at"] == before["created_at"]
    [p] = e["provenance"]
    assert p["id"] == str(pid) and p["transform_id"] == "core.dns.domain_to_ipv4"
    assert p["executed_at"] == "2026-12-17T00:00:00.000000+00:00"
    await post_ok(admin, gid, 3, op("delete", {"entity_ids": [eid], "link_ids": []}))
    # Una procedencia que la entidad no tenía no se puede añadir al restaurar (F1-09).
    other = {**before, "provenance": [{"id": str(uuid.uuid4())}]}
    r = await post(admin, gid, 4, op("restore", {"entities": [other], "links": []}))
    assert r.status_code == 422 and r.json()["detail"][0]["type"] == "not_restorable"


async def test_restore_cannot_reuse_ids_from_another_graph(admin: Client) -> None:
    _, g1 = await new_graph(admin)
    _, g2 = await new_graph(admin)
    res = await post_ok(admin, g1, 0, add("a.com"))
    entity = res["results"][0]["effects"][0]["entity"]
    r = await post(admin, g2, 0, op("restore", {"entities": [entity], "links": []}))
    assert r.status_code == 422 and r.json()["detail"][0]["type"] == "already_exists"
    r = await post(admin, g2, 0, op("update_entity", {"id": entity["id"], "set": {"note": "x"}}))
    assert r.status_code == 422 and r.json()["detail"][0]["type"] == "not_found"
    assert (await state(admin, g1))["entities"] == [entity]


async def test_add_5000_entities_under_3_seconds(admin: Client) -> None:
    """Riesgo de F1-PLAN: 5.000 altas con fusión, candidatas buscadas en una sola consulta."""
    _, gid = await new_graph(admin)
    await post_ok(admin, gid, 0, add(*(f"host{i}.ejemplo.com" for i in range(0, 5000, 2))))
    values = [f"HOST{i}.ejemplo.com." for i in range(5000)]  # la mitad se fusiona
    start = time.perf_counter()
    res = await post_ok(admin, gid, 1, add(*values))
    elapsed = time.perf_counter() - start
    merged = sum(1 for f in res["results"][0]["effects"] if f["kind"] == "id_map" and f["merged"])
    assert merged == 2500
    print(f"\nadd_entities 5000 (2500 fusiones): {elapsed:.2f} s")
    assert elapsed < 3.0
    assert len((await state(admin, gid))["entities"]) == 5000


@pytest.mark.skipif(not os.environ.get("RASTRO_BENCH"), reason="medición larga: RASTRO_BENCH=1")
async def test_bench_state_50k_entities_100k_links(admin: Client) -> None:
    _, gid = await new_graph(admin)
    g = uuid.UUID(gid)
    async with get_engine().begin() as conn:
        await conn.execute(
            text(
                """
                INSERT INTO entities SELECT gen_random_uuid(), :g, 'rastro.Domain',
                  'h' || i || '.ejemplo.com', 'h' || i || '.ejemplo.com',
                  jsonb_build_object('fqdn', 'h' || i || '.ejemplo.com'), '{}', 0, NULL, '',
                  '[]', false, random() * 1000, random() * 1000, 'root', now(), now(), '[]'
                FROM generate_series(1, 50000) i
                """
            ),
            {"g": g},
        )
        await conn.execute(
            text(
                """
                WITH e AS (
                  SELECT id, coalesce(lead(id) OVER (ORDER BY id),
                    first_value(id) OVER (ORDER BY id)) AS nxt
                  FROM entities WHERE graph_id = :g
                )
                INSERT INTO links SELECT gen_random_uuid(), :g, e.id, e.nxt, k::text, '{}',
                  'forward', 'solid', 1, NULL, 1, true, '[]'
                FROM e CROSS JOIN (VALUES (1), (2)) v(k)
                """
            ),
            {"g": g},
        )
    start = time.perf_counter()
    r = await admin.get(f"/api/graphs/{gid}/state")
    elapsed = time.perf_counter() - start
    body = r.json()
    assert len(body["entities"]) == 50_000 and len(body["links"]) == 100_000
    print(f"\nGET /state 50k+100k: {elapsed:.2f} s, {len(r.content) / 1e6:.1f} MB")
