"""Correcciones del escaneo de seguridad CLAUDE-SECURITY-20261222-003033 en el MCP (F2, F6, F7,
F9 y F12): cada prueba reproduce el hallazgo y comprueba que ya no ocurre."""

import json
import uuid
from typing import Any

import pytest
from fastapi import FastAPI
from mcp_support import (
    MakeUser,
    add_entities,
    audit_rows,
    call,
    count,
    mcp_http,
    mcp_local,
    new_case,
    new_token,
)
from sqlalchemy import text

from rastro_api.core.audit.context import AgentActor
from rastro_api.db.base import get_engine
from rastro_api.settings import get_settings

# --- F2: nombres de herramienta desconocidos ---------------------------------------------------


async def test_unknown_tools_count_in_the_rate_limit(
    mcp_app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "agent_rate_per_min", 2)
    async with mcp_local(mcp_app, await new_token("root")) as c:
        first = await c.call_tool("no_existe", {})
        second = await c.call_tool("tampoco", {})
        third = await c.call_tool("otra_mas", {})
        fourth = await c.call_tool("list_cases", {})
    assert first.structured_content == {"code": "not_found", "info": {}}
    assert second.structured_content == {"code": "not_found", "info": {}}
    for res in (third, fourth):
        assert res.structured_content is not None
        assert res.structured_content["code"] == "rate_limited"
    results = [r["details"]["result"] for r in await audit_rows("agent.call")]
    assert results == ["not_found", "not_found", "rate_limited"]


async def test_unknown_tool_name_never_reaches_the_audit(mcp_app: FastAPI) -> None:
    name = "herramienta_inventada_" + "z" * 90  # 112 caracteres: no se rechaza por largo
    async with mcp_local(mcp_app, await new_token("root")) as c:
        res = await c.call_tool(name, {})
    assert res.structured_content == {"code": "not_found", "info": {}}
    (row,) = await audit_rows("agent.call")
    assert row["details"]["tool"] == "unknown"
    assert row["details"]["agent"]["tool"] == "unknown"
    assert "inventada" not in json.dumps(row["details"])


async def test_over_long_tool_names_are_rejected_without_echo(mcp_app: FastAPI) -> None:
    name = "a" * 129
    async with mcp_local(mcp_app, await new_token("root")) as c:
        res = await c.call_tool(name, {})
        huge = await c.call_tool("b" * 200_000, {})
    for r in (res, huge):
        assert r.is_error and r.structured_content is not None
        assert r.structured_content["code"] == "invalid_input"
        assert "aaaa" not in json.dumps(r.structured_content)
    rows = await audit_rows("agent.call")
    assert len(rows) == 2  # cuentan en el tope y se auditan, pero sin el nombre
    assert all(len(json.dumps(r["details"])) < 1000 for r in rows)
    assert {r["details"]["tool"] for r in rows} == {"unknown"}


def test_agent_actor_caps_the_tool_name() -> None:
    actor = AgentActor(uuid.uuid4(), "t", tool="x" * 5000)
    assert actor.as_details()["tool"] == "x" * 64


# --- F6: `truncated` de search_entities ----------------------------------------------------------


async def test_search_truncated_ignores_cases_without_agent_access(
    mcp_app: FastAPI, make_user: MakeUser
) -> None:
    ana = await make_user("ana")
    hidden, hidden_g = await new_case(ana, "Oculto", agent_access=False)
    await add_entities(
        ana, hidden_g,
        [{"type_id": "rastro.Domain", "value": f"secreto{i}.example"} for i in range(3)],
    )  # fmt: skip
    _, vis_g = await new_case(ana, "Visible")
    await add_entities(ana, vis_g, [{"type_id": "rastro.Domain", "value": "otro.example"}])
    raw = await new_token("ana")
    for args in ({"q": "secreto", "limit": 1}, {"q": "secreto", "limit": 1, "case_id": hidden},
                 {"q": "secreto", "limit": 2, "graph_id": hidden_g}):  # fmt: skip
        res = await call(mcp_app, raw, "search_entities", args)
        assert not res.is_error, res.structured_content
        assert res.structured_content == {"hits": [], "truncated": False}, args
    await ana.aclose()


async def test_search_truncated_still_counts_visible_hits(
    mcp_app: FastAPI, make_user: MakeUser
) -> None:
    ana = await make_user("ana")
    _, gid = await new_case(ana)
    await add_entities(
        ana, gid, [{"type_id": "rastro.Domain", "value": f"visible{i}.example"} for i in range(3)]
    )
    res = await call(mcp_app, await new_token("ana"), "search_entities",
                     {"q": "visible", "limit": 2})  # fmt: skip
    assert len(res.structured_content["hits"]) == 2
    assert res.structured_content["truncated"] is True
    await ana.aclose()


# --- F7: paginación de list_cases ------------------------------------------------------------


