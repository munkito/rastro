"""Interruptor por caso del acceso del agente (F7-PLAN Q2, `cases.agent_access` de E3): un caso
con el acceso apagado no existe para ninguna herramienta de lectura.

Hasta unir la migración de E3 la columna no existe: aquí se simula con el ayudante
`access.agent_allowed`, que es el único punto que la lee. Tras unir E3 (por defecto `false`),
los casos de las pruebas deben activar `agent_access`.
"""

from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from mcp_support import MakeUser, add_entities, mcp_http, new_case, new_token

from rastro_mcp import access

HIDDEN = "Oculto al agente"


def test_agent_allowed_reads_the_flag() -> None:
    assert access.agent_allowed(SimpleNamespace(agent_access=True))  # type: ignore[arg-type]
    assert not access.agent_allowed(SimpleNamespace(agent_access=False))  # type: ignore[arg-type]
    # sin la columna (antes de unir E3), se admite: alternativa temporal
    assert access.agent_allowed(SimpleNamespace())  # type: ignore[arg-type]


async def test_case_without_agent_access_is_invisible(
    mcp_app: FastAPI, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = access.agent_allowed
    monkeypatch.setattr(access, "agent_allowed", lambda case: case.name != HIDDEN and real(case))
    ana = await make_user("ana")
    _, gid = await new_case(ana, HIDDEN)
    _, visible_g = await new_case(ana, "Visible")
    (eid,) = await add_entities(ana, gid, [{"type_id": "rastro.Domain", "value": "oculto.example"}])
    await add_entities(ana, visible_g, [{"type_id": "rastro.Domain", "value": "oculto2.example"}])
    calls: list[tuple[str, dict[str, Any]]] = [
        ("list_cases", {"status": "all"}),
        ("search_entities", {"q": "oculto"}),
        ("get_graph_summary", {"graph_id": gid}),
        ("get_entity", {"graph_id": gid, "entity_id": eid}),
        ("list_transforms", {"for_type": "rastro.Domain", "graph_id": gid}),
    ]
    async with mcp_http(mcp_app, await new_token("ana")) as c:
        res = [await c.call_tool(tool, args) for tool, args in calls]
    assert [x["name"] for x in res[0].structured_content["cases"]] == ["Visible"]
    assert [h["graph_id"] for h in res[1].structured_content["hits"]] == [visible_g]
    for r in res[2:]:
        assert r.structured_content == {"code": "not_found", "info": {}}
    await ana.aclose()
