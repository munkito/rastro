"""F8 (auditoría 22/12): la solicitud del agente no enseña valores vivas ni el nombre del grafo a
quien ya no es miembro del caso (docs/api/F7.md §2)."""

import pytest

from tests import agent_request_support
from tests.agent_request_support import graph_with, new_token, propose
from tests.conftest import Client, MakeClient
from tests.machine_run_fixtures import add_member

reg = agent_request_support.reg  # fixture
pytestmark = pytest.mark.usefixtures("reg")


async def test_removed_member_sees_no_live_values(admin: Client, make_user: MakeClient) -> None:
    ana = await make_user("ana")
    raw = await new_token("ana")
    case_id, gid, ids = await graph_with(admin, "rastro.Domain", "ejemplo.com")
    await add_member(admin, gid, "ana", "editor")
    out = await propose(raw, gid, "demo.x.personal", ids)
    rid = str(out.request.id)
    d = (await ana.get(f"/api/agent-requests/{rid}")).json()
    assert d["entities"][0]["value"] == "ejemplo.com" and d["graph_name"] == "Grafo 1"
    users = (await admin.get(f"/api/cases/{case_id}/members")).json()
    uid = next(m["user_id"] for m in users if m["username"] == "ana")
    r = await admin.delete(f"/api/cases/{case_id}/members/{uid}")
    assert r.status_code in (200, 204), r.text
    r = await ana.get(f"/api/agent-requests/{rid}")
    assert r.status_code == 200
    d = r.json()
    assert d["graph_name"] is None and d["access_lost"] is True
    assert d["entities"] == [] and d["entity_count"] == 1
    assert "ejemplo.com" not in r.text
    [item] = (await ana.get("/api/agent-requests")).json()["items"]
    assert item["graph_name"] is None and item["access_lost"] is True
