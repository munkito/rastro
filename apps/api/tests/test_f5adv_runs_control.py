"""Adversariales a ciegas del control de ejecuciones (F5-10, F5-11, F5-14, F5-12; docs/api/F5.md
§2.3): pausa, reanudar, cancelar y responder en carrera o en estados imposibles; fugas de claves."""

import asyncio
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.db.base import get_engine
from rastro_api.db.models import Case, User
from rastro_api.main import app
from tests.conftest import AuditReader, Client, MakeClient
from tests.f5adv_runs_support import DOMAIN, ONE, entity_ids, yml
from tests.machine_run_fixtures import (
    FLOW,
    JOBS,
    add_member,
    case_of,
    create_machine,
    drain,
    get_run,
    graph_dns,
    launch,
    launched,
    take_jobs,
    wctx,
)

pytest_plugins = ["tests.machine_run_fixtures"]


@pytest.fixture(autouse=True)
def _demo(reg: TransformRegistry) -> None:
    """Todas las pruebas de este fichero ven los transforms `demo`."""


async def act(client: Client, rid: str, what: str, **body: Any) -> Any:
    return await client.post(f"/api/machine-runs/{rid}/{what}", json=body or None)


async def waiting(
    admin: Client, reg: TransformRegistry
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    ctx = wctx(reg)
    gid, run = await launched(admin, FLOW)
    await drain(ctx)
    got = await get_run(admin, run["id"])
    assert got["status"] == "waiting_user"
    return gid, run, got["prompt"]


# --- estados imposibles ------------------------------------------------------------------------


async def test_todo_sobre_una_ejecucion_terminada_es_409(
    admin: Client, reg: TransformRegistry
) -> None:
    ctx = wctx(reg)
    _, run = await launched(admin, ONE)
    await drain(ctx)
    assert (await get_run(admin, run["id"]))["status"] == "done"
    for what, body in (
        ("pause", {}),
        ("resume", {}),
        ("cancel", {}),
        ("answer", {"prompt_id": "1.0", "answer": "continue"}),
    ):
        r = await act(admin, run["id"], what, **body)
        assert (r.status_code, r.json()["detail"]) == (409, "invalid_state"), what
    assert (await get_run(admin, run["id"]))["status"] == "done"


async def test_cancelar_dos_veces_y_en_carrera(
    admin: Client, reg: TransformRegistry, audit_log: AuditReader
) -> None:
    _, run = await launched(admin, ONE)
    rs = await asyncio.gather(*[act(admin, run["id"], "cancel") for _ in range(6)])
    assert sorted(r.status_code for r in rs) == [202] + [409] * 5
    assert len(await audit_log(action="machine.cancelled")) == 1
    assert (await get_run(admin, run["id"]))["status"] == "cancelled"


async def test_resume_sin_pausa_y_pausa_marcada_se_retira(
    admin: Client, reg: TransformRegistry
) -> None:
    ctx = wctx(reg)
    _, run = await launched(admin, FLOW)
    r = await act(admin, run["id"], "resume")
    assert (r.status_code, r.json()["detail"]) == (409, "invalid_state")
    assert (await act(admin, run["id"], "pause")).json()["pause_requested"] is True
    r = await act(admin, run["id"], "resume")
    assert r.status_code == 202 and r.json()["pause_requested"] is False
    await drain(ctx)
    assert (await get_run(admin, run["id"]))["status"] == "waiting_user"  # no se pausó


async def test_pausa_en_cola_acaba_pausada_y_no_avanza_mas(
    admin: Client, reg: TransformRegistry
) -> None:
    ctx = wctx(reg)
    _, run = await launched(admin, FLOW)
    assert (await act(admin, run["id"], "pause")).status_code == 202
    await drain(ctx)
    got = await get_run(admin, run["id"])
    assert got["status"] in ("paused", "running"), got["status"]
    if got["status"] == "paused":
        assert await drain(ctx) == 0
        r = await act(admin, run["id"], "resume")
        assert r.status_code == 202
    await drain(ctx)
    assert (await get_run(admin, run["id"]))["status"] == "waiting_user"


async def test_pausa_en_la_pregunta_se_respeta_tras_responder(
    admin: Client, reg: TransformRegistry
) -> None:
    ctx = wctx(reg)
    _, run, prompt = await waiting(admin, reg)
    assert (await act(admin, run["id"], "pause")).status_code == 202
    r = await act(admin, run["id"], "answer", prompt_id=prompt["prompt_id"], answer="continue")
    assert r.status_code == 202
    await drain(ctx)
    got = await get_run(admin, run["id"])
    assert got["status"] == "paused", got[
        "status"
    ]  # la pausa pedida actúa antes del paso siguiente
    assert [s["kind"] for s in got["steps"]][-1] == "prompt_user"


# --- preguntas ---------------------------------------------------------------------------------


async def test_respuestas_simultaneas_contradictorias_gana_una(
    admin: Client, reg: TransformRegistry
) -> None:
    _, run, prompt = await waiting(admin, reg)
    pid = prompt["prompt_id"]
    rs = await asyncio.gather(
        *[
            act(admin, run["id"], "answer", prompt_id=pid, answer=a)
            for a in ("continue", "stop") * 3
        ]
    )
    assert sorted(r.status_code for r in rs) == [202] + [409] * 5


async def test_responder_tras_cancelar_o_con_id_viejo_es_409(
    admin: Client, reg: TransformRegistry
) -> None:
    ctx = wctx(reg)
    _, run, prompt = await waiting(admin, reg)
    for bad in ("1.0", "0", "9.9", prompt["prompt_id"] + "x", " " + prompt["prompt_id"]):
        r = await act(admin, run["id"], "answer", prompt_id=bad, answer="continue")
        assert (r.status_code, r.json()["detail"]) == (409, "prompt_mismatch"), bad
    assert (await act(admin, run["id"], "cancel")).status_code == 202
    r = await act(admin, run["id"], "answer", prompt_id=prompt["prompt_id"], answer="continue")
    assert (r.status_code, r.json()["detail"]) == (409, "invalid_state")
    assert await drain(ctx) == 0
    assert (await get_run(admin, run["id"]))["status"] == "cancelled"


@pytest.mark.parametrize(
    "body",
    [{}, {"answer": "continue"}, {"prompt_id": "1.3"}, {"prompt_id": None, "answer": "continue"},
     {"prompt_id": 1.3, "answer": "continue"}, {"prompt_id": "1.3", "answer": "CONTINUE"},
     {"prompt_id": "1.3", "answer": ["continue"]}, {"prompt_id": "x" * 100_000, "answer": "stop"}],
)  # fmt: skip
async def test_cuerpo_de_answer_malformado(
    admin: Client, reg: TransformRegistry, body: dict[str, Any]
) -> None:
    _, run, _ = await waiting(admin, reg)
    r = await admin.post(f"/api/machine-runs/{run['id']}/answer", json=body)
    assert r.status_code in (409, 422), r.text[:200]
    assert len(r.text) < 3000
    assert (await get_run(admin, run["id"]))["status"] == "waiting_user"


async def test_cualquiera_con_escritura_responde_un_lector_no(
    admin: Client, make_user: MakeClient, reg: TransformRegistry
) -> None:
    ed, vi, ex = await make_user("eddie"), await make_user("vic"), await make_user("sam")
    gid, run, prompt = await waiting(admin, reg)
    await add_member(admin, gid, "eddie", "editor")
    await add_member(admin, gid, "vic", "viewer")
    body = {"prompt_id": prompt["prompt_id"], "answer": "stop"}
    assert (await vi.post(f"/api/machine-runs/{run['id']}/answer", json=body)).status_code == 403
    assert (await ex.post(f"/api/machine-runs/{run['id']}/answer", json=body)).status_code == 404
    assert (await ed.post(f"/api/machine-runs/{run['id']}/answer", json=body)).status_code == 202


async def test_ids_de_ejecucion_raros(admin: Client) -> None:
    for rid in (
        "0",
        "../x",
        "x" * 5000,
        "%00",
        str(uuid.uuid4()),
        "00000000-0000-0000-0000-000000000000",
    ):
        for what in ("pause", "resume", "cancel", "answer"):
            r = await act(admin, rid, what, prompt_id="1.0", answer="continue")
            assert r.status_code in (404, 422), (rid[:20], what, r.status_code)
        assert (await admin.get(f"/api/machine-runs/{rid}")).status_code in (404, 422)
        assert (await admin.get(f"/api/machine-runs/{rid}/entities")).status_code in (404, 422)


async def test_listados_con_limites_absurdos(admin: Client) -> None:
    gid, run = await launched(admin, ONE)
    for q in ("limit=0", "limit=201", "limit=-1", "offset=-1", "limit=x", "status=%00"):
        assert (await admin.get(f"/api/graphs/{gid}/machine-runs?{q}")).status_code == 422, q
    for q in ("limit=0", "limit=20001", "offset=-3"):
        assert (
            await admin.get(f"/api/machine-runs/{run['id']}/entities?{q}")
        ).status_code == 422, q


# --- permisos al reanudar y a mitad (F5-10, F5-12) ----------------------------------------------


async def test_reanudar_sin_base_juridica_no_cambia_el_estado(
    admin: Client, reg: TransformRegistry
) -> None:
    ctx = wctx(reg)
    gid, run = await launched(admin, FLOW)
    await act(admin, run["id"], "pause")
    await drain(ctx)
    assert (await get_run(admin, run["id"]))["status"] == "paused"
    async with AsyncSession(get_engine()) as db:
        await db.execute(
            update(Case)
            .where(Case.id == uuid.UUID(await case_of(gid)))
            .values(review_date=datetime.now(UTC).date() - timedelta(days=1))
        )
        await db.commit()
    r = await act(admin, run["id"], "resume")
    assert (r.status_code, r.json()["detail"]) == (403, "legal_basis_required")
    assert (await get_run(admin, run["id"]))["status"] == "paused"
    assert await drain(ctx) == 0


async def test_un_trabajo_de_avance_atrasado_no_resucita_una_cancelada(
    admin: Client, reg: TransformRegistry
) -> None:
    ctx = wctx(reg)
    _, run = await launched(admin, FLOW)
    stale = await take_jobs("advance_machine")
    assert len(stale) == 1
    await act(admin, run["id"], "cancel")
    for fn, args in stale:
        await JOBS[fn](ctx, *args)
    got = await get_run(admin, run["id"])
    assert got["status"] == "cancelled" and got["steps"] == [] and got["jobs"] == 0
    assert await app.state.arq.queued_jobs() == []


async def test_dos_avances_simultaneos_dan_un_solo_avance(
    admin: Client, reg: TransformRegistry
) -> None:
    ctx = wctx(reg)
    _, run = await launched(admin, ONE, "a.ejemplo.com", "b.ejemplo.com")
    [(fn, args)] = await take_jobs("advance_machine")
    await asyncio.gather(*[JOBS[fn](ctx, *args) for _ in range(5)])
    got = await get_run(admin, run["id"])
    assert len(got["steps"]) == 1 and len(got["steps"][0]["transform_run_ids"]) == 1
    assert len(await take_jobs("run_transform")) == 2  # 2 entradas, una sola ejecución


async def test_avance_repetido_de_un_paso_ya_hecho_no_lo_repite(
    admin: Client, reg: TransformRegistry
) -> None:
    ctx = wctx(reg)
    _, run = await launched(admin, ONE)
    [(fn, args)] = await take_jobs("advance_machine")
    await JOBS[fn](ctx, *args)
    await drain(ctx)
    before = await get_run(admin, run["id"])
    assert before["status"] == "done"
    await JOBS[fn](ctx, *args)
    after = await get_run(admin, run["id"])
    assert after["jobs"] == before["jobs"] and after["steps"] == before["steps"]
    assert after["status"] == "done"


async def test_el_autor_desactivado_termina_en_error(
    admin: Client, make_user: MakeClient, reg: TransformRegistry, audit_log: AuditReader
) -> None:
    ctx = wctx(reg)
    ana = await make_user("ana")
    ref = await create_machine(ana, FLOW)
    gid, ids = await graph_dns(admin, "www.ejemplo.com")
    await add_member(admin, gid, "ana", "editor")
    run = (await launch(ana, gid, ref, ids)).json()
    await drain(ctx)
    async with AsyncSession(get_engine()) as db:
        await db.execute(update(User).where(User.username == "ana").values(disabled=True))
        await db.commit()
    p = (await get_run(admin, run["id"]))["prompt"]
    await act(admin, run["id"], "answer", prompt_id=p["prompt_id"], answer="continue")
    await drain(ctx)
    got = await get_run(admin, run["id"])
    assert got["status"] == "error" and got["error"]["code"] == "forbidden"
    assert len(await audit_log(action="machine.failed")) == 1


# --- fugas de claves (RNF / F5-08) --------------------------------------------------------------

SECRET = "SENTINELA-clave-9f3a77c2-no-debe-salir"


async def _everything(admin: Client, gid: str, rid: str) -> str:
    parts = [
        (await admin.get(f"/api/machine-runs/{rid}")).text,
        (await admin.get(f"/api/machine-runs/{rid}/entities")).text,
        (await admin.get(f"/api/graphs/{gid}/machine-runs")).text,
        (await admin.get("/api/audit", params={"limit": 500})).text,
        (await admin.get(f"/api/graphs/{gid}/state")).text,
        (await admin.get("/api/notifications")).text,
    ]
    run = (await admin.get(f"/api/machine-runs/{rid}")).json()
    for s in run["steps"]:
        for tid in s["transform_run_ids"]:
            parts.append((await admin.get(f"/api/runs/{tid}")).text)
            parts.append((await admin.get(f"/api/runs/{tid}/logs")).text)
    return "\n".join(parts)


@pytest.mark.parametrize("transform", ["demo.x.boom", "demo.x.keyed", "demo.x.optkey"])
async def test_la_clave_de_un_transform_no_sale_en_ninguna_parte(
    admin: Client, reg: TransformRegistry, transform: str
) -> None:
    ctx = wctx(reg)
    r = await admin.put("/api/admin/api-keys", json={"source_id": "demokey", "secret": SECRET})
    assert r.status_code in (200, 201), r.text
    ref = await create_machine(admin, DOMAIN + f"  - run: {transform}\n")
    gid, _ = await graph_dns(admin, "a.ejemplo.com")
    dom = await entity_ids(admin, gid, 1, "rastro.Domain", "ejemplo.com")
    run = (await launch(admin, gid, ref, dom, confirm=True)).json()
    await drain(ctx)
    got = await get_run(admin, run["id"])
    assert got["status"] in ("done", "error")
    assert SECRET not in await _everything(admin, gid, run["id"])


async def test_la_clave_no_sale_en_el_ws_ni_en_los_avisos_de_la_pregunta(
    admin: Client, reg: TransformRegistry
) -> None:
    ctx = wctx(reg)
    await admin.put("/api/admin/api-keys", json={"source_id": "demokey", "secret": SECRET})
    ref = await create_machine(admin, DOMAIN + "  - run: demo.x.keyed\n")
    gid, _ = await graph_dns(admin, "a.ejemplo.com")
    dom = await entity_ids(admin, gid, 1, "rastro.Domain", "ejemplo.com")
    run = (await launch(admin, gid, ref, dom)).json()  # pregunta implícita por la clave
    await drain(ctx)
    got = await get_run(admin, run["id"])
    assert got["status"] == "waiting_user" and "api_key" in got["prompt"]["reasons"]
    assert SECRET not in await _everything(admin, gid, run["id"])


# --- rendimiento de un patrón catastrófico (F5-04) ------------------------------------------------


async def test_regex_catastrofico_en_una_ejecucion_no_cuelga(
    admin: Client, reg: TransformRegistry
) -> None:
    ctx = wctx(reg)
    y = yml(
        "run: demo.x.dns_to_ip",
        "select: {type: rastro.DNSName}",
        "filter: {where: \"value matches '^(a+)+$'\"}",
    )
    ref = await create_machine(admin, y)
    name = ".".join(["a" * 60] * 4) + "!"
    gid, _ = await graph_dns(admin, "a.ejemplo.com")
    ids = await entity_ids(admin, gid, 1, "rastro.DNSName", "a" * 60 + ".ejemplo.com")
    run = (await launch(admin, gid, ref, ids)).json()
    t0 = time.monotonic()
    await drain(ctx)
    assert time.monotonic() - t0 < 10, name
    assert (await get_run(admin, run["id"]))["status"] in ("done", "error")
