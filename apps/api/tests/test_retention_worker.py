"""Purga (F8-03): lo que estaba en cola o en marcha al purgar no escribe en el caso, y la purga se
lleva las importaciones, los informes, las preferencias y las propuestas pendientes del agente."""

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.db.agent_models import AgentRequest
from rastro_api.db.base import get_engine
from rastro_api.db.import_models import ImportJob
from rastro_api.db.report_models import ReportJob
from rastro_api.db.transform_models import TransformJob
from rastro_api.main import app
from rastro_worker import retention_tick
from rastro_worker.execute import run_transform
from rastro_worker.imports import run_import
from tests.agent_request_support import graph_with as agent_graph
from tests.agent_request_support import new_token, propose
from tests.conftest import AuditReader, Client
from tests.graph_api_helpers import new_graph, state
from tests.machine_run_fixtures import case_of
from tests.retention_support import TODAY, days, mark_purged, set_retention
from tests.test_imports_api import CSV, MAPPING, upload
from tests.test_imports_api import ctx as import_ctx
from tests.test_reports_api import body as report_body
from tests.test_worker_execute import ctx as worker_ctx
from tests.test_worker_execute import launch

pytest_plugins = ["tests.machine_run_fixtures"]


async def _count(model: Any, *where: Any) -> int:
    async with AsyncSession(get_engine()) as db:
        return int(await db.scalar(select(func.count()).select_from(model).where(*where)) or 0)


async def test_queued_transform_is_dropped(admin: Client, reg: TransformRegistry) -> None:
    gid, run = await launch(admin, "demo.x.dns_to_ip", ("rastro.DNSName", "www.ejemplo.com"))
    await mark_purged(await case_of(gid))
    job_id = run["jobs"][0]["id"]
    assert await run_transform(worker_ctx(reg), job_id) == "error"
    async with AsyncSession(get_engine()) as db:
        job = await db.get(TransformJob, uuid.UUID(job_id))
        assert job is not None and job.error_code == "case_purged"
    assert len((await state(admin, gid))["entities"]) == 1


async def test_queued_import_is_dropped(admin: Client) -> None:
    case_id, gid = await new_graph(admin)
    r = await upload(admin, gid, CSV.encode("latin-1"), "datos.csv")
    iid = r.json()["import"]["id"]
    assert (
        await admin.post(f"/api/imports/{iid}/start", json={"mapping": MAPPING})
    ).status_code == 202
    await mark_purged(case_id)
    assert await run_import(import_ctx(), iid) == "error"
    assert (await state(admin, gid))["entities"] == []


async def test_purge_deletes_imports_reports_and_pending_requests(
    admin: Client, reg: TransformRegistry, audit_log: AuditReader
) -> None:
    raw = await new_token()
    case_id, gid, ids = await agent_graph(admin, "rastro.Domain", "ejemplo.com")
    out = await propose(raw, gid, "demo.x.disclaimer", ids, reason="Ana Prueba vive en Madrid")
    assert (await upload(admin, gid, CSV.encode("latin-1"), "datos.csv")).status_code == 201
    r = await admin.post(f"/api/graphs/{gid}/reports", json=report_body())
    assert r.status_code == 202, r.text
    await set_retention(case_id, TODAY - days(8))

    assert (await retention_tick.run({"catalog": app.state.catalog}, today=TODAY))["purged"] == 1

    g = uuid.UUID(gid)
    assert await _count(ImportJob, ImportJob.graph_id == g) == 0
    assert await _count(ReportJob, ReportJob.graph_id == g) == 0
    async with AsyncSession(get_engine()) as db:
        req = await db.get(AgentRequest, out.request.id)
        assert req is not None and req.status == "cancelled" and req.reason_text is None
    details = (await audit_log(action="case.retention_purged"))[0]["details"]
    assert (details["imports"], details["reports"], details["agent_requests"]) == (1, 1, 1)
