"""El barrido de triggers (F5-16, F5-17; F5-PLAN §1.6 y §3 E5): cursor, profundidad, sin
auto-disparo, tope por hora, interruptor global en caliente y pérdida del acceso."""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.machines.trigger_scan import NewEntity, created_entities
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.db.base import get_engine
from rastro_api.db.models import Case
from rastro_api.main import app
from rastro_api.settings import get_settings
from tests.conftest import AuditReader, Client, MakeClient
from tests.graph_api_helpers import add, post_ok
from tests.machine_run_fixtures import add_member, case_of, drain, graph_dns, tick, wctx
from tests.trigger_fixtures import (
    DNS,
    PHRASE,
    backdate_ops,
    enabled_machine,
    notifications,
    trigger_row,
    trigger_runs,
    trigger_yaml,
)


def utc_today() -> date:
    """Fecha UTC, la misma que usa el servidor para la base jurídica."""
    return datetime.now(UTC).date()


pytest_plugins = ["tests.trigger_fixtures"]

SUB = trigger_yaml("Sub", DNS, "demo.t.dns_sub")
TO_PHRASE = trigger_yaml("A a B", DNS, "demo.t.dns_to_phrase")
TO_DNS = trigger_yaml("B a A", PHRASE, "demo.t.phrase_to_dns", "rastro.Phrase")


def ctx_for(reg: TransformRegistry) -> dict[str, Any]:
    return {**wctx(reg), "machines": app.state.machines}


async def _add_dns(client: Client, gid: str, *values: str) -> None:
    row_version = (await client.get(f"/api/graphs/{gid}/state")).json()["version"]
    await post_ok(client, gid, row_version, add(*values, type_id="rastro.DNSName"))


async def test_entidad_nueva_dispara_como_quien_lo_activo(
    admin: Client, make_user: MakeClient, treg: TransformRegistry, audit_log: AuditReader
) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    ana = await make_user("ana")
    await add_member(admin, gid, "ana", "editor")
    ref = await enabled_machine(ana, gid, TO_PHRASE)
    await tick(ctx)
    assert await trigger_runs(gid) == []  # lo que había antes de activarlo no cuenta
    await _add_dns(admin, gid, "a.ejemplo.com", "b.ejemplo.com")
    await tick(ctx)
    [run] = await trigger_runs(gid)
    assert run.trigger_ref == ref and run.trigger_depth == 1 and run.total == 2
    assert run.transform_id == "demo.t.dns_to_phrase"
    [entry] = await audit_log(action="transform.run")
    assert entry["actor"] == "ana" and entry["details"]["trigger_ref"] == ref
    row = await trigger_row(gid, ref)
    await tick(ctx)  # idempotente: el cursor ya pasó
    assert len(await trigger_runs(gid)) == 1
    assert (await trigger_row(gid, ref)).cursor_seq == row.cursor_seq


async def test_bucle_a_b_a_se_para_en_profundidad_3(admin: Client, treg: TransformRegistry) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    await enabled_machine(admin, gid, TO_PHRASE)
    await enabled_machine(admin, gid, TO_DNS)
    await _add_dns(admin, gid, "a.ejemplo.com")
    for _ in range(8):
        await tick(ctx)
        await drain(ctx)
    runs = await trigger_runs(gid)
    assert [r.trigger_depth for r in runs] == [1, 2, 3]
    assert [r.transform_id for r in runs] == [
        "demo.t.dns_to_phrase", "demo.t.phrase_to_dns", "demo.t.dns_to_phrase",
    ]  # fmt: skip
    assert all(r.status == "done" for r in runs)


async def test_no_se_redispara_sobre_lo_que_crea(admin: Client, treg: TransformRegistry) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    await enabled_machine(admin, gid, SUB)
    await _add_dns(admin, gid, "a.ejemplo.com")
    for _ in range(4):
        await tick(ctx)
        await drain(ctx)
    [run] = await trigger_runs(gid)
    assert run.status == "done" and run.total == 1
    state = (await admin.get(f"/api/graphs/{gid}/state")).json()
    assert "x.a.ejemplo.com" in {e["value"] for e in state["entities"]}


async def test_500_importadas_dan_200_entradas_y_un_aviso(
    admin: Client, treg: TransformRegistry, audit_log: AuditReader
) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    ref = await enabled_machine(admin, gid, SUB)
    await _add_dns(admin, gid, *(f"h{i}.ejemplo.com" for i in range(500)))
    await tick(ctx)
    runs = await trigger_runs(gid)
    assert sum(r.total for r in runs) == 200
    [entry] = await audit_log(action="trigger.throttled")
    assert entry["target"] == ref and entry["details"]["skipped"] == 300
    assert entry["details"]["limit"] == 200
    [notice] = await notifications("trigger_throttled")
    assert notice.payload["graph_id"] == gid and "value" not in str(notice.payload)
    assert notice.payload["case_id"]  # el enlace del aviso lleva al caso (F5 · E8)
    await _add_dns(admin, gid, "otra.ejemplo.com")
    await tick(ctx)
    assert sum(r.total for r in await trigger_runs(gid)) == 200  # sigue el tope de la hora
    assert len(await audit_log(action="trigger.throttled")) == 1  # una vez por hora
    assert len(await notifications("trigger_throttled")) == 1


