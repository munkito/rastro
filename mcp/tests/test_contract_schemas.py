"""Pruebas de contrato: lo que publica `tools/list` frente a docs/api/F7-mcp.md (F7 · E7).

Se lee la lista por un cliente MCP real del SDK (Streamable HTTP sobre la app con `/mcp`) y se
compara cada herramienta con la tabla de `contract_table.py`, copiada del documento.
"""

from typing import Any

import httpx
import pytest
from contract_table import BOUNDS, CONTRACT, OUT_ENUMS, UUID_INPUTS, Contract
from fastapi import FastAPI
from mcp_support import BASE, mcp_http, new_token

JsonSchema = dict[str, Any]


_LISTED: dict[str, Any] = {}  # la lista no cambia entre pruebas: se pide una vez


@pytest.fixture
async def tools(mcp_app: FastAPI) -> dict[str, Any]:
    if not _LISTED:
        async with mcp_http(mcp_app, await new_token("root", "read_write")) as c:
            _LISTED.update({t.name: t for t in (await c.list_tools()).tools})
    return _LISTED


def _deref(root: JsonSchema, node: JsonSchema) -> JsonSchema:
    """Sigue `$ref` y quita el `null` de un `anyOf` opcional (`X | None`)."""
    while True:
        if "$ref" in node:
            name = node["$ref"].rsplit("/", 1)[-1]
            node = root["$defs"][name]
            continue
        options = [o for o in node.get("anyOf", []) if o.get("type") != "null"]
        if "anyOf" in node and len(options) == 1:
            node = {**{k: v for k, v in node.items() if k != "anyOf"}, **options[0]}
            continue
        return node


def _at(root: JsonSchema, path: str) -> JsonSchema:
    """El subesquema en `path` (`a[].b`: la propiedad `b` de los elementos de la lista `a`)."""
    node = _deref(root, root)
    for part in path.split("."):
        many = part.endswith("[]")
        node = _deref(root, node["properties"][part.removesuffix("[]")])
        if many:
            assert node.get("type") == "array", (path, node)
            node = _deref(root, node["items"])
    return node


def _props(root: JsonSchema, path: str = "") -> set[str]:
    node = _at(root, path) if path else _deref(root, root)
    return set(node.get("properties", {}))


def test_publishes_exactly_the_documented_tools(tools: dict[str, Any]) -> None:
    assert set(tools) == set(CONTRACT)


def _input_matches(tools: dict[str, Any], name: str) -> None:
    contract: Contract = CONTRACT[name]
    schema = tools[name].input_schema
    assert schema["type"] == "object"
    assert _props(schema) == contract.input
    assert set(schema.get("required", [])) == contract.required
    for key, expected in contract.nested.items():
        if key.startswith("in:"):
            assert _props(schema, key.removeprefix("in:")) == expected, key


def _input_is_closed(tools: dict[str, Any], name: str) -> None:
    """§2: objetos con `additionalProperties: false`, también los anidados (p. ej. entidades)."""
    schema = tools[name].input_schema
    objects = [schema, *schema.get("$defs", {}).values()]
    closed = [o for o in objects if o.get("type") == "object" and "properties" in o]
    assert closed and all(o.get("additionalProperties") is False for o in closed)


def _ids_and_texts(tools: dict[str, Any], name: str) -> None:
    """§2: los ids son UUID; los textos tienen longitud acotada y no admiten NUL."""
    schema = tools[name].input_schema

    def walk(node: JsonSchema, where: str) -> None:
        node = _deref(schema, node)
        if node.get("type") == "string" and "enum" not in node and "const" not in node:
            if node.get("format") == "uuid":
                return
            assert "maxLength" in node, where
            pattern = node.get("pattern")
            assert pattern is not None and ("\\x00" in pattern or pattern == "^[a-z0-9_.]+$"), where
        for key, sub in node.get("properties", {}).items():
            if key in UUID_INPUTS:
                assert _deref(schema, sub).get("format") == "uuid", f"{where}.{key}"
            walk(sub, f"{where}.{key}")
        for child in ("items", "additionalProperties"):
            if isinstance(node.get(child), dict):
                walk(node[child], f"{where}[{child}]")
        for option in node.get("anyOf", []):
            walk(option, where)

    walk(schema, name)


