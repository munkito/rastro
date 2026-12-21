"""Pasos de una ejecución de machine contra la BD (F5-08, F5-09, F5-13): partir en varias
ejecuciones, `parallel`, `select` con bookmark, «sin entradas aplicables», `delete_unselected`
que solo borra lo creado por la propia ejecución, y los topes."""

from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.machines import steps_run
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.db.base import get_engine
from rastro_api.db.graph_models import GraphOp
from rastro_api.db.notification_models import Notification
from tests.conftest import Client
from tests.graph_api_helpers import add, new_graph, post_ok, state
from tests.machine_run_fixtures import (
    create_machine,
    drain,
    get_run,
    graph_dns,
    launch,
    launched,
    wctx,
)

pytest_plugins = ["tests.machine_run_fixtures"]


def machine(*steps: str, extra: str = "") -> str:
    body = "".join(f"  - {s}\n" for s in steps)
    return f"display_name: Pasos\ninput: rastro.DNSName\n{extra}steps:\n{body}"


def by_value(st: dict[str, Any], type_id: str) -> dict[str, dict[str, Any]]:
    return {e["value"]: e for e in st["entities"] if e["type_id"] == type_id}


async def test_mas_entradas_que_max_inputs_se_parten(
    admin: Client, reg: TransformRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Como 1.001 entradas con el tope de 1.000: dos ejecuciones hijas en el mismo paso."""
    monkeypatch.setattr(steps_run, "MAX_INPUTS", 2)
    ctx = wctx(reg)
    _, run = await launched(admin, machine("run: demo.x.dns_to_ip"), "a.com", "b.com", "c.com")
    await drain(ctx)
    got = await get_run(admin, run["id"])
    assert got["status"] == "done" and got["jobs"] == 3
    [step] = got["steps"]
    assert len(step["transform_run_ids"]) == 2 and step["inputs"] == 3
    sizes = sorted(
        [(await admin.get(f"/api/runs/{t}")).json()["total"] for t in step["transform_run_ids"]]
    )
    assert sizes == [1, 2]


async def test_parallel_une_las_ramas_y_select_vuelve_atras(
    admin: Client, reg: TransformRegistry
) -> None:
    ctx = wctx(reg)
    yaml = machine(
        "parallel: [{run: demo.x.dns_to_ip}, {run: demo.x.any}]",
        "bookmark: green",
        "select: {type: rastro.DNSName}",
        "bookmark: blue",
        "select: {bookmark: green}",
        "filter: {where: \"value == '192.0.2.2'\"}",
    )
    gid, run = await launched(admin, yaml)
    await drain(ctx)
    got = await get_run(admin, run["id"])
    assert got["status"] == "done", got
    par = [s for s in got["steps"] if s["kind"] == "parallel"]
    assert [s["path"] for s in par] == ["0.0", "0.1"] and all(s["status"] == "done" for s in par)
    marks = {
        v: e["bookmark"] for v, e in by_value(await state(admin, gid), "rastro.IPv4Address").items()
    }
    assert marks == {"192.0.2.1": "green", "192.0.2.2": "green"}
    dns = by_value(await state(admin, gid), "rastro.DNSName")
    assert dns["www.ejemplo.com"]["bookmark"] == "blue"
    last = got["steps"][-1]
    assert (last["kind"], last["inputs"], last["outputs"]) == ("filter", 2, 1)
    ents = (await admin.get(f"/api/machine-runs/{run['id']}/entities")).json()
    working = [e for e in ents if e["working"]]
    assert len(working) == 1 and sum(e["created"] for e in ents) == 2


async def test_sin_entradas_aplicables(admin: Client, reg: TransformRegistry) -> None:
    ctx = wctx(reg)
    yaml = machine("filter: {where: \"value == 'nada'\"}", "run: demo.x.dns_to_ip")
    _, run = await launched(admin, yaml)
    await drain(ctx)
    got = await get_run(admin, run["id"])
    assert got["status"] == "done" and got["jobs"] == 0
    assert got["steps"][-1]["note"] == "sin entradas aplicables"
    assert got["steps"][-1]["transform_run_ids"] == []


async def test_delete_unselected_solo_borra_lo_creado(
    admin: Client, reg: TransformRegistry
) -> None:
    """F5-09: ni la entrada, ni una entidad del usuario con la que se fundió un resultado."""
    ctx = wctx(reg)
    yaml = machine(
        "run: demo.x.dns_to_ip\n    settings: {n: 3}",
        "filter: {where: \"value == '192.0.2.1'\"}",
        "delete_unselected: true",
    )
    ref = await create_machine(admin, yaml)
    gid, ids = await graph_dns(admin, "www.ejemplo.com")
    await post_ok(admin, gid, 1, add("192.0.2.2", type_id="rastro.IPv4Address"))  # del usuario
    run = (await launch(admin, gid, ref, ids)).json()
    await drain(ctx)
    got = await get_run(admin, run["id"])
    assert got["status"] == "done", got
    ips = by_value(await state(admin, gid), "rastro.IPv4Address")
    assert sorted(ips) == ["192.0.2.1", "192.0.2.2"]  # se borró solo 192.0.2.3
    assert "www.ejemplo.com" in by_value(await state(admin, gid), "rastro.DNSName")
    step = got["steps"][-1]
    assert step["kind"] == "delete_unselected" and step["outputs"] == 1
    assert step["op_seq_from"] == step["op_seq_to"] is not None
    async with AsyncSession(get_engine()) as db:
        op = await db.scalar(select(GraphOp).where(GraphOp.seq == step["op_seq_from"]))
    assert op is not None and op.type == "delete" and op.author_kind == "machine"
    assert op.author == f"machine:{ref}" and len(op.payload["entity_ids"]) == 1


async def test_delete_unselected_sin_nada_que_borrar(admin: Client, reg: TransformRegistry) -> None:
    ctx = wctx(reg)
    _, run = await launched(admin, machine("run: demo.x.dns_to_ip", "delete_unselected: true"))
    await drain(ctx)
    step = (await get_run(admin, run["id"]))["steps"][-1]
    assert step["note"] == "nada que borrar" and step["op_seq_from"] is None


PERSONAL = """\
display_name: Datos personales
input: rastro.Domain
steps:
  - run: demo.x.personal
"""


async def _domain_run(admin: Client, **kw: Any) -> dict[str, Any]:
    ref = await create_machine(admin, PERSONAL)
    _, gid = await new_graph(admin)
    res = await post_ok(admin, gid, 0, add("ejemplo.com"))
    ids = [f["id"] for f in res["results"][0]["effects"] if f["kind"] == "id_map"]
    r = await launch(admin, gid, ref, ids, **kw)
    assert r.status_code == 202, r.text
    body: dict[str, Any] = r.json()
    return body


async def test_confirmacion_implicita(admin: Client, reg: TransformRegistry) -> None:
    """F5-11: antes de un paso con datos personales, una pregunta generada."""
    ctx = wctx(reg)
    run = await _domain_run(admin)
    await drain(ctx)
    got = await get_run(admin, run["id"])
    assert got["status"] == "waiting_user" and got["steps"] == [] and got["jobs"] == 0
    prompt = got["prompt"]
    assert prompt["implicit"] is True and prompt["reasons"] == ["personal_data"]
    async with AsyncSession(get_engine()) as db:
        kinds = (await db.scalars(select(Notification.kind))).all()
    assert list(kinds) == ["prompt_pending"]
    r = await admin.post(
        f"/api/machine-runs/{run['id']}/answer",
        json={"prompt_id": prompt["prompt_id"], "answer": "continue"},
    )
    assert r.status_code == 202
    await drain(ctx)
    got = await get_run(admin, run["id"])
    assert got["status"] == "done" and got["jobs"] == 1


async def test_confirmado_al_lanzar_no_pregunta(admin: Client, reg: TransformRegistry) -> None:
    ctx = wctx(reg)
    run = await _domain_run(admin, confirm=True)
    assert run["confirmed"] is True
    await drain(ctx)
    assert (await get_run(admin, run["id"]))["status"] == "done"