async def test_tope_por_hora_del_admin(admin: Client, treg: TransformRegistry) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    await enabled_machine(admin, gid, SUB)
    r = await admin.put("/api/admin/machines/settings", json={"triggers_per_graph_hour": 3})
    assert r.status_code == 200
    await _add_dns(admin, gid, *(f"h{i}.ejemplo.com" for i in range(5)))
    await tick(ctx)
    assert sum(r.total for r in await trigger_runs(gid)) == 3


async def test_interruptor_en_caliente(admin: Client, treg: TransformRegistry) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    ref = await enabled_machine(admin, gid, SUB)
    await admin.put("/api/admin/machines/settings", json={"triggers_enabled": False})
    await _add_dns(admin, gid, "vieja.ejemplo.com")
    await backdate_ops(gid, 2)  # hace 2 h: al encender se descarta
    await _add_dns(admin, gid, "nueva.ejemplo.com")
    cursor = (await trigger_row(gid, ref)).cursor_seq
    await tick(ctx)
    await tick(ctx)
    assert await trigger_runs(gid) == []
    assert (await trigger_row(gid, ref)).cursor_seq == cursor  # apagado: el cursor no avanza
    await admin.put("/api/admin/machines/settings", json={"triggers_enabled": True})
    await tick(ctx)
    [run] = await trigger_runs(gid)
    assert run.total == 1  # solo la de la última hora
    [notice] = await notifications("trigger_skipped")
    assert notice.payload["reason"] == "resumed" and notice.payload["skipped_ops"] >= 1


async def test_variable_de_entorno_apaga_sin_reiniciar(
    admin: Client, treg: TransformRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    ref = await enabled_machine(admin, gid, SUB)
    monkeypatch.setattr(get_settings(), "machine_triggers", False)
    got = (await admin.get("/api/admin/machines/settings")).json()
    assert got["env"]["triggers"] is False and got["effective"]["triggers"] is False
    await _add_dns(admin, gid, "a.ejemplo.com")
    cursor = (await trigger_row(gid, ref)).cursor_seq
    await tick(ctx)
    assert await trigger_runs(gid) == []
    assert (await trigger_row(gid, ref)).cursor_seq == cursor
    monkeypatch.setattr(get_settings(), "machine_triggers", True)
    await tick(ctx)
    assert len(await trigger_runs(gid)) == 1


async def test_quien_lo_activo_pierde_la_escritura(
    admin: Client, make_user: MakeClient, treg: TransformRegistry, audit_log: AuditReader
) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    ana = await make_user("ana")
    await add_member(admin, gid, "ana", "editor")
    ref = await enabled_machine(ana, gid, SUB)
    await add_member(admin, gid, "ana", "viewer")
    await _add_dns(admin, gid, "a.ejemplo.com")
    await tick(ctx)
    assert await trigger_runs(gid) == []
    row = await trigger_row(gid, ref)
    assert row.enabled is False and row.disabled_reason == "access_lost"
    [entry] = await audit_log(action="trigger.disabled")
    assert entry["details"]["reason"] == "access_lost" and entry["actor_kind"] == "machine"
    [notice] = await notifications("trigger_disabled")
    assert notice.payload["reason"] == "access_lost" and notice.payload["case_id"]
    [listed] = (await admin.get(f"/api/graphs/{gid}/triggers")).json()
    assert listed["disabled_reason"] == "access_lost"


async def test_cursor_muy_atrasado_salta_con_aviso(admin: Client, treg: TransformRegistry) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    ref = await enabled_machine(admin, gid, SUB)
    await _add_dns(admin, gid, "a.ejemplo.com")
    await backdate_ops(gid, 25)
    await tick(ctx)
    assert await trigger_runs(gid) == []
    row = await trigger_row(gid, ref)
    state = (await admin.get(f"/api/graphs/{gid}/state")).json()
    assert row.cursor_seq == state["version"]
    [notice] = await notifications("trigger_skipped")
    assert notice.payload["reason"] == "lagging"


async def test_sin_base_juridica_no_dispara_y_el_cursor_avanza(
    admin: Client, treg: TransformRegistry
) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    ref = await enabled_machine(admin, gid, SUB)
    async with AsyncSession(get_engine()) as db:
        case_id = uuid.UUID(await case_of(gid))
        await db.execute(
            update(Case).where(Case.id == case_id).values(review_date=utc_today() - timedelta(1))
        )
        await db.commit()
    await _add_dns(admin, gid, "a.ejemplo.com")
    await tick(ctx)
    assert await trigger_runs(gid) == []
    row = await trigger_row(gid, ref)
    assert row.enabled is True
    assert row.cursor_seq == (await admin.get(f"/api/graphs/{gid}/state")).json()["version"]


def test_solo_cuentan_las_altas_no_fundidas() -> None:
    run_id = uuid.uuid4()
    eid, merged = uuid.uuid4(), uuid.uuid4()
    payload = {
        "entities": [
            {"tmp_id": "e0", "_provenance": [{"run_id": str(run_id)}]},
            {"tmp_id": "e1"},
        ]
    }
    effects = [
        {"kind": "entity_upsert", "entity": {}},
        {"kind": "id_map", "tmp_id": "e0", "id": str(eid), "merged": False},
        {"kind": "id_map", "tmp_id": "e1", "id": str(merged), "merged": True},
        {"kind": "id_map", "tmp_id": "e2", "id": "no-es-un-uuid", "merged": False},
    ]
    assert created_entities(7, payload, effects) == [NewEntity(eid, run_id, 7)]
