"""Adversariales F5 · E6: diff entre ejecuciones programadas y marcas `watch_status` (F5-19;
F5.md §5). Caja negra: reloj inyectado, transform cuya salida se cambia entre ejecuciones."""

import json
import uuid
from datetime import datetime
from typing import Any

from tests.conftest import Client, MakeClient
from tests.f5adv_sched_support import (
    Raw,
    ctx_for,
    cycle,
    entity_props,
    mk_hook,
    mk_sched,
    notices,
    runs_of,
    sched_row,
    set_sched,
)
from tests.graph_api_helpers import add, post_ok, state
from tests.machine_run_fixtures import create_machine, graph_dns
from tests.schedule_fixtures import WATCH_MACHINE, Clock, Watch, watch

__all__ = ["watch"]
DNS = "vigilado.ejemplo.com"


class Rig:
    """Una programación horaria con su reloj; `step(*valores)` avanza una hora y la ejecuta."""

    def __init__(self, w: Watch, ana: Client, gid: str, ids: list[str], sched: dict[str, Any]):
        self.w, self.ana, self.gid, self.ids, self.sched = w, ana, gid, ids, sched
        self.sid: str = sched["id"]
        self.clock = Clock(datetime.fromisoformat(sched["next_run_at"]))
        self.ctx = ctx_for(w, self.clock)
        self.first = True

    async def step(self, *values: str) -> Any:
        self.w.set(*values)
        if not self.first:
            self.clock.advance(hours=1)
        self.first = False
        n = len(await runs_of(self.sid))
        await cycle(self.ctx)
        runs = await runs_of(self.sid)
        assert len(runs) == n + 1, "la programación debía lanzar exactamente una ejecución"
        return runs[-1]


async def rig(w: Watch, ana: Client, *inputs: str, **over: Any) -> Rig:
    ref = await create_machine(ana, WATCH_MACHINE)
    gid, ids = await graph_dns(ana, *(inputs or (DNS,)))
    s = await mk_sched(ana, gid, ref, ids[:1] if not inputs else ids, **over)
    return Rig(w, ana, gid, ids, s)


def counts(run: Any) -> tuple[int, int, int]:
    d = run.diff
    return d["new"], d["gone"], d["produced"]


async def test_nuevas_desaparecidas_y_reaparecidas(watch: Watch, make_user: MakeClient) -> None:
    r = await rig(watch, await make_user("ana"))
    r1 = await r.step("192.0.2.1", "192.0.2.2", "192.0.2.3")
    assert r1.diff["baseline"] is True and counts(r1) == (0, 0, 3)
    r2 = await r.step("192.0.2.2", "192.0.2.3", "192.0.2.4")
    assert r2.diff["baseline"] is False and counts(r2) == (1, 1, 3)
    p = {v: await entity_props(r.gid, f"192.0.2.{v}") for v in (1, 2, 3, 4)}
    assert all(x is not None for x in p.values())  # nunca se borra nada
    assert (p[1] or {})["watch_status"] == "gone" and (p[4] or {})["watch_status"] == "new"
    assert "watch_status" not in (p[2] or {}) and "watch_status" not in (p[3] or {})
    # 1 reaparece y 4 desaparece
    r3 = await r.step("192.0.2.1", "192.0.2.2", "192.0.2.3")
    assert counts(r3) == (1, 1, 3)
    assert (await entity_props(r.gid, "192.0.2.1") or {})["watch_status"] == "new"
    assert (await entity_props(r.gid, "192.0.2.4") or {})["watch_status"] == "gone"
    # y una cuarta idéntica: no hay cambios; ninguna marca «gone» sobre algo que sí se produjo
    r4 = await r.step("192.0.2.1", "192.0.2.2", "192.0.2.3")
    assert counts(r4) == (0, 0, 3)
    for v in (1, 2, 3):
        assert (await entity_props(r.gid, f"192.0.2.{v}") or {}).get("watch_status") != "gone"
    assert (await entity_props(r.gid, "192.0.2.4") or {})["watch_status"] == "gone"


async def test_marcas_coinciden_con_los_recuentos_y_llevan_fecha(
    watch: Watch, make_user: MakeClient
) -> None:
    r = await rig(watch, await make_user("ana"))
    await r.step(*[f"192.0.2.{i}" for i in range(1, 11)])
    run = await r.step(*[f"192.0.2.{i}" for i in range(6, 16)])
    assert counts(run) == (5, 5, 10)
    marks: dict[str, list[str]] = {"new": [], "gone": []}
    for i in range(1, 16):
        props = await entity_props(r.gid, f"192.0.2.{i}") or {}
        if props.get("watch_status"):
            marks[props["watch_status"]].append(f"192.0.2.{i}")
            assert datetime.fromisoformat(props["watch_seen_at"])
    assert len(marks["new"]) == 5 and len(marks["gone"]) == 5
    assert set(marks["gone"]).isdisjoint(marks["new"])


