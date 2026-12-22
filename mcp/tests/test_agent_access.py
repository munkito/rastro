"""Interruptor por caso del acceso del agente (F7-PLAN Q2, `cases.agent_access`, desactivado por
defecto): un caso recién creado no existe para ninguna herramienta de lectura hasta que su dueño
lo abre al agente."""

from types import SimpleNamespace
from typing import Any

from fastapi import FastAPI
from mcp_support import MakeUser, add_entities, mcp_http, new_case, new_token

from rastro_mcp import access


def test_agent_allowed_reads_the_flag() -> None:
    assert access.agent_allowed(SimpleNamespace(agent_access=True))  # type: ignore[arg-type]
    assert not access.agent_allowed(SimpleNamespace(agent_access=False))  # type: ignore[arg-type]


async def test_fresh_case_is_invisible_until_the_owner_enables_it(
    mcp_app: FastAPI, make_user: MakeUser
) -> None:
    ana = await make_user("ana")
    r = await ana.post(
        "/api/cases",
        json={
            "name": "Oculto al agente",
            "purpose": "Comprobar el interruptor del agente",
            "legal_basis": "internal_security",
            "retention_until": "2099-01-01",
        },
    )  # sin `agent_access`: el valor por defecto
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    gid = (await ana.get(f"/api/cases/{cid}/graphs")).json()[0]["id"]
    _, visible_g = await new_case(ana, "Visible")
    (eid,) = await add_entities(ana, gid, [{"type_id": "rastro.Domain", "value": "oculto.example"}])
    await add_entities(ana, visible_g, [{"type_id": "rastro.Domain", "value": "oculto2.example"}])
    calls: list[tuple[str, dict[str, Any]]] = [
        ("list_cases", {"status": "all"}),
        ("search_entities", {"q": "oculto"}),
        ("get_graph_summary", {"graph_id": gid}),
        ("get_entity", {"graph_id": gid, "entity_id": eid}),
        ("list_transforms", {"for_type": "rastro.Domain", "graph_id": gid}),
        ("export_graph", {"graph_id": gid, "format": "core.graphml"}),
    ]
    async with mcp_http(mcp_app, await new_token("ana")) as c:
        res = [await c.call_tool(tool, args) for tool, args in calls]
        assert [x["name"] for x in res[0].structured_content["cases"]] == ["Visible"]
        assert [h["graph_id"] for h in res[1].structured_content["hits"]] == [visible_g]
        for r_ in res[2:]:
            assert r_.structured_content == {"code": "not_found", "info": {}}
        r = await ana.patch(f"/api/cases/{cid}", json={"agent_access": True})
        assert r.status_code == 200, r.text
        res = [await c.call_tool(tool, args) for tool, args in calls]
    assert sorted(x["name"] for x in res[0].structured_content["cases"]) == [
        "Oculto al agente",
        "Visible",
    ]
    assert {h["graph_id"] for h in res[1].structured_content["hits"]} == {gid, visible_g}
    for r_ in res[2:]:
        assert not r_.is_error, r_.structured_content
    await ana.aclose()