async def test_list_cases_pages_never_reveal_hidden_cases(
    mcp_app: FastAPI, make_user: MakeUser
) -> None:
    ana = await make_user("ana")
    await new_case(ana, "Primero")
    for i in range(3):
        await new_case(ana, f"Oculto {i}", agent_access=False)
    await new_case(ana, "Segundo")
    raw = await new_token("ana")
    async with mcp_http(mcp_app, raw) as c:
        page = await c.call_tool("list_cases", {"limit": 1})
        first = page.structured_content
        assert [x["name"] for x in first["cases"]] == ["Segundo"]
        assert first["truncated"] is True and first["next_cursor"]
        page = await c.call_tool("list_cases", {"cursor": first["next_cursor"]})
        second = page.structured_content
        both = await c.call_tool("list_cases", {"limit": 2})
    # la página siguiente trae el siguiente caso visible, sin páginas vacías por los ocultos
    assert [x["name"] for x in second["cases"]] == ["Primero"]
    assert second["truncated"] is False and second["next_cursor"] is None
    assert [x["name"] for x in both.structured_content["cases"]] == ["Segundo", "Primero"]
    assert both.structured_content["truncated"] is False
    await ana.aclose()


# --- F9: add_entities solo añade --------------------------------------------------------------


async def _entity(eid: str) -> dict[str, Any]:
    async with get_engine().connect() as conn:
        row = (
            await conn.execute(
                text("SELECT type_id, properties FROM entities WHERE id = :i"), {"i": eid}
            )
        ).one()
    return {"type_id": row.type_id, "properties": dict(row.properties)}


async def test_add_entities_never_overwrites_properties_or_type(
    mcp_app: FastAPI, make_user: MakeUser
) -> None:
    ana = await make_user("ana")
    _, gid = await new_case(ana)
    (old,) = await add_entities(
        ana, gid,
        [{"type_id": "rastro.DNSName", "value": "victima.example",
          "properties": {"registrant": "Real Org"}}],
    )  # fmt: skip
    raw = await new_token("ana", "read_write")
    body = {
        "graph_id": gid,
        "entities": [
            {"type_id": "rastro.Domain", "value": "victima.example",
             "properties": {"registrant": "Attacker Org", "country": "ES"}},
            {"type_id": "rastro.Domain", "value": "nueva.example", "properties": {"a": "1"}},
            {"type_id": "rastro.Domain", "value": "nueva.example", "properties": {"a": "2"}},
        ],
    }  # fmt: skip
    res = await call(mcp_app, raw, "add_entities", body)
    assert not res.is_error, res.structured_content
    first, new, again = res.structured_content["entities"]
    assert first == {"index": 0, "id": old, "merged": True, "merged_existing": True,
                     "ignored_properties": ["registrant"]}  # fmt: skip
    assert new["merged"] is False and new["merged_existing"] is False
    assert new["ignored_properties"] == []
    # la segunda del lote se funde con la primera (nueva), no con algo que ya había
    assert again["id"] == new["id"] and again["merged"] is True
    assert again["merged_existing"] is False and again["ignored_properties"] == ["a"]
    after = await _entity(old)
    assert after["type_id"] == "rastro.DNSName"  # no cambia de tipo
    assert after["properties"]["registrant"] == "Real Org"  # no se sobrescribe
    assert after["properties"]["country"] == "ES"  # lo nuevo sí se añade
    assert (await _entity(new["id"]))["properties"]["a"] == "1"
    assert await count("SELECT count(*) FROM entity_history") == 0  # nada que deshacer
    await ana.aclose()


# --- F12: op_id del agente en su propio espacio ----------------------------------------------


async def test_agent_op_id_cannot_take_an_existing_op_id(
    mcp_app: FastAPI, make_user: MakeUser
) -> None:
    ana = await make_user("ana")
    _, gid = await new_case(ana)
    taken = str(uuid.uuid4())
    state = (await ana.get(f"/api/graphs/{gid}/state")).json()
    r = await ana.post(
        f"/api/graphs/{gid}/ops",
        json={"base_version": state["version"], "ops": [{
            "op_id": taken, "type": "add_entities",
            "payload": {"entities": [{"tmp_id": "t", "type_id": "rastro.Domain",
                                      "value": "humano.example"}]}}]},
    )  # fmt: skip
    assert r.status_code == 200, r.text
    raw = await new_token("ana", "read_write")
    body = {"graph_id": gid, "op_id": taken,
            "entities": [{"type_id": "rastro.Domain", "value": "agente.example"}]}  # fmt: skip
    first = await call(mcp_app, raw, "add_entities", body)
    again = await call(mcp_app, raw, "add_entities", body)
    assert not first.is_error, first.structured_content
    assert first.structured_content == again.structured_content  # idempotente para el agente
    values = await count(
        "SELECT count(*) FROM entities WHERE graph_id = :g AND value = 'agente.example'", g=gid
    )
    assert values == 1  # no se tomó como repetición de la operación humana
    rows = await count(
        "SELECT count(*) FROM graph_ops WHERE graph_id = :g AND op_id = :o", g=gid, o=taken
    )
    assert rows == 1  # la del humano; la del agente se guarda con otro id
    other = await new_token("ana", "read_write")
    third = await call(mcp_app, other, "add_entities", {**body, "entities": [
        {"type_id": "rastro.Domain", "value": "otro-token.example"}]})  # fmt: skip
    assert not third.is_error
    assert (
        await count(
            "SELECT count(*) FROM entities WHERE graph_id = :g AND value = 'otro-token.example'",
            g=gid,
        )
        == 1
    )  # otro token, otro espacio: no reutiliza la del primero
    await ana.aclose()