async def test_la_primera_ejecucion_no_marca_ni_avisa_ni_envia(
    watch: Watch, make_user: MakeClient, admin: Client
) -> None:
    ana = await make_user("ana")
    async with Raw() as srv:
        hook = await mk_hook(admin, srv.url)
        r = await rig(watch, ana, webhook_id=hook["id"])
        run = await r.step("192.0.2.1", "192.0.2.2")
        assert run.diff["baseline"] is True and run.status == "done"
        assert srv.requests == [] and await notices(ana) == []
    for v in ("192.0.2.1", "192.0.2.2", DNS):
        assert "watch_status" not in (await entity_props(r.gid, v) or {})


async def test_sin_cambios_no_hay_aviso_ni_webhook(
    watch: Watch, make_user: MakeClient, admin: Client
) -> None:
    ana = await make_user("ana")
    async with Raw() as srv:
        hook = await mk_hook(admin, srv.url)
        r = await rig(watch, ana, webhook_id=hook["id"])
        await r.step("192.0.2.1", "192.0.2.2")
        for _ in range(3):
            run = await r.step("192.0.2.2", "192.0.2.1")
            assert counts(run) == (0, 0, 2)
        assert (
            srv.requests == []
            and [n for n in await notices(ana) if n["kind"] == "schedule_diff"] == []
        )


async def test_lo_anadido_a_mano_y_no_producido_nunca_se_marca(
    watch: Watch, make_user: MakeClient
) -> None:
    ana = await make_user("ana")
    r = await rig(watch, ana)
    await r.step("192.0.2.1")
    v = (await state(ana, r.gid))["version"]
    await post_ok(ana, r.gid, v, add("192.0.2.99", "198.51.100.7", type_id="rastro.IPv4Address"))
    run = await r.step("192.0.2.2")
    assert counts(run) == (1, 1, 1)  # solo lo producido cuenta
    for val in ("192.0.2.99", "198.51.100.7"):
        assert "watch_status" not in (await entity_props(r.gid, val) or {})


async def test_la_entrada_no_cuenta_como_producida(watch: Watch, make_user: MakeClient) -> None:
    ana = await make_user("ana")
    r = await rig(watch, ana, DNS, "otro.ejemplo.com")
    await r.step("192.0.2.1")
    run = await r.step("192.0.2.1")
    assert counts(run) == (0, 0, 1)
    for val in (DNS, "otro.ejemplo.com"):
        assert "watch_status" not in (await entity_props(r.gid, val) or {})


async def test_fundida_con_una_existente_cuenta_como_producida(
    watch: Watch, make_user: MakeClient
) -> None:
    ana = await make_user("ana")
    r = await rig(watch, ana)
    await r.step("192.0.2.1")
    v = (await state(ana, r.gid))["version"]
    await post_ok(ana, r.gid, v, add("192.0.2.5", type_id="rastro.IPv4Address"))
    run = await r.step("192.0.2.1", "192.0.2.5")
    assert counts(run) == (1, 0, 2)
    assert (await entity_props(r.gid, "192.0.2.5") or {})["watch_status"] == "new"


async def test_cambiar_la_machine_o_las_entradas_reinicia_la_linea_base(
    watch: Watch, make_user: MakeClient
) -> None:
    ana = await make_user("ana")
    r = await rig(watch, ana, DNS, "otro.ejemplo.com")
    await r.step("192.0.2.1")
    await r.step("192.0.2.1", "192.0.2.2")
    # otra machine distinta (otro nombre) sobre las mismas entradas
    ref2 = await create_machine(ana, WATCH_MACHINE.replace("Vigilancia", "Vigilancia bis"))
    p = await ana.patch(f"/api/schedules/{r.sid}", json={"machine_ref": ref2, "confirm": True})
    assert p.status_code == 200, p.text
    run = await r.step("192.0.2.9")
    assert run.diff["baseline"] is True and counts(run)[:2] == (0, 0)
    # cambiar entradas, otra vez
    p = await ana.patch(f"/api/schedules/{r.sid}", json={"entity_ids": r.ids[:1]})
    assert p.status_code == 200, p.text
    run = await r.step("192.0.2.9", "192.0.2.8")
    assert run.diff["baseline"] is True
    run = await r.step("192.0.2.9")
    assert run.diff["baseline"] is False and counts(run) == (0, 1, 1)


