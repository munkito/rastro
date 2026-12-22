"""Pruebas de contrato de las respuestas (F7 · E7; docs/api/F7-mcp.md §2 y §3).

Cada herramienta se llama una vez con éxito por un cliente MCP real y su `structuredContent` se
valida contra el `outputSchema` que publica; el bloque de texto lleva el mismo JSON tras el
aviso fijo. Y cada una, con una propiedad de más, da `invalid_input` sin devolver lo enviado.
"""

import json
from typing import Any

import jsonschema
import pytest
from contract_table import CONTRACT
from fastapi import FastAPI
from mcp_support import MakeUser, add_entities, mcp_http, new_case, new_token

from rastro_mcp.envelope import UNTRUSTED_NOTICE

PROBE = "valor-que-no-debe-volver-7f3a"


def _check(tool: Any, res: Any) -> dict[str, Any]:
    assert not res.is_error, (tool.name, res.structured_content)
    out: dict[str, Any] = res.structured_content
    jsonschema.validate(out, tool.output_schema, cls=jsonschema.Draft202012Validator)
    texts = [b.text for b in res.content if getattr(b, "type", "") == "text"]
    assert texts, tool.name
    head, _, body = texts[0].partition("\n")
    assert head == UNTRUSTED_NOTICE, tool.name
    assert json.loads(body) == out, tool.name
    return out


async def test_every_tool_answers_with_its_published_output_schema(
    mcp_app: FastAPI, make_user: MakeUser
) -> None:
    ana = await make_user("ana")
    cid, gid = await new_case(ana)
    dom, phone = await add_entities(
        ana,
        gid,
        [
            {"type_id": "rastro.Domain", "value": "ejemplo.com"},
            {"type_id": "rastro.PhoneNumber", "value": "+34600111222"},
        ],
    )
    raw = await new_token("ana", "read_write")
    async with mcp_http(mcp_app, raw) as c:
        tools = {t.name: t for t in (await c.list_tools()).tools}

        async def ok(name: str, args: dict[str, Any]) -> dict[str, Any]:
            return _check(tools[name], await c.call_tool(name, args))

        assert (await ok("list_cases", {}))["cases"][0]["id"] == cid
        await ok("get_graph_summary", {"graph_id": gid})
        hits = await ok("search_entities", {"q": "ejemplo", "case_id": cid})
        assert [h["entity_id"] for h in hits["hits"]] == [dom]
        await ok("list_transforms", {"for_type": "rastro.PhoneNumber", "graph_id": gid})
        added = await ok(
            "add_entities",
            {"graph_id": gid, "entities": [{"type_id": "rastro.Domain", "value": "otro.com"}]},
        )
        new_id = added["entities"][0]["id"]
        await ok("add_link", {"graph_id": gid, "source_id": dom, "target_id": new_id})
        await ok("annotate", {"graph_id": gid, "entity_id": dom, "note": "revisar"})
        entity = await ok("get_entity", {"graph_id": gid, "entity_id": dom})
        assert entity["neighbors"][0]["direction"] == "out"
        proposed = await ok(
            "run_transform",
            {"graph_id": gid, "transform_id": "core.phone.parse", "entity_ids": [phone]},
        )
        assert proposed["status"] == "pending_approval"
        await ok("get_agent_request", {"request_id": proposed["request_id"]})
        machine = await ok(
            "run_machine",
            {"graph_id": gid, "machine_ref": "core.domain_footprint", "entity_ids": [dom]},
        )
        await ok("get_agent_request", {"request_id": machine["request_id"]})
        exported = await ok("export_graph", {"graph_id": gid, "format": "core.graphml"})
        assert exported["encoding"] == "text" and exported["entities"] == 3
    await ana.aclose()


# una entrada válida mínima por herramienta (ids inventados: la validación va antes)
_ID = "00000000-0000-4000-8000-000000000001"
VALID: dict[str, dict[str, Any]] = {
    "list_cases": {},
    "get_graph_summary": {"graph_id": _ID},
    "search_entities": {"q": "ejemplo"},
    "get_entity": {"graph_id": _ID, "entity_id": _ID},
    "list_transforms": {"for_type": "rastro.Domain"},
    "run_transform": {"graph_id": _ID, "transform_id": "core.phone.parse", "entity_ids": [_ID]},
    "run_machine": {"graph_id": _ID, "machine_ref": "core.domain_footprint", "entity_ids": [_ID]},
    "get_agent_request": {"request_id": _ID},
    "add_entities": {"graph_id": _ID, "entities": [{"type_id": "rastro.Domain", "value": "a.com"}]},
    "add_link": {"graph_id": _ID, "source_id": _ID, "target_id": _ID},
    "annotate": {"graph_id": _ID, "entity_id": _ID, "note": "x"},
    "export_graph": {"graph_id": _ID, "format": "core.graphml"},
}


# el texto libre de cada herramienta donde se prueba el NUL
NUL_FIELD = {
    "list_cases": "cursor",
    "search_entities": "q",
    "get_entity": "cursor",
    "list_transforms": "for_type",
    "run_transform": "transform_id",
    "run_machine": "machine_ref",
    "add_entities": "entities",
    "add_link": "label",
    "annotate": "note",
    "export_graph": "format",
}


def test_every_tool_has_a_valid_example() -> None:
    assert set(VALID) == set(CONTRACT)


@pytest.mark.parametrize("bad", ["extra", "missing", "nul"])
async def test_invalid_input_never_echoes_what_was_sent(mcp_app: FastAPI, bad: str) -> None:
    """§2 y §3: `invalid_input` con `info.errors` `[{loc, msg}]`, sin lo enviado, en todas."""
    raw = await new_token("root", "read_write")
    async with mcp_http(mcp_app, raw) as c:
        for name, args in VALID.items():
            if bad == "extra":
                sent = {**args, "sobra": PROBE}
            elif bad == "missing":
                if not CONTRACT[name].required:
                    continue
                sent = {k: v for k, v in args.items() if k not in CONTRACT[name].required}
                sent["sobra"] = PROBE
            else:  # un NUL en un texto (las que no tienen texto libre se saltan)
                if name not in NUL_FIELD:
                    continue
                key = NUL_FIELD[name]
                value: Any = PROBE + "\x00"
                if name == "add_entities":
                    value = [{"type_id": "rastro.Domain", "value": value}]
                sent = {**args, key: value}
            res = await c.call_tool(name, sent)
            assert res.is_error, (name, bad)
            sc = res.structured_content
            assert sc["code"] == "invalid_input", (name, bad, sc)
            errors = sc["info"]["errors"]
            assert errors and all(set(e) == {"loc", "msg"} for e in errors), (name, errors)
            dumped = json.dumps(sc) + "".join(getattr(b, "text", "") for b in res.content)
            assert PROBE not in dumped, (name, bad)
