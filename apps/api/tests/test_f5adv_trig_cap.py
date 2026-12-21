"""Adversarial (ciego): tope de entradas por grafo y hora (F5-17; F5.md §4.1)."""

import pytest

from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.main import app
from tests.conftest import AuditReader, Client
from tests.f5adv_trig_fixtures import (
    add_dns,
    concurrent_sweeps,
    ctx_for,
    fired,
    graph_keys,
    inbox,
    settle,
    sweeps,
)
from tests.machine_run_fixtures import graph_dns, tick
from tests.trigger_fixtures import (
    DNS,
    enabled_machine,
    notifications,
    trigger_runs,
    trigger_yaml,
)

pytest_plugins = ["tests.trigger_fixtures"]

SUB = trigger_yaml("Sub", DNS, "demo.t.dns_sub")
URL = "/api/admin/machines/settings"


async def cap(admin: Client, n: int | None) -> None:
    r = await admin.put(URL, json={"triggers_per_graph_hour": n})
    assert r.status_code == 200, r.text


async def test_tope_1(admin: Client, treg: TransformRegistry, audit_log: AuditReader) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    ref = await enabled_machine(admin, gid, SUB)
    await cap(admin, 1)
    await add_dns(admin, gid, "a.ejemplo.com", "b.ejemplo.com", "c.ejemplo.com")
    await settle(ctx, 3)
    assert await fired(gid) == 1
    [entry] = await audit_log(action="trigger.throttled")
    assert entry["target"] == ref and entry["details"]["limit"] == 1
    assert entry["details"]["skipped"] == 2


async def test_tope_10000_deja_pasar_1500(admin: Client, treg: TransformRegistry) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    await enabled_machine(admin, gid, SUB)
    await cap(admin, 10_000)
    await add_dns(admin, gid, *(f"m{i}.ejemplo.com" for i in range(1500)))
    await sweeps(ctx, 4)
    assert 1000 <= await fired(gid) <= 1500
    assert await notifications("trigger_throttled") == []


async def test_tope_justo_en_el_limite_no_avisa(
    admin: Client, treg: TransformRegistry, audit_log: AuditReader
) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    await enabled_machine(admin, gid, SUB)
    await cap(admin, 4)
    await add_dns(admin, gid, *(f"j{i}.ejemplo.com" for i in range(4)))
    await settle(ctx, 3)
    assert await fired(gid) == 4
    assert await audit_log(action="trigger.throttled") == []
    assert await notifications("trigger_throttled") == []


async def test_un_solo_aviso_y_una_sola_auditoria_por_hora_aunque_se_siga_pasando(
    admin: Client, treg: TransformRegistry, audit_log: AuditReader
) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    await enabled_machine(admin, gid, SUB)
    await cap(admin, 2)
    for i in range(6):
        await add_dns(admin, gid, f"s{i}a.ejemplo.com", f"s{i}b.ejemplo.com")
        await settle(ctx, 2)
    assert await fired(gid) == 2
    assert len(await audit_log(action="trigger.throttled")) == 1
    [notice] = await notifications("trigger_throttled")
    assert notice.payload["case_id"] and notice.payload["graph_id"] == gid
    assert "ejemplo.com" not in str(notice.payload)
    assert len(await inbox(admin, "trigger_throttled")) == 1


async def test_subir_el_tope_en_la_misma_hora_deja_pasar_mas(
    admin: Client, treg: TransformRegistry
) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    await enabled_machine(admin, gid, SUB)
    await cap(admin, 3)
    await add_dns(admin, gid, *(f"u{i}.ejemplo.com" for i in range(6)))
    await settle(ctx, 2)
    assert await fired(gid) == 3
    await cap(admin, 10)
    await add_dns(admin, gid, *(f"w{i}.ejemplo.com" for i in range(10)))
    await settle(ctx, 2)
    assert await fired(gid) == 10  # el contador de la hora llevaba 3


async def test_bajar_el_tope_por_debajo_de_lo_gastado_bloquea(
    admin: Client, treg: TransformRegistry
) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    await enabled_machine(admin, gid, SUB)
    await add_dns(admin, gid, *(f"d{i}.ejemplo.com" for i in range(5)))
    await settle(ctx, 2)
    assert await fired(gid) == 5
    await cap(admin, 2)
    await add_dns(admin, gid, "mas.ejemplo.com")
    await settle(ctx, 2)
    assert await fired(gid) == 5


async def test_el_tope_es_por_grafo(admin: Client, treg: TransformRegistry) -> None:
    ctx = ctx_for(treg)
    g1, _ = await graph_dns(admin, "www.ejemplo.com")
    g2, _ = await graph_dns(admin, "www.otro.com")
    await enabled_machine(admin, g1, SUB)
    await enabled_machine(admin, g2, SUB)
    await cap(admin, 2)
    await add_dns(admin, g1, "a1.ejemplo.com", "a2.ejemplo.com", "a3.ejemplo.com")
    await add_dns(admin, g2, "b1.ejemplo.com", "b2.ejemplo.com", "b3.ejemplo.com")
    await settle(ctx, 3)
    assert await fired(g1) == 2 and await fired(g2) == 2


async def test_barridos_concurrentes_no_superan_el_tope(
    admin: Client, treg: TransformRegistry
) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    await enabled_machine(admin, gid, SUB)
    await cap(admin, 10)
    await add_dns(admin, gid, *(f"c{i}.ejemplo.com" for i in range(100)))
    await concurrent_sweeps(ctx, 8)
    await concurrent_sweeps(ctx, 8)
    assert await fired(gid) == 10  # ni de más por la carrera ni de menos
    assert len(await notifications("trigger_throttled")) == 1


async def test_barridos_concurrentes_no_disparan_dos_veces_lo_mismo(
    admin: Client, treg: TransformRegistry
) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    await enabled_machine(admin, gid, SUB)
    await add_dns(admin, gid, *(f"e{i}.ejemplo.com" for i in range(30)))
    await concurrent_sweeps(ctx, 8)
    await settle(ctx, 2)
    assert await fired(gid) == 30
    assert len(await trigger_runs(gid)) == 1


async def test_cambio_de_hora_reinicia_el_contador(
    admin: Client, treg: TransformRegistry, audit_log: AuditReader
) -> None:
    """Se simula el cambio de hora UTC borrando las claves de Redis del grafo."""
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    await enabled_machine(admin, gid, SUB)
    await cap(admin, 2)
    await add_dns(admin, gid, "h1.ejemplo.com", "h2.ejemplo.com", "h3.ejemplo.com")
    await settle(ctx, 2)
    keys = await graph_keys(gid)
    if not keys:
        pytest.skip("el contador no lleva el id del grafo en su clave: no se puede simular")
    await app.state.arq.delete(*keys)
    await add_dns(admin, gid, "h4.ejemplo.com", "h5.ejemplo.com", "h6.ejemplo.com")
    await tick(ctx)
    assert await fired(gid) == 4
    assert len(await audit_log(action="trigger.throttled")) == 2  # una por cada hora