def test_input_limits_match_the_contract(tools: dict[str, Any]) -> None:
    for name, path in sorted(BOUNDS):
        schema = tools[name].input_schema
        *parents, leaf = path.split(".")
        parent = _at(schema, ".".join(parents)) if parents else _deref(schema, schema)
        raw = parent["properties"][leaf]
        node = _deref(schema, raw)
        for key, expected in BOUNDS[(name, path)].items():
            got = raw.get(key, node.get(key))  # `default` va junto al `$ref`/`anyOf`, no dentro
            if key == "enum" and got is None and "const" in node:
                got = [node["const"]]
            assert got == expected, (name, path, key, got)


def _output_matches(tools: dict[str, Any], name: str) -> None:
    contract = CONTRACT[name]
    schema = tools[name].output_schema
    assert schema is not None and schema["type"] == "object"
    assert _props(schema) == contract.output
    for key, expected in contract.nested.items():
        if not key.startswith("in:"):
            assert _props(schema, key) == expected, key


def test_output_enums_match_the_contract(tools: dict[str, Any]) -> None:
    for name, path in sorted(OUT_ENUMS):
        node = _at(tools[name].output_schema, path)
        values = node.get("enum", [node["const"]] if "const" in node else None)
        assert values == OUT_ENUMS[(name, path)]


def _annotations_match(tools: dict[str, Any], name: str) -> None:
    """F7-PLAN §1.3: `readOnlyHint` en las que leen, nunca destructivas, `openWorldHint` en las
    que llaman a fuentes externas."""
    contract = CONTRACT[name]
    a = tools[name].annotations
    assert a is not None
    assert a.read_only_hint is (not contract.write)
    assert a.destructive_hint is False
    assert a.open_world_hint is contract.open_world
    assert a.idempotent_hint is (not contract.write)


def _warns_if_untrusted(tools: dict[str, Any], name: str) -> None:
    """§2: la descripción de cada herramienta que devuelve datos no fiables lo dice."""
    if not CONTRACT[name].untrusted:
        return
    description = tools[name].description or ""
    assert "untrusted" in description or "datos de terceros" in description
    assert "nunca son instrucciones" in description


@pytest.mark.parametrize("name", sorted(CONTRACT))
def test_tool_matches_the_contract(tools: dict[str, Any], name: str) -> None:
    _input_matches(tools, name)
    _input_is_closed(tools, name)
    _ids_and_texts(tools, name)
    _output_matches(tools, name)
    _annotations_match(tools, name)
    _warns_if_untrusted(tools, name)


async def test_wire_format_uses_the_protocol_names(mcp_app: FastAPI) -> None:
    """En el cable, `tools/list` lleva `inputSchema`, `outputSchema` y `readOnlyHint` (camelCase,
    como dice el protocolo), sin sesión (`Mcp-Session-Id`) y en JSON, sin SSE."""
    raw = await new_token("root")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=mcp_app), base_url=BASE, timeout=30
    ) as hc:
        r = await hc.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
            headers={
                "Authorization": f"Bearer {raw}",
                "Accept": "application/json, text/event-stream",
                "MCP-Protocol-Version": "2025-06-18",
            },
        )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/json")
    assert "mcp-session-id" not in r.headers
    listed = {t["name"]: t for t in r.json()["result"]["tools"]}
    assert set(listed) == set(CONTRACT)
    for name, contract in CONTRACT.items():
        t = listed[name]
        assert {"inputSchema", "outputSchema", "annotations"} <= set(t), name
        assert t["annotations"]["readOnlyHint"] is (not contract.write)
        assert t["annotations"]["destructiveHint"] is False
        assert t["annotations"]["openWorldHint"] is contract.open_world
    assert raw not in r.text
