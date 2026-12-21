"""Adversarial (ciego): ajustes de máquinas del admin e interruptor (F5.md §4.1, F5-17)."""

from typing import Any

import pytest

from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.settings import get_settings
from tests.conftest import AuditReader, Client, MakeClient
from tests.f5adv_trig_fixtures import add_dns, ctx_for, fired, inbox, settle
from tests.machine_run_fixtures import graph_dns, tick
from tests.trigger_fixtures import (
    DNS,
    backdate_ops,
    enabled_machine,
    notifications,
    trigger_row,
    trigger_runs,
    trigger_yaml,
)

pytest_plugins = ["tests.trigger_fixtures"]

SUB = trigger_yaml("Sub", DNS, "demo.t.dns_sub")
URL = "/api/admin/machines/settings"


async def put(client: Client, **body: Any) -> Any:
    return await client.put(URL, json=body)


@pytest.mark.parametrize("bad", [0, -1, 10_001, 10**9, "", 5.5, [], {}, [5]])
async def test_tope_invalido_da_422_y_no_cambia_nada(admin: Client, bad: Any) -> None:
    before = (await admin.get(URL)).json()
    assert (await put(admin, triggers_per_graph_hour=bad)).status_code == 422
    assert (await admin.get(URL)).json() == before


@pytest.mark.parametrize("bad", [None, [], {}, 2.5])
async def test_interruptor_no_booleano_da_422(admin: Client, bad: Any) -> None:
    assert (await put(admin, triggers_enabled=bad)).status_code == 422
    assert (await put(admin, schedules_enabled=bad)).status_code == 422
    assert (await admin.get(URL)).json()["triggers_enabled"] is True


@pytest.mark.parametrize("ok", [1, 10_000])
async def test_tope_en_los_limites(admin: Client, ok: int) -> None:
    r = await put(admin, triggers_per_graph_hour=ok)
    assert r.status_code == 200 and r.json()["effective"]["triggers_per_graph_hour"] == ok


async def test_solo_admin(admin: Client, make_user: MakeClient, anon: Client) -> None:
    for role in ("analyst", "viewer", "auditor"):
        c = await make_user(f"u-{role}", role=role)
        assert (await c.get(URL)).status_code == 403
        assert (await put(c, triggers_enabled=False)).status_code == 403
    assert (await anon.get(URL)).status_code == 401
    assert (await put(anon, triggers_enabled=False)).status_code == 401
    assert (await admin.get(URL)).json()["triggers_enabled"] is True


async def test_cuerpo_vacio_y_campos_ajenos(admin: Client, audit_log: AuditReader) -> None:
    for body in (
        {"effective": {}},
        {"env": {}},
        {"updated_by": "x"},
        {"triggers_enabled": True, "x": 1},
    ):
        assert (await admin.put(URL, json=body)).status_code == 422
    assert (await admin.put(URL, content=b"no json")).status_code == 422
    assert (await admin.get(URL)).json()["updated_by"] in (None, "root")
    assert await audit_log(action="machine.settings_changed") == []  # nada válido: nada auditado


@pytest.mark.parametrize("body", [{}, {"triggers_enabled": True}])
async def test_put_sin_cambios_no_audita_ni_marca_autor(
    admin: Client, audit_log: AuditReader, body: dict[str, Any]
) -> None:
    assert (await admin.put(URL, json=body)).status_code == 200
    assert await audit_log(action="machine.settings_changed") == []
    assert (await admin.get(URL)).json()["updated_by"] is None


async def test_cada_cambio_se_audita_una_vez_con_antes_y_despues(
    admin: Client, audit_log: AuditReader
) -> None:
    for i in range(10):
        await put(admin, triggers_enabled=bool(i % 2))
    entries = await audit_log(action="machine.settings_changed")
    assert len(entries) == 10  # cada una de las 10 peticiones cambia el valor (parte de True)
    assert all(set(e["details"]["changes"]) == {"triggers_enabled"} for e in entries)
    pairs = [tuple(e["details"]["changes"]["triggers_enabled"]) for e in entries]
    assert all(a != b for a, b in pairs)


