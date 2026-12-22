"""`add_entities`, `add_link` y `annotate` por un cliente MCP real (F7 · E5; docs/api/F7-mcp.md
§4.9 a §4.11): solo con `read_write`, todo o nada, solo añaden, como agente y auditadas."""

import uuid
from typing import Any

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
    user_id,
)

WRITE_TOOLS = ("add_entities", "add_link", "annotate", "run_transform", "run_machine")


def _ent(value: str, type_id: str = "rastro.Domain", **kw: Any) -> dict[str, Any]:
    return {"type_id": type_id, "value": value, **kw}


async def _entities(gid: str) -> int:
    return await count("SELECT count(*) FROM entities WHERE graph_id = :g", g=gid)


async def test_read_token_gets_scope_insufficient_on_every_write_tool(
    mcp_app: FastAPI, make_user: MakeUser
) -> None:
    ana = await make_user("ana")
    _, gid = await new_case(ana)
    (eid,) = await add_entities(ana, gid, [_ent("a.example")])
    args: dict[str, dict[str, Any]] = {
        "add_entities": {"graph_id": gid, "entities": [_ent("b.example")]},
        "add_link": {"graph_id": gid, "source_id": eid, "target_id": eid},
        "annotate": {"graph_id": gid, "entity_id": eid, "note": "hola"},
        "run_transform": {
            "graph_id": gid, "transform_id": "core.dns.domain_to_ipv4", "entity_ids": [eid],
        },
        "run_machine": {
            "graph_id": gid, "machine_ref": "core.domain_footprint", "entity_ids": [eid],
        },
    }  # fmt: skip
    async with mcp_http(mcp_app, await new_token("ana", "read")) as c:
        for name in WRITE_TOOLS:
            res = await c.call_tool(name, args[name])
            assert res.structured_content == {"code": "scope_insufficient", "info": {}}, name
    assert await _entities(gid) == 1
    assert await count("SELECT count(*) FROM agent_requests") == 0
    await ana.aclose()


async def test_add_entities_merges_is_idempotent_and_audited(
    mcp_app: FastAPI, make_user: MakeUser
) -> None:
    ana = await make_user("ana")
    cid, gid = await new_case(ana)
    (old,) = await add_entities(ana, gid, [_ent("ya.example")])
    raw = await new_token("ana", "read_write")
    op_id = str(uuid.uuid4())
    body = {
        "graph_id": gid,
        "op_id": op_id,
        "entities": [_ent("nuevo.example", properties={"fuente": "agente", "n": 3}),
                     _ent("ya.example")],
    }  # fmt: skip
    async with mcp_http(mcp_app, raw) as c:
        first = await c.call_tool("add_entities", body)
        again = await c.call_tool("add_entities", body)
    assert not first.is_error, first.structured_content
    out = first.structured_content
    assert [e["index"] for e in out["entities"]] == [0, 1]
    assert out["entities"][0]["merged"] is False
    assert out["entities"][1] == {
        "index": 1,
        "id": old,
        "merged": True,
        "merged_existing": True,
        "ignored_properties": [],
    }
    assert again.structured_content == out  # mismo op_id: no duplica
    assert await _entities(gid) == 2
    assert await count(
        "SELECT count(*) FROM graph_ops WHERE graph_id = :g AND author_kind = 'agent'"
        " AND author = 'agent:ana'", g=gid,
    ) == 1  # fmt: skip
    ops_rows = [r for r in await audit_rows("graph.ops") if r["details"].get("agent")]
    assert len(ops_rows) == 2  # la segunda llamada no aplica nada, pero se audita
    ops_row = ops_rows[0]
    assert ops_row["actor_kind"] == "agent" and str(ops_row["case_id"]) == cid
    assert ops_row["details"]["agent"]["tool"] == "add_entities"
    calls = await audit_rows("agent.call")
    assert [r["details"]["result"] for r in calls] == ["ok", "ok"]
    assert all(r["actor_kind"] == "agent" for r in calls)
    assert calls[0]["details"]["counts"] == {"entities": 2, "merged": 1}
    assert "nuevo.example" not in str(calls)  # nunca valores en agent.call
    await ana.aclose()


async def test_add_entities_caps_and_unknown_type_never_write_partially(
    mcp_app: FastAPI, make_user: MakeUser
) -> None:
    ana = await make_user("ana")
    _, gid = await new_case(ana)
    raw = await new_token("ana", "read_write")
    many = [_ent(f"h{i}.example") for i in range(501)]
    bad_type = [_ent("ok.example"), _ent("x", type_id="rastro.NoExiste")]
    long_value = [_ent("ok.example"), _ent("v" * 1001)]
    too_many_props = [_ent("p.example", properties={f"k{i}": i for i in range(51)})]
    async with mcp_http(mcp_app, raw) as c:
        over = await c.call_tool("add_entities", {"graph_id": gid, "entities": many})
        unknown = await c.call_tool("add_entities", {"graph_id": gid, "entities": bad_type})
        long_ = await c.call_tool("add_entities", {"graph_id": gid, "entities": long_value})
        props = await c.call_tool("add_entities", {"graph_id": gid, "entities": too_many_props})
        empty = await c.call_tool("add_entities", {"graph_id": gid, "entities": []})
    assert over.structured_content["code"] == "invalid_input"
    assert unknown.structured_content == {"code": "unknown_type", "info": {"index": 1}}
    for r in (long_, props, empty):
        assert r.structured_content["code"] == "invalid_input"
    assert "v" * 50 not in str(long_.structured_content)  # sin citar la entrada
    assert await _entities(gid) == 0
    await ana.aclose()


