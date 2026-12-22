"""Herramientas de lectura `list_cases`, `search_entities` y `list_transforms` por un cliente MCP
real por HTTP (F7 · E4; docs/api/F7-mcp.md §4.1, §4.3 y §4.5)."""

from typing import Any

from fastapi import FastAPI
from mcp_support import (
    MakeUser,
    add_entities,
    audit_rows,
    mcp_http,
    new_case,
    new_token,
    user_id,
)


async def _call(app: FastAPI, raw: str, tool: str, args: dict[str, Any]) -> Any:
    async with mcp_http(app, raw) as c:
        return await c.call_tool(tool, args)


async def test_list_cases_only_shows_own_cases(mcp_app: FastAPI, make_user: MakeUser) -> None:
    ana = await make_user("ana", "analyst")
    beto = await make_user("beto", "viewer")
    own, own_g = await new_case(ana, "De Ana")
    await new_case(ana, "Solo de Ana")
    r = await ana.put(f"/api/cases/{own}/members/{await user_id('beto')}", json={"role": "viewer"})
    assert r.status_code in (200, 201), r.text
    res = await _call(mcp_app, await new_token("beto"), "list_cases", {})
    assert not res.is_error, res.content
    cases = res.structured_content["cases"]
    assert [c["name"] for c in cases] == ["De Ana"]
    case = cases[0]
    assert case["my_role"] == "viewer" and case["status"] == "open"
    assert case["legal_basis"] == "internal_security" and case["retention_until"] == "2099-01-01"
    assert case["graphs"] == [{"id": own_g, "name": case["graphs"][0]["name"], "version": 0}]
    assert res.structured_content["truncated"] is False
    (row,) = await audit_rows("agent.call")
    assert row["actor_kind"] == "agent" and row["details"]["counts"] == {"cases": 1}
    await ana.aclose()
    await beto.aclose()


async def test_admin_sees_every_case_and_status_filter(
    mcp_app: FastAPI, make_user: MakeUser
) -> None:
    ana = await make_user("ana")
    cid, _ = await new_case(ana, "Cerrado")
    await new_case(ana, "Abierto")
    r = await ana.patch(f"/api/cases/{cid}", json={"status": "closed"})
    assert r.status_code == 200, r.text
    raw = await new_token("root")
    names = lambda res: sorted(c["name"] for c in res.structured_content["cases"])  # noqa: E731
    assert names(await _call(mcp_app, raw, "list_cases", {})) == ["Abierto"]
    assert names(await _call(mcp_app, raw, "list_cases", {"status": "closed"})) == ["Cerrado"]
    every = await _call(mcp_app, raw, "list_cases", {"status": "all"})
    assert names(every) == ["Abierto", "Cerrado"]
    assert all(c["my_role"] is None for c in every.structured_content["cases"])
    await ana.aclose()


async def test_list_cases_cursor_walks_everything_once(
    mcp_app: FastAPI, make_user: MakeUser
) -> None:
    ana = await make_user("ana")
    for i in range(5):
        await new_case(ana, f"Caso {i}")
    raw = await new_token("ana")
    seen: list[str] = []
    last = ""
    args: dict[str, Any] = {"limit": 2}
    async with mcp_http(mcp_app, raw) as c:
        while True:
            res = await c.call_tool("list_cases", args)
            assert not res.is_error, res.content
            seen += [x["name"] for x in res.structured_content["cases"]]
            if not res.structured_content["next_cursor"]:
                break
            assert res.structured_content["truncated"] is True
            last = res.structured_content["next_cursor"]
            args = {"cursor": last}
        bad = await c.call_tool("list_cases", {"cursor": last + "A"})
        empty = await c.call_tool("list_cases", {"cursor": ""})  # vacío: no es un cursor emitido
        text_limit = await c.call_tool("list_cases", {"limit": "5"})  # el esquema dice entero
    assert sorted(seen) == [f"Caso {i}" for i in range(5)] and len(seen) == 5
    assert bad.structured_content["code"] == "invalid_cursor"
    assert empty.structured_content["code"] == "invalid_cursor"
    assert text_limit.structured_content["code"] == "invalid_input"
    await ana.aclose()


