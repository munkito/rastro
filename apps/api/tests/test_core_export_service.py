"""E2 (F7): servicio de exportación (permisos, formato, auditoría) sacado del router."""

import hashlib

import pytest

from rastro_api.core.imports.export_service import ExportFailed, ExportResult, export_graph
from rastro_api.main import app
from tests.conftest import MakeClient
from tests.svc_support import seed_case, session, user_named


async def _export(username: str, graph_id: str, fmt: str, **kw: bool) -> ExportResult:
    async with session() as db:
        user = await user_named(db, username)
        return await export_graph(
            db, user, app.state.catalog, app.state.formats.exporters, graph_id, fmt, **kw
        )


async def test_export_ok_and_audited(make_user: MakeClient, audit_log: object) -> None:
    c = await make_user("ana")
    _, gid = await seed_case(c, "A", ["uno", "dos"])
    res = await _export("ana", gid, "core.graphml")
    assert res.sha256 == hashlib.sha256(res.body).hexdigest()
    assert res.spec.id == "core.graphml" and res.filename.endswith(res.spec.extension)
    assert res.entities == 2
    entries = await audit_log(action="graph.export")  # type: ignore[operator]
    assert entries and entries[0]["details"]["sha256"] == res.sha256


async def test_export_not_member_and_unknown_format(make_user: MakeClient) -> None:
    a = await make_user("ana")
    await make_user("beto")
    _, gid = await seed_case(a, "A", ["uno"])
    for who, fmt, status, code in [
        ("beto", "core.graphml", 404, "not_found"),  # no es miembro
        ("ana", "no.existe", 404, "unknown_format"),
    ]:
        with pytest.raises(ExportFailed) as ei:
            await _export(who, gid, fmt)
        assert (ei.value.status, ei.value.code) == (status, code)


async def test_export_forbidden_for_viewer_global_role(make_user: MakeClient) -> None:
    a = await make_user("ana")
    v = await make_user("vic", "viewer")
    cid, gid = await seed_case(a, "A", ["uno"])
    vid = (await v.get("/api/auth/me")).json()["id"]
    put = await a.put(f"/api/cases/{cid}/members/{vid}", json={"role": "viewer"})
    assert put.status_code == 200
    with pytest.raises(ExportFailed) as ei:
        await _export("vic", gid, "core.graphml")
    assert (ei.value.status, ei.value.code) == (403, "forbidden")
