"""F2-10 y F6b1-21/22/23/25/26: los transforms `personal_data` de F6b-1 se rechazan sin base
jurídica vigente (caso cerrado o revisión vencida), con auditoría, sin una sola petición saliente,
y exigen el aviso (disclaimer) como los demás."""

# ruff: noqa: E501

from typing import Any

import pytest

from tests.conftest import AuditReader, Client, MakeClient
from tests.f6b1_privacy_support import CONTACT, INPUTS, PERSONAL, execute, set_contact, upstream
from tests.graph_api_helpers import add, new_graph, post_ok
from tests.test_transforms_runs_api import start

CLOSED = {"status": "closed"}
OVERDUE = {"review_date": "2020-01-01"}


async def graph_for(client: Client, tid: str) -> tuple[str, str, list[str]]:
    type_id, value, props = INPUTS[tid]
    case_id, gid = await new_graph(client)
    extra = {"properties": props} if props else {}
    res = await post_ok(client, gid, 0, add(value, type_id=type_id, **extra))
    ids = [f["id"] for f in res["results"][0]["effects"] if f["kind"] == "id_map"]
    return case_id, gid, ids


@pytest.fixture(autouse=True)
def _contact(monkeypatch: pytest.MonkeyPatch) -> None:
    set_contact(monkeypatch, CONTACT)


async def test_marked_personal_data_in_catalog(admin: Client) -> None:
    """F6b-1-PLAN §5.5: los seis transforms nombrados son `personal_data` en el catálogo."""
    by_id = {t["id"]: t for t in (await admin.get("/api/admin/transforms")).json()["transforms"]}
    for tid in PERSONAL:
        assert by_id[tid]["personal_data"] is True, tid


@pytest.mark.parametrize("patch", [CLOSED, OVERDUE], ids=["closed", "overdue"])
@pytest.mark.parametrize("tid", PERSONAL)
async def test_refused_without_legal_basis_and_audited(
    admin: Client, audit_log: AuditReader, tid: str, patch: dict[str, str]
) -> None:
    """F2-10: caso sin base jurídica válida → 403 `legal_basis_required` y queda en auditoría."""
    case_id, gid, ids = await graph_for(admin, tid)
    assert (await admin.patch(f"/api/cases/{case_id}", json=patch)).status_code == 200
    with upstream() as seen:
        r = await start(admin, gid, tid, ids, disclaimer_accepted=True)
    assert (r.status_code, r.json()["detail"]) == (403, "legal_basis_required"), r.text
    rejected = [e for e in await audit_log(action="transform.rejected") if e["target"] == tid]
    assert len(rejected) == 1 and rejected[0]["case_id"] == case_id
    assert rejected[0]["details"]["reason"] == "legal_basis_required"
    assert seen.count == 0


@pytest.mark.parametrize("tid", PERSONAL)
async def test_accepted_with_valid_basis_then_disclaimer_flow(admin: Client, tid: str) -> None:
    """Con base válida el disclaimer sigue pidiéndose (428) si el transform lo declara; con él, 202."""
    _, gid, ids = await graph_for(admin, tid)
    listed = {t["id"]: t for t in (await admin.get("/api/transforms")).json()}
    text = listed[tid]["disclaimer"]
    r = await start(admin, gid, tid, ids)
    if text:
        assert (r.status_code, r.json()["detail"]) == (428, "disclaimer_required"), r.text
        assert r.json()["info"] == text
        r = await start(admin, gid, tid, ids, disclaimer_accepted=True)
    assert r.status_code == 202, r.text


@pytest.mark.parametrize("tid", ["breaches.xposedornot.email", "geo.nominatim.address_to_location"])
@pytest.mark.parametrize("patch", [CLOSED, OVERDUE], ids=["closed", "overdue"])
async def test_basis_lost_after_queueing_blocks_worker(
    admin: Client, tid: str, patch: dict[str, str]
) -> None:
    """F2-10 (comprobación en el momento de uso, como F5-12 en las machines): si el caso pierde la
    base jurídica entre encolar y ejecutar, el job no manda datos personales a la fuente."""
    case_id, gid, ids = await graph_for(admin, tid)
    r = await start(admin, gid, tid, ids, disclaimer_accepted=True)
    assert r.status_code == 202, r.text
    assert (await admin.patch(f"/api/cases/{case_id}", json=patch)).status_code == 200
    with upstream() as seen:
        status, job = await execute(admin, r.json())
    assert status != "done" and job["status"] != "done", job
    assert seen.count == 0


async def test_xposedornot_every_query_audited(admin: Client, audit_log: AuditReader) -> None:
    """F6b1-26: cada consulta queda auditada, y sin el correo consultado en la auditoría."""
    tid = "breaches.xposedornot.email"
    for _ in range(2):
        _, gid, ids = await graph_for(admin, tid)
        r = await start(admin, gid, tid, ids, disclaimer_accepted=True)
        assert r.status_code == 202, r.text
    runs = [e for e in await audit_log(action="transform.run") if e["target"] == tid]
    assert len(runs) == 2
    assert INPUTS[tid][1] not in str(runs)


async def test_viewer_cannot_launch_personal_data(admin: Client, make_user: MakeClient) -> None:
    """F2-10 + permisos: un lector no lanza `personal_data` ni siquiera con el aviso aceptado."""
    tid = "sanctions.lists.person"
    _, gid, ids = await graph_for(admin, tid)
    viewer = await make_user("vera", "viewer")
    r = await start(viewer, gid, tid, ids, disclaimer_accepted=True)
    assert r.status_code in (403, 404), r.text


@pytest.mark.parametrize("tid", PERSONAL)
async def test_refusal_does_not_create_jobs(admin: Client, tid: str) -> None:
    """Un rechazo no deja ejecución ni jobs: nada que el worker pueda recoger después."""
    case_id, gid, ids = await graph_for(admin, tid)
    await admin.patch(f"/api/cases/{case_id}", json=CLOSED)
    before: Any = await admin.get(f"/api/graphs/{gid}/runs")
    r = await start(admin, gid, tid, ids, disclaimer_accepted=True)
    assert r.status_code == 403
    after: Any = await admin.get(f"/api/graphs/{gid}/runs")
    if before.status_code == 200:
        assert after.json() == before.json()