async def test_add_link_same_graph_only(mcp_app: FastAPI, make_user: MakeUser) -> None:
    ana = await make_user("ana")
    _, gid = await new_case(ana)
    _, other_g = await new_case(ana, "Otro")
    a, b = await add_entities(ana, gid, [_ent("a.example"), _ent("1.2.3.4", "rastro.IPv4Address")])
    (foreign,) = await add_entities(ana, other_g, [_ent("f.example")])
    raw = await new_token("ana", "read_write")
    async with mcp_http(mcp_app, raw) as c:
        ok = await c.call_tool(
            "add_link", {"graph_id": gid, "source_id": a, "target_id": b, "label": "resuelve"}
        )
        cross = await c.call_tool(
            "add_link", {"graph_id": gid, "source_id": a, "target_id": foreign}
        )
        ghost = await c.call_tool(
            "add_link", {"graph_id": gid, "source_id": a, "target_id": str(uuid.uuid4())}
        )
    assert not ok.is_error, ok.structured_content
    assert ok.structured_content["version"] >= 2
    link = await count(
        "SELECT count(*) FROM links WHERE id = :i", i=ok.structured_content["link_id"]
    )
    assert link == 1
    assert cross.structured_content == {"code": "not_found", "info": {}}
    assert ghost.structured_content == {"code": "not_found", "info": {}}
    assert await count("SELECT count(*) FROM links WHERE graph_id = :g", g=other_g) == 0
    await ana.aclose()


async def test_annotate_appends_and_keeps_others_note(
    mcp_app: FastAPI, make_user: MakeUser
) -> None:
    ana = await make_user("ana")
    _, gid = await new_case(ana)
    (eid,) = await add_entities(ana, gid, [_ent("n.example", note="Nota de Ana", bookmark="red")])
    raw = await new_token("ana", "read_write")
    async with mcp_local(mcp_app, raw) as c:  # también en el mismo proceso
        res = await c.call_tool("annotate", {"graph_id": gid, "entity_id": eid, "note": "visto"})
        unmark = await c.call_tool(
            "annotate", {"graph_id": gid, "entity_id": eid, "bookmark": None}
        )
        long_ = await c.call_tool(
            "annotate", {"graph_id": gid, "entity_id": eid, "note": "x" * 2001}
        )
        nothing = await c.call_tool("annotate", {"graph_id": gid, "entity_id": eid})
        bad_color = await c.call_tool(
            "annotate", {"graph_id": gid, "entity_id": eid, "bookmark": "fucsia"}
        )
    assert not res.is_error, res.structured_content
    assert res.structured_content["untrusted"]["note"] == "Nota de Ana\n\n[agente] visto"
    assert res.structured_content["bookmark"] == "red"
    assert unmark.structured_content["bookmark"] is None
    for r in (long_, nothing, bad_color):
        assert r.structured_content["code"] == "invalid_input"
    state = (await ana.get(f"/api/graphs/{gid}/state")).json()
    [ent] = state["entities"]
    assert ent["note"] == "Nota de Ana\n\n[agente] visto" and ent["bookmark"] is None
    await ana.aclose()


async def test_annotate_note_cap_of_the_graph(mcp_app: FastAPI, make_user: MakeUser) -> None:
    ana = await make_user("ana")
    _, gid = await new_case(ana)
    (eid,) = await add_entities(ana, gid, [_ent("n.example", note="y" * 99_995)])
    res = await call(
        mcp_app, await new_token("ana", "read_write"), "annotate",
        {"graph_id": gid, "entity_id": eid, "note": "demasiado"},
    )  # fmt: skip
    assert res.structured_content == {"code": "note_too_long", "info": {}}
    await ana.aclose()


async def test_write_permissions(mcp_app: FastAPI, make_user: MakeUser) -> None:
    ana, bea = await make_user("ana"), await make_user("bea")
    cid, gid = await new_case(ana)
    _, off_g = await new_case(ana, "Sin agente", agent_access=False)
    (eid,) = await add_entities(ana, gid, [_ent("p.example")])
    r = await ana.put(f"/api/cases/{cid}/members/{await user_id('bea')}", json={"role": "viewer"})
    assert r.status_code == 200, r.text
    body = {"graph_id": gid, "entities": [_ent("q.example")]}
    stranger = await make_user("carla")
    viewer = await call(mcp_app, await new_token("bea", "read_write"), "add_entities", body)
    foreign = await call(mcp_app, await new_token("carla", "read_write"), "add_entities", body)
    disabled = await call(
        mcp_app, await new_token("ana", "read_write"), "add_entities",
        {"graph_id": off_g, "entities": [_ent("q.example")]},
    )  # fmt: skip
    assert viewer.structured_content == {"code": "forbidden", "info": {}}
    assert foreign.structured_content == {"code": "not_found", "info": {}}
    assert disabled.structured_content == {"code": "agent_access_disabled", "info": {}}
    r = await ana.patch(f"/api/cases/{cid}", json={"status": "closed"})
    assert r.status_code == 200, r.text
    closed = await call(
        mcp_app, await new_token("ana", "read_write"), "annotate",
        {"graph_id": gid, "entity_id": eid, "note": "x"},
    )  # fmt: skip
    assert closed.structured_content == {"code": "case_closed", "info": {}}
    assert await _entities(gid) == 1
    for c in (ana, bea, stranger):
        await c.aclose()
