"""Adversarial (ciego): el cursor del barrido de triggers (F5-16; F5.md §4 «Concreción de E5»)."""

from rastro_api.core.transforms.registry import TransformRegistry
from tests.conftest import Client
from tests.f5adv_trig_fixtures import add_dns, ctx_for, delete_ids, fired, settle, sweeps, version
from tests.graph_api_helpers import add, op, post_ok
from tests.machine_run_fixtures import graph_dns, tick
from tests.trigger_fixtures import (
    DNS,
    enable,
    enabled_machine,
    trigger_row,
    trigger_runs,
    trigger_yaml,
)

pytest_plugins = ["tests.trigger_fixtures"]

SUB = trigger_yaml("Sub", DNS, "demo.t.dns_sub")


async def test_lo_que_ya_habia_nunca_dispara(admin: Client, treg: TransformRegistry) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, *(f"p{i}.ejemplo.com" for i in range(60)))
    ref = await enabled_machine(admin, gid, SUB)
    await settle(ctx, 4)
    assert await trigger_runs(gid) == []
    await admin.put(f"/api/graphs/{gid}/triggers/{ref}", json={"enabled": False})
    await add_dns(admin, gid, "durante.ejemplo.com")  # con el trigger apagado
    await enable(admin, gid, ref)  # reactivar mueve el cursor al final
    await settle(ctx, 4)
    assert await trigger_runs(gid) == []
    await add_dns(admin, gid, "nueva.ejemplo.com")
    await settle(ctx, 2)
    assert await fired(gid) == 1


async def test_activar_con_interruptor_global_apagado_no_dispara_lo_previo(
    admin: Client, treg: TransformRegistry
) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    await add_dns(admin, gid, "previa.ejemplo.com")
    await admin.put("/api/admin/machines/settings", json={"triggers_enabled": False})
    await enabled_machine(admin, gid, SUB)
    await tick(ctx)
    await admin.put("/api/admin/machines/settings", json={"triggers_enabled": True})
    await settle(ctx, 3)
    assert await trigger_runs(gid) == []


async def test_borrada_antes_del_barrido_no_rompe_ni_se_resucita(
    admin: Client, treg: TransformRegistry
) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    ref = await enabled_machine(admin, gid, SUB)
    ids = await add_dns(admin, gid, "efimera.ejemplo.com")
    await delete_ids(admin, gid, list(ids.values()))
    await settle(ctx, 4)  # no debe lanzar excepciones
    assert (await trigger_row(gid, ref)).cursor_seq == await version(admin, gid)
    state = (await admin.get(f"/api/graphs/{gid}/state")).json()
    assert "efimera.ejemplo.com" not in {e["value"] for e in state["entities"]}
    assert all(r.status != "failed" for r in await trigger_runs(gid))
    n = len(await trigger_runs(gid))
    await settle(ctx, 2)
    assert len(await trigger_runs(gid)) == n


async def test_borrar_y_deshacer_la_creada_por_trigger(
    admin: Client, treg: TransformRegistry
) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    await enabled_machine(admin, gid, SUB)
    await add_dns(admin, gid, "a.ejemplo.com")
    await settle(ctx, 4)
    state = (await admin.get(f"/api/graphs/{gid}/state")).json()
    child = next(e["id"] for e in state["entities"] if e["value"] == "x.a.ejemplo.com")
    n = len(await trigger_runs(gid))
    effects = await delete_ids(admin, gid, [child])
    before = [e["before"] for e in effects if e["kind"] == "entity_delete"]
    await post_ok(
        admin, gid, await version(admin, gid), op("restore", {"entities": before, "links": []})
    )
    await settle(ctx, 4)
    assert len(await trigger_runs(gid)) == n


async def test_rafaga_de_5000_en_una_operacion(admin: Client, treg: TransformRegistry) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    ref = await enabled_machine(admin, gid, SUB)
    await admin.put("/api/admin/machines/settings", json={"triggers_per_graph_hour": 10_000})
    await add_dns(admin, gid, *(f"b{i}.ejemplo.com" for i in range(5000)))
    await sweeps(ctx)
    runs = await trigger_runs(gid)
    assert runs and all(r.total <= 1000 for r in runs)  # F5.md §4: 1.000 entradas como mucho
    assert 1000 <= sum(r.total for r in runs) <= 5000
    assert (await trigger_row(gid, ref)).cursor_seq == await version(admin, gid)
    n = len(runs)
    await sweeps(ctx, 2)
    assert len(await trigger_runs(gid)) == n  # idempotente


async def test_mas_de_20_paginas_de_operaciones(admin: Client, treg: TransformRegistry) -> None:
    """22.000 operaciones (≈ 22 páginas de 1.000) y la entidad nueva, al final: se alcanza."""
    ctx = ctx_for(treg)
    gid, ids = await graph_dns(admin, "www.ejemplo.com")
    ref = await enabled_machine(admin, gid, SUB)
    ver = await version(admin, gid)
    for _ in range(5):
        moves = [
            op("move", {"positions": [{"id": ids[0], "x": i + 1.0, "y": 0}]}) for i in range(4400)
        ]
        res = await post_ok(admin, gid, ver, *moves)
        ver = res["version"]
    await add_dns(admin, gid, "final.ejemplo.com")
    target = await version(admin, gid)
    for _ in range(12):
        await tick(ctx)
        if (await trigger_row(gid, ref)).cursor_seq >= target:
            break
    assert (await trigger_row(gid, ref)).cursor_seq == target
    await settle(ctx, 2)
    runs = await trigger_runs(gid)
    assert sum(r.total for r in runs) == 1  # la de al final dispara una vez, sin repetir


async def test_alta_y_fusion_en_la_misma_operacion(admin: Client, treg: TransformRegistry) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    await enabled_machine(admin, gid, SUB)
    batch = add("dup.ejemplo.com", "DUP.ejemplo.com", type_id="rastro.DNSName")
    res = await post_ok(admin, gid, await version(admin, gid), batch)
    maps = [f for f in res["results"][0]["effects"] if f["kind"] == "id_map"]
    await settle(ctx, 3)
    assert await fired(gid) == sum(1 for m in maps if not m["merged"])
