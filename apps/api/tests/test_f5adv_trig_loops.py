"""Adversarial (ciego): bucles y profundidad de los triggers (F5-17, F5-PLAN §1.6)."""

from rastro_api.core.transforms.registry import TransformRegistry
from tests.conftest import Client
from tests.f5adv_trig_fixtures import add_dns, ctx_for, delete_ids, fired, settle, version
from tests.graph_api_helpers import op, post_ok
from tests.machine_run_fixtures import graph_dns
from tests.trigger_fixtures import (
    DNS,
    PHRASE,
    enabled_machine,
    trigger_runs,
    trigger_yaml,
)

pytest_plugins = ["tests.trigger_fixtures"]

SUB = trigger_yaml("Sub", DNS, "demo.t.dns_sub")
SUB2 = trigger_yaml("Sub dos", DNS, "demo.t.dns_sub")
M1 = trigger_yaml("Uno", DNS, "demo.t.dns_to_phrase")
M2 = trigger_yaml("Dos", PHRASE, "demo.t.phrase_to_dns", "rastro.Phrase")
M3 = trigger_yaml("Tres", DNS, "demo.t.dns_to_phrase")


async def values(admin: Client, gid: str) -> set[str]:
    state = (await admin.get(f"/api/graphs/{gid}/state")).json()
    return {e["value"] for e in state["entities"]}


async def test_bucle_de_tres_machines_se_para_en_3(admin: Client, treg: TransformRegistry) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    for y in (M1, M2, M3):
        await enabled_machine(admin, gid, y)
    await add_dns(admin, gid, "a.ejemplo.com")
    await settle(ctx, 10)
    runs = await trigger_runs(gid)
    assert runs and max(r.trigger_depth for r in runs) == 3
    assert all(1 <= r.trigger_depth <= 3 for r in runs)
    n = len(runs)
    await settle(ctx, 4)  # estable: nada más dispara
    assert len(await trigger_runs(gid)) == n
    vals = await values(admin, gid)
    assert len({v for v in vals if v.endswith(".bucle.example") and not v.startswith("frase")}) <= 1
    assert len({v for v in vals if v.startswith("frase ")}) <= 2


async def test_dos_machines_iguales_no_superan_profundidad_3(
    admin: Client, treg: TransformRegistry
) -> None:
    """SUB y SUB2 no se auto-disparan, pero sí se disparan entre sí: x.d → x.x.d → x.x.x.d."""
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    await enabled_machine(admin, gid, SUB)
    await enabled_machine(admin, gid, SUB2)
    await add_dns(admin, gid, "d.ejemplo.com")
    await settle(ctx, 12)
    runs = await trigger_runs(gid)
    assert runs and all(r.trigger_depth <= 3 for r in runs)
    vals = await values(admin, gid)
    assert (
        max(len(v.removesuffix("d.ejemplo.com")) // 2 for v in vals if v.endswith("d.ejemplo.com"))
        <= 3
    )


async def test_fundida_con_existente_no_cuenta_como_nueva(
    admin: Client, treg: TransformRegistry
) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    await add_dns(admin, gid, "x.a.ejemplo.com")  # ya existe lo que producirá el trigger
    await enabled_machine(admin, gid, SUB)
    await add_dns(admin, gid, "a.ejemplo.com")
    await settle(ctx, 6)
    runs = await trigger_runs(gid)
    assert len(runs) == 1 and runs[0].total == 1  # solo `a`; `x.a` se fundió: no es nueva


async def test_usuario_repite_valor_creado_por_trigger_no_dispara(
    admin: Client, treg: TransformRegistry
) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    await enabled_machine(admin, gid, SUB)
    await enabled_machine(admin, gid, SUB2)
    await add_dns(admin, gid, "d.ejemplo.com")
    await settle(ctx, 12)
    n = len(await trigger_runs(gid))
    await add_dns(admin, gid, "x.x.x.d.ejemplo.com", "x.d.ejemplo.com")  # se funden: no son nuevas
    await settle(ctx, 6)
    assert len(await trigger_runs(gid)) == n  # tampoco «reinicia» la profundidad a 0


async def test_borrar_y_recrear_a_mano_es_profundidad_0(
    admin: Client, treg: TransformRegistry
) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    await enabled_machine(admin, gid, SUB)
    await enabled_machine(admin, gid, SUB2)
    ids = await add_dns(admin, gid, "d.ejemplo.com")
    await settle(ctx, 12)
    before = len(await trigger_runs(gid))
    state = (await admin.get(f"/api/graphs/{gid}/state")).json()
    deep = next(e["id"] for e in state["entities"] if e["value"] == "x.x.x.d.ejemplo.com")
    await delete_ids(admin, gid, [deep])
    await add_dns(admin, gid, "x.x.x.d.ejemplo.com")  # ahora la crea una persona: profundidad 0
    await settle(ctx, 3)
    new = (await trigger_runs(gid))[before:]
    assert new and min(r.trigger_depth for r in new) == 1
    assert ids


async def test_restaurar_no_dispara(admin: Client, treg: TransformRegistry) -> None:
    """Solo `add_entities` crea entidades nuevas: deshacer un borrado (`restore`) no dispara."""
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    await enabled_machine(admin, gid, SUB)
    ids = await add_dns(admin, gid, "r.ejemplo.com")
    await settle(ctx, 4)
    n = await fired(gid)
    effects = await delete_ids(admin, gid, list(ids.values()))
    before = [e["before"] for e in effects if e["kind"] == "entity_delete"]
    await post_ok(
        admin, gid, await version(admin, gid), op("restore", {"entities": before, "links": []})
    )
    await settle(ctx, 4)
    assert await fired(gid) == n
