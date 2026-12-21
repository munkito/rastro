"""API de ejecuciones de machines (F5-07, F5-10, F5-11; docs/api/F5.md §2): lanzar con sus
errores, consultar, controlar y una machine de prueba de punta a punta con pausa, reanudar,
pregunta y cancelación."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.db.base import get_engine
from rastro_api.db.models import Case
from rastro_api.main import app
from tests.conftest import AuditReader, Client, MakeClient
from tests.graph_api_helpers import add, post_ok, state
from tests.machine_run_fixtures import (
    FLOW,
    ONE_RUN,
    add_member,
    case_of,
    create_machine,
    db_run,
    drain,
    get_run,
    graph_dns,
    launch,
    launched,
    take_jobs,
    wctx,
)

pytest_plugins = ["tests.machine_run_fixtures"]

DISCLAIMER = """\
display_name: Con disclaimer
input: rastro.Domain
steps:
  - run: demo.x.disclaimer
"""


async def post(client: Client, run_id: str, what: str, **body: Any) -> Any:
    return await client.post(f"/api/machine-runs/{run_id}/{what}", json=body or None)


# --- lanzar ------------------------------------------------------------------------------------


async def test_lanzar_congela_apunta_y_audita(
    admin: Client, reg: TransformRegistry, audit_log: AuditReader
) -> None:
    ref = await create_machine(admin, ONE_RUN)
    gid, ids = await graph_dns(admin, "www.ejemplo.com")
    r = await launch(admin, gid, ref, ids)
    assert r.status_code == 202, r.text
    run = r.json()
    assert run["status"] == "queued" and run["machine_ref"] == ref and run["origin"] == "manual"
    assert run["steps_total"] == 1 and run["steps"] == [] and run["entities"] == 1
    assert len(run["definition_sha256"]) == 64 and run["created_by"]["username"] == "root"
    assert await app.state.arq.exists(f"arq:job:mr:{run['id']}:0")
    [entry] = await audit_log(action="machine.run")
    assert entry["target"] == ref and entry["details"]["origin"] == "manual"
    assert entry["details"]["input_entity_ids"] == ids
    assert entry["details"]["definition_sha256"] == run["definition_sha256"]
    ents = (await admin.get(f"/api/machine-runs/{run['id']}/entities")).json()
    assert ents == [{"entity_id": ids[0], "step_seq": 0, "created": False, "working": True}]
    listed = (await admin.get(f"/api/graphs/{gid}/machine-runs")).json()
    assert [x["id"] for x in listed] == [run["id"]] and "steps" not in listed[0]
    assert (await admin.get(f"/api/graphs/{gid}/machine-runs?status=done")).json() == []
    assert (await admin.get(f"/api/graphs/{gid}/machine-runs?status=x")).status_code == 422


async def test_editar_la_machine_no_cambia_la_ejecucion(
    admin: Client, reg: TransformRegistry
) -> None:
    ref = await create_machine(admin, ONE_RUN)
    gid, ids = await graph_dns(admin, "www.ejemplo.com")
    run = (await launch(admin, gid, ref, ids)).json()
    detail = (await admin.get(f"/api/machines/{ref}")).json()
    new = ONE_RUN + "  - bookmark: red\n"
    r = await admin.put(f"/api/machines/{ref}", json={"yaml": new, "version": detail["version"]})
    assert r.status_code == 200, r.text
    assert (await get_run(admin, run["id"]))["steps_total"] == 1


async def test_errores_de_lanzar(admin: Client, reg: TransformRegistry) -> None:
    ref = await create_machine(admin, ONE_RUN)
    gid, ids = await graph_dns(admin, "www.ejemplo.com")
    other_gid, other_ids = await graph_dns(admin, "otra.ejemplo.com")
    res = await post_ok(admin, gid, 1, add("192.0.2.9", type_id="rastro.IPv4Address"))
    ip = [f["id"] for f in res["results"][0]["effects"] if f["kind"] == "id_map"]
    cases = [
        (ref.replace(ref[-4:], "0000"), ids, 404, "not_found"),
        ("demo.no_existe", ids, 404, "not_found"),
        (ref, ["no-uuid"], 422, "invalid_entity_id"),
        (ref, [], 422, "invalid_entity_count"),
        (ref, [str(uuid.uuid4()) for _ in range(1001)], 422, "invalid_entity_count"),
        (ref, other_ids, 422, "entity_not_found"),
        (ref, ip, 422, "not_applicable"),
    ]
    for machine_ref, entity_ids, status, code in cases:
        r = await launch(admin, gid, machine_ref, entity_ids)
        assert (r.status_code, r.json()["detail"]) == (status, code), (machine_ref, r.text)
    assert (await launch(admin, str(uuid.uuid4()), ref, ids)).status_code == 404
    assert (await launch(admin, other_gid, ref, other_ids)).status_code == 202


async def test_una_activa_por_grafo_y_usuario(
    admin: Client, make_user: MakeClient, reg: TransformRegistry
) -> None:
    ref = await create_machine(admin, ONE_RUN)
    gid, ids = await graph_dns(admin, "www.ejemplo.com")
    first = (await launch(admin, gid, ref, ids)).json()
    again = await launch(admin, gid, ref, ids)
    assert again.status_code == 409 and again.json()["detail"] == "machine_run_active"
    assert again.json()["run_id"] == first["id"]
    assert (await post(admin, first["id"], "cancel")).status_code == 202
    assert (await launch(admin, gid, ref, ids)).status_code == 202


async def test_no_disponible(admin: Client, reg: TransformRegistry) -> None:
    ref = await create_machine(admin, ONE_RUN)
    gid, ids = await graph_dns(admin, "www.ejemplo.com")
    r = await admin.put("/api/admin/transforms/demo.x.dns_to_ip", json={"enabled": False})
    assert r.status_code == 200, r.text
    r = await launch(admin, gid, ref, ids)
    assert r.status_code == 409 and r.json()["detail"] == "machine_unavailable"
    assert r.json()["unavailable"] == [
        {"transform": "demo.x.dns_to_ip", "code": "disabled_transform"}
    ]


async def test_disclaimer_se_acepta_al_lanzar(
    admin: Client, reg: TransformRegistry, audit_log: AuditReader
) -> None:
    ref = await create_machine(admin, DISCLAIMER)
    gid, _ids = await graph_dns(admin, "x")
    res = await post_ok(admin, gid, 1, add("ejemplo.com"))
    dom = [f["id"] for f in res["results"][0]["effects"] if f["kind"] == "id_map"]
    r = await launch(admin, gid, ref, dom)
    assert r.status_code == 428 and r.json()["detail"] == "disclaimer_required"
    assert r.json()["disclaimers"] == [
        {"transform": "demo.x.disclaimer", "text": "Acepto las condiciones de la fuente"}
    ]
    assert (await launch(admin, gid, ref, dom, disclaimers_accepted=True)).status_code == 202
    [entry] = await audit_log(action="transform.disclaimer_accepted")
    assert entry["target"] == "demo.x.disclaimer"


async def test_permisos_y_base_juridica_al_lanzar(
    admin: Client, make_user: MakeClient, reg: TransformRegistry
) -> None:
    ref = await create_machine(admin, ONE_RUN)
    viewer = await make_user("vic", "analyst")
    gid, ids = await graph_dns(admin, "www.ejemplo.com")
    cid = await case_of(gid)
    await add_member(admin, gid, "vic", "viewer")
    r = await launch(viewer, gid, ref, ids)
    assert r.status_code == 403 and r.json()["detail"] == "forbidden"
    stranger = await make_user("sam")
    assert (await launch(stranger, gid, ref, ids)).status_code == 404
    async with AsyncSession(get_engine()) as db:
        await db.execute(
            update(Case)
            .where(Case.id == uuid.UUID(cid))
            .values(review_date=datetime.now(UTC).date() - timedelta(days=1))
        )
        await db.commit()
    r = await launch(admin, gid, ref, ids)
    assert r.status_code == 403 and r.json()["detail"] == "legal_basis_required"


# --- controles -------------------------------------------------------------------------------


async def test_controles_exigen_escritura_y_estado(
    admin: Client, make_user: MakeClient, reg: TransformRegistry
) -> None:
    gid, run = await launched(admin, ONE_RUN)
    viewer = await make_user("vic")
    await add_member(admin, gid, "vic", "viewer")
    assert (await viewer.get(f"/api/machine-runs/{run['id']}")).status_code == 200
    for what in ("pause", "resume", "cancel"):
        r = await post(viewer, run["id"], what)
        assert r.status_code == 403, what
    r = await post(viewer, run["id"], "answer", prompt_id="1.0", answer="continue")
    assert r.status_code == 403
    stranger = await make_user("sam")
    assert (await stranger.get(f"/api/machine-runs/{run['id']}")).status_code == 404
    assert (await post(stranger, run["id"], "cancel")).status_code == 404
    assert (await admin.get("/api/machine-runs/no-uuid")).status_code == 404
    r = await post(admin, run["id"], "resume")
    assert r.status_code == 409 and r.json()["detail"] == "invalid_state"
    r = await post(admin, run["id"], "answer", prompt_id="1.0", answer="continue")
    assert r.status_code == 409 and r.json()["detail"] == "invalid_state"
    r = await post(admin, run["id"], "answer", prompt_id="1.0", answer="quizá")
    assert r.status_code == 422
    assert (await post(admin, run["id"], "cancel")).status_code == 202
    r = await post(admin, run["id"], "cancel")
    assert r.status_code == 409 and r.json()["detail"] == "invalid_state"
    r = await post(admin, run["id"], "pause")
    assert r.status_code == 409


async def test_de_punta_a_punta_con_pausa_pregunta_y_reanudar(
    admin: Client, reg: TransformRegistry, audit_log: AuditReader
) -> None:
    ctx = wctx(reg)
    gid, run = await launched(admin, FLOW)
    rid = run["id"]
    assert run["steps_total"] == 6
    await drain(ctx, only="advance_machine")  # empieza el paso 1 y encola sus jobs
    got = await get_run(admin, rid)
    assert got["status"] == "running" and got["step_seq"] == 1 and got["jobs"] == 1
    [step] = got["steps"]
    assert (step["kind"], step["status"], step["inputs"]) == ("run", "running", 1)
    # pausa mientras termina el hijo: el paso acaba, el siguiente no empieza
    r = await post(admin, rid, "pause")
    assert r.status_code == 202 and r.json()["pause_requested"] is True
    await drain(ctx)
    got = await get_run(admin, rid)
    assert got["status"] == "paused" and got["step_index"] == 1 and not got["pause_requested"]
    assert got["steps"][0]["status"] == "done" and got["steps"][0]["outputs"] == 3
    assert (await post(admin, rid, "pause")).status_code == 409
    r = await post(admin, rid, "resume")
    assert r.status_code == 202 and r.json()["status"] == "running"
    await drain(ctx)  # filter → bookmark → prompt_user
    got = await get_run(admin, rid)
    assert got["status"] == "waiting_user" and got["step_index"] == 3
    prompt = got["prompt"]
    assert prompt["text"] == "¿Seguir?" and prompt["implicit"] is False
    # F15: el paso siguiente sale de la definición congelada de la ejecución
    frozen = (await db_run(rid)).definition["steps"]
    assert prompt["next_step"] == {"index": 4, "step": frozen[4]}
    assert [s["kind"] for s in got["steps"]] == ["run", "filter", "bookmark", "prompt_user"]
    st = await state(admin, gid)
    marks = {
        e["value"]: e["bookmark"] for e in st["entities"] if e["type_id"] == "rastro.IPv4Address"
    }
    assert marks == {"192.0.2.1": "red", "192.0.2.2": None, "192.0.2.3": "red"}
    r = await post(admin, rid, "answer", prompt_id="otro", answer="continue")
    assert r.status_code == 409 and r.json()["detail"] == "prompt_mismatch"
    r = await post(admin, rid, "answer", prompt_id=prompt["prompt_id"], answer="continue")
    assert r.status_code == 202 and r.json()["prompt"] is None
    r = await post(admin, rid, "answer", prompt_id=prompt["prompt_id"], answer="continue")
    assert r.status_code == 409
    await drain(ctx)  # select → run (caché) → fin
    got = await get_run(admin, rid)
    assert got["status"] == "done" and got["finished_at"] is not None and got["error"] is None
    assert [s["kind"] for s in got["steps"]] == [
        "run", "filter", "bookmark", "prompt_user", "select", "run",
    ]  # fmt: skip
    assert got["jobs"] == 2 and got["entities"] == 4
    actions = [e["action"] for e in await audit_log()]
    for action in ("machine.run", "machine.paused", "machine.resumed", "machine.prompt_answered"):
        assert action in actions
    runs = await audit_log(action="transform.run")
    assert len(runs) == 2 and all(e["details"]["machine_run_id"] == rid for e in runs)


async def test_cancelar_en_la_pregunta(
    admin: Client, reg: TransformRegistry, audit_log: AuditReader
) -> None:

    ctx = wctx(reg)
    _gid, run = await launched(admin, FLOW)
    await drain(ctx)
    assert (await get_run(admin, run["id"]))["status"] == "waiting_user"
    r = await post(admin, run["id"], "cancel")
    assert r.status_code == 202 and r.json()["status"] == "cancelled"
    assert await drain(ctx) == 0
    got = await get_run(admin, run["id"])
    assert got["status"] == "cancelled" and got["jobs"] == 1 and got["finished_at"]
    [entry] = await audit_log(action="machine.cancelled")
    assert entry["details"]["machine_run_id"] == run["id"]


async def test_detener_en_la_pregunta_cancela(admin: Client, reg: TransformRegistry) -> None:
    ctx = wctx(reg)
    _, run = await launched(admin, FLOW)
    await drain(ctx)
    prompt = (await get_run(admin, run["id"]))["prompt"]
    r = await post(admin, run["id"], "answer", prompt_id=prompt["prompt_id"], answer="stop")
    assert r.status_code == 202 and r.json()["status"] == "cancelled"


async def test_cancelar_quita_los_jobs_de_las_hijas(admin: Client, reg: TransformRegistry) -> None:
    ctx = wctx(reg)
    _, run = await launched(admin, ONE_RUN, "a.ejemplo.com", "b.ejemplo.com")
    await drain(ctx, only="advance_machine")
    got = await get_run(admin, run["id"])
    [tr_id] = got["steps"][0]["transform_run_ids"]
    assert len(await app.state.arq.queued_jobs()) == 2
    r = await post(admin, run["id"], "cancel")
    assert r.status_code == 202
    assert await app.state.arq.queued_jobs() == []
    assert (await admin.get(f"/api/runs/{tr_id}")).json()["status"] == "cancelled"
    assert await take_jobs() == []