async def test_cursor_of_another_token_or_tool_is_rejected(
    mcp_app: FastAPI, make_user: MakeUser
) -> None:
    ana = await make_user("ana")
    for i in range(3):
        await new_case(ana, f"Caso {i}")
    first = await _call(mcp_app, await new_token("ana"), "list_cases", {"limit": 1})
    cur = first.structured_content["next_cursor"]
    other = await _call(mcp_app, await new_token("ana"), "list_cases", {"cursor": cur})
    assert other.structured_content["code"] == "invalid_cursor"
    await ana.aclose()


async def test_search_entities_scoped_audited_and_without_q(
    mcp_app: FastAPI, make_user: MakeUser
) -> None:
    ana = await make_user("ana")
    eva = await make_user("eva")
    _, gid = await new_case(ana, "De Ana")
    _, other_g = await new_case(eva, "De Eva")
    await add_entities(ana, gid, [{"type_id": "rastro.Domain", "value": "objetivo.example"}])
    await add_entities(eva, other_g, [{"type_id": "rastro.Domain", "value": "objetivo.example"}])
    res = await _call(mcp_app, await new_token("ana"), "search_entities", {"q": "objetivo"})
    assert not res.is_error, res.content
    hits = res.structured_content["hits"]
    assert len(hits) == 1 and hits[0]["graph_id"] == gid
    assert hits[0]["untrusted"] == {"value": "objetivo.example"}
    assert "value" not in hits[0]
    (search,) = await audit_rows("search.global")
    assert search["actor_kind"] == "agent" and "q" not in search["details"]
    (call,) = await audit_rows("agent.call")
    assert "objetivo" not in str(call["details"])
    await ana.aclose()
    await eva.aclose()


async def test_search_filters_and_invalid_input(mcp_app: FastAPI, make_user: MakeUser) -> None:
    ana = await make_user("ana")
    _, g1 = await new_case(ana, "Uno")
    _, g2 = await new_case(ana, "Dos")
    await add_entities(ana, g1, [{"type_id": "rastro.Domain", "value": "alfa.example"}])
    await add_entities(ana, g2, [{"type_id": "rastro.Domain", "value": "alfa2.example"}])
    raw = await new_token("ana")
    res = await _call(mcp_app, raw, "search_entities", {"q": "alfa", "graph_id": g2})
    assert [h["graph_id"] for h in res.structured_content["hits"]] == [g2]
    short = await _call(mcp_app, raw, "search_entities", {"q": "al"})
    assert short.structured_content["code"] == "invalid_input"
    nul = await _call(mcp_app, raw, "search_entities", {"q": "alf\x00a"})
    assert nul.structured_content["code"] == "invalid_input"
    await ana.aclose()


async def test_list_transforms_for_type(mcp_app: FastAPI, make_user: MakeUser) -> None:
    ana = await make_user("ana")
    res = await _call(
        mcp_app, await new_token("ana"), "list_transforms", {"for_type": "rastro.Domain"}
    )
    assert not res.is_error, res.content
    items = {t["id"]: t for t in res.structured_content["transforms"]}
    dns = items["core.dns.domain_to_ipv4"]  # sobre DNSName: aplica a Domain por herencia
    assert dns["needs_approval"] is False and dns["approval_reasons"] == []
    assert dns["settings"] == []  # `resolver` es admin_only: no se publica
    assert dns["personal_data"] is False and dns["active"] is False
    assert dns["needs_api_key"] is False
    phone = await _call(
        mcp_app, await new_token("ana"), "list_transforms", {"for_type": "rastro.PhoneNumber"}
    )
    parse = {t["id"]: t for t in phone.structured_content["transforms"]}["core.phone.parse"]
    assert parse["needs_approval"] is True and "personal_data" in parse["approval_reasons"]
    ips = await _call(
        mcp_app, await new_token("ana"), "list_transforms", {"for_type": "rastro.IPv4Address"}
    )
    keyed = [t for t in ips.structured_content["transforms"] if t["needs_api_key"]]
    assert keyed  # una sola regla (core/transforms/confirm.py): gastar clave es «quota»
    for t in keyed:
        assert "quota" in t["approval_reasons"] and "api_key" not in t["approval_reasons"]
    unknown = await _call(
        mcp_app, await new_token("ana"), "list_transforms", {"for_type": "rastro.NoExiste"}
    )
    assert unknown.structured_content["code"] == "unknown_type"
    await ana.aclose()