async def test_reordenar_las_entradas_no_reinicia(watch: Watch, make_user: MakeClient) -> None:
    ana = await make_user("ana")
    r = await rig(watch, ana, DNS, "otro.ejemplo.com")
    await r.step("192.0.2.1")
    p = await ana.patch(f"/api/schedules/{r.sid}", json={"entity_ids": r.ids[::-1]})
    assert p.status_code == 200, p.text
    run = await r.step("192.0.2.1", "192.0.2.2")
    assert run.diff["baseline"] is False and counts(run) == (1, 0, 2)


async def test_cambiar_solo_la_hora_o_el_webhook_no_reinicia(
    watch: Watch, make_user: MakeClient
) -> None:
    ana = await make_user("ana")
    r = await rig(watch, ana)
    await r.step("192.0.2.1")
    assert (
        await ana.patch(f"/api/schedules/{r.sid}", json={"cron": "0 */2 * * *"})
    ).status_code == 200
    r.clock.advance(hours=1)
    run = await r.step("192.0.2.1", "192.0.2.2")
    assert run.diff["baseline"] is False and counts(run) == (1, 0, 2)


async def test_lo_borrado_por_el_usuario_no_rompe_el_barrido(
    watch: Watch, make_user: MakeClient
) -> None:
    ana = await make_user("ana")
    r = await rig(watch, ana)
    await r.step("192.0.2.1", "192.0.2.2")
    v = (await state(ana, r.gid))["version"]
    st = await state(ana, r.gid)
    victim = next(e["id"] for e in st["entities"] if e["value"] == "192.0.2.1")
    await post_ok(ana, r.gid, v, {"op_id": str(uuid.uuid4()), "type": "delete",
                                  "payload": {"entity_ids": [victim]}})  # fmt: skip
    run = await r.step("192.0.2.2")  # 1 «desapareció» pero ya no existe en el grafo
    assert run.status == "done" and run.diff is not None
    assert run.diff["gone"] in (0, 1) and run.diff["new"] == 0
    assert (await sched_row(r.sid)).enabled


async def test_una_ejecucion_fallida_no_es_la_base_de_comparacion(
    watch: Watch, make_user: MakeClient
) -> None:
    ana = await make_user("ana")
    r = await rig(watch, ana)
    await r.step("192.0.2.1", "192.0.2.2")
    watch.path.write_text("esto no es json", encoding="utf-8")
    r.clock.advance(hours=1)
    await cycle(r.ctx)
    bad = (await runs_of(r.sid))[-1]
    watch.set("192.0.2.2", "192.0.2.3")
    run3 = await r.step("192.0.2.2", "192.0.2.3")
    if bad.status != "done":  # lo normal: el transform falló y la ejecución acabó en error
        assert counts(run3) == (1, 1, 2)  # se compara con la 1.ª, la última terminada bien
        assert (await entity_props(r.gid, "192.0.2.1") or {})["watch_status"] == "gone"
    assert (await sched_row(r.sid)).enabled


async def test_cada_ejecucion_usa_la_cache_posterior_al_final_de_la_anterior(
    watch: Watch, make_user: MakeClient
) -> None:
    ana = await make_user("ana")
    r = await rig(watch, ana)
    r1 = await r.step("192.0.2.1")
    r2 = await r.step("192.0.2.1", "192.0.2.2")
    r3 = await r.step("192.0.2.1", "192.0.2.2", "192.0.2.3")
    assert r1.cache_not_before is None or r1.cache_not_before <= r1.created_at
    assert r2.cache_not_before == r1.finished_at and r3.cache_not_before == r2.finished_at
    assert counts(r3) == (1, 0, 3)
    detail = (await r.ana.get(f"/api/machine-runs/{r3.id}")).json()
    assert [s["cached"] for s in detail["steps"]] == [0]


async def test_marcas_visibles_por_la_api_del_grafo_y_sin_valores_en_el_aviso(
    watch: Watch, make_user: MakeClient
) -> None:
    ana = await make_user("ana")
    r = await rig(watch, ana)
    await r.step("192.0.2.1")
    await r.step("192.0.2.2")
    st = await state(ana, r.gid)
    by = {e["value"]: e for e in st["entities"]}
    assert by["192.0.2.1"]["properties"]["watch_status"] == "gone"
    assert by["192.0.2.2"]["properties"]["watch_status"] == "new"
    [n] = [x for x in await notices(ana) if x["kind"] == "schedule_diff"]
    assert "192.0.2" not in json.dumps(n) and DNS not in json.dumps(n)
    assert n["payload"]["counts"] == {"new": 1, "gone": 1, "produced": 1}
    assert (await sched_row(r.sid)).last_run_id is not None
    await set_sched(r.sid, enabled=False)