async def test_varios_campos_en_una_entrada(admin: Client, audit_log: AuditReader) -> None:
    await put(admin, triggers_enabled=False, schedules_enabled=False, triggers_per_graph_hour=7)
    [e] = await audit_log(action="machine.settings_changed")
    ch = e["details"]["changes"]
    assert ch["triggers_enabled"] == [True, False] and ch["schedules_enabled"] == [True, False]
    assert ch["triggers_per_graph_hour"] == [None, 7]
    assert e["actor"] == "root"
    got = (await admin.get(URL)).json()
    assert got["updated_by"] == "root" and got["updated_at"]


async def test_variable_manda_sobre_interruptor_en_los_dos_sentidos(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "machine_triggers", False)
    await put(admin, triggers_enabled=True)  # el admin lo enciende, la variable lo apaga
    got = (await admin.get(URL)).json()
    assert got["triggers_enabled"] is True and got["effective"]["triggers"] is False
    monkeypatch.setattr(s, "machine_triggers", True)
    await put(admin, triggers_enabled=False)
    got = (await admin.get(URL)).json()
    assert got["effective"]["triggers"] is False and got["env"]["triggers"] is True


async def test_tope_del_admin_manda_sobre_el_de_la_variable(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "trigger_max_per_hour", 5)
    got = (await admin.get(URL)).json()
    assert got["env"]["triggers_per_graph_hour"] == 5
    assert got["effective"]["triggers_per_graph_hour"] == 5
    got = (await put(admin, triggers_per_graph_hour=3)).json()
    assert got["effective"]["triggers_per_graph_hour"] == 3
    got = (await put(admin, triggers_per_graph_hour=None)).json()
    assert got["effective"]["triggers_per_graph_hour"] == 5


async def test_interruptor_apagado_y_encendido_muchas_veces_en_una_hora(
    admin: Client, treg: TransformRegistry
) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    await enabled_machine(admin, gid, SUB)
    for i in range(10):
        await put(admin, triggers_enabled=False)
        await add_dns(admin, gid, f"t{i}.ejemplo.com")
        await tick(ctx)
        await put(admin, triggers_enabled=True)
        await tick(ctx)
    await settle(ctx, 3)
    assert sum(r.total for r in await trigger_runs(gid)) >= 10  # cada una dispara una vez
    assert await fired(gid) == 10 + 0 * 1  # sin duplicar ni perder
    for n in await notifications("trigger_skipped"):
        assert n.payload.get("skipped_ops", 0) == 0  # nada pasaba de una hora
        assert "ejemplo" not in str(n.payload)


async def test_reanudar_descarta_lo_viejo_una_sola_vez(
    admin: Client, treg: TransformRegistry
) -> None:
    ctx = ctx_for(treg)
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    ref = await enabled_machine(admin, gid, SUB)
    await put(admin, triggers_enabled=False)
    await add_dns(admin, gid, "v1.ejemplo.com", "v2.ejemplo.com")
    await backdate_ops(gid, 3)
    await put(admin, triggers_enabled=True)
    await tick(ctx)
    await put(admin, triggers_enabled=False)
    await put(admin, triggers_enabled=True)
    await settle(ctx, 3)
    assert await trigger_runs(gid) == []
    skipped = [n for n in await notifications("trigger_skipped") if n.payload["skipped_ops"] > 0]
    assert len(skipped) == 1 and skipped[0].payload["case_id"]
    assert skipped[0].payload["machine_ref"] == ref
    assert len(await inbox(admin, "trigger_skipped")) == 1


async def test_desactivar_trigger_con_interruptor_apagado_se_guarda(
    admin: Client, treg: TransformRegistry
) -> None:
    gid, _ = await graph_dns(admin, "www.ejemplo.com")
    ref = await enabled_machine(admin, gid, SUB)
    await put(admin, triggers_enabled=False)
    r = await admin.put(f"/api/graphs/{gid}/triggers/{ref}", json={"enabled": False})
    assert r.status_code == 200 and r.json()["enabled"] is False
    assert (await trigger_row(gid, ref)).enabled is False


@pytest.mark.parametrize(
    "body",
    [{"triggers_enabled": "off"}, {"triggers_enabled": 0}, {"triggers_per_graph_hour": "5"}],
)
async def test_ajustes_con_tipos_flojos_dan_422(admin: Client, body: dict[str, object]) -> None:
    r = await admin.put("/api/admin/machines/settings", json=body)
    assert r.status_code == 422, r.text
