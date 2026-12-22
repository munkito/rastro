"""`export_graph` por un cliente MCP real (F7 · E5; docs/api/F7-mcp.md §4.12): texto o base64 como
recurso embebido, tope de 1 MiB, rol de exportar y auditoría como agente."""

import base64
import io
import zipfile

import httpx
import pytest
from fastapi import FastAPI
from mcp_support import (
    MakeUser,
    add_entities,
    audit_rows,
    call,
    mcp_local,
    new_case,
    new_token,
    user_id,
)

from rastro_mcp import tools_run


async def _graph(make_user: MakeUser) -> tuple[httpx.AsyncClient, str, str]:
    ana = await make_user("ana")
    cid, gid = await new_case(ana)
    await add_entities(ana, gid, [{"type_id": "rastro.Domain", "value": "exportado.example"}])
    return ana, cid, gid


async def test_graphml_as_text_and_rastro_as_blob(mcp_app: FastAPI, make_user: MakeUser) -> None:
    ana, cid, gid = await _graph(make_user)
    raw = await new_token("ana")  # exportar es de lectura
    gml = await call(mcp_app, raw, "export_graph", {"graph_id": gid, "format": "core.graphml"})
    assert not gml.is_error, gml.structured_content
    meta = gml.structured_content
    assert meta["encoding"] == "text" and meta["entities"] == 1
    assert meta["filename"].endswith(".graphml") and meta["mime_type"] == "application/graphml+xml"
    [notice, res] = gml.content
    assert notice.text.startswith('Los campos "untrusted"')
    assert res.type == "resource" and "exportado.example" in res.resource.text
    assert res.resource.uri == meta["uri"]
    async with mcp_local(mcp_app, raw) as c:
        native = await c.call_tool("export_graph", {"graph_id": gid, "format": "core.rastro"})
    assert native.structured_content["encoding"] == "base64"
    blob = base64.b64decode(native.content[1].resource.blob)
    assert len(blob) == native.structured_content["bytes"]
    assert zipfile.ZipFile(io.BytesIO(blob)).namelist()
    exports = await audit_rows("graph.export")
    assert [r["actor_kind"] for r in exports] == ["agent", "agent"]
    assert exports[0]["details"]["agent"]["tool"] == "export_graph"
    assert str(exports[0]["case_id"]) == cid
    await ana.aclose()


async def test_too_large_unknown_and_forbidden(
    mcp_app: FastAPI, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    ana, cid, gid = await _graph(make_user)
    raw = await new_token("ana")
    unknown = await call(mcp_app, raw, "export_graph", {"graph_id": gid, "format": "core.nope"})
    assert unknown.structured_content == {"code": "unknown_format", "info": {}}
    monkeypatch.setattr(tools_run, "EXPORT_INLINE_MAX_BYTES", 100)
    big = await call(mcp_app, raw, "export_graph", {"graph_id": gid, "format": "core.graphml"})
    assert big.structured_content["code"] == "export_too_large"
    assert big.structured_content["info"]["size"] > 100 and big.structured_content["info"]["hint"]
    assert len(big.content) == 1  # nada del fichero
    viewer = await make_user("vera", "viewer")
    outsider = await call(
        mcp_app,
        await new_token("vera"),
        "export_graph",
        {"graph_id": gid, "format": "core.graphml"},
    )
    assert outsider.structured_content == {"code": "not_found", "info": {}}  # no es miembro
    r = await ana.put(f"/api/cases/{cid}/members/{await user_id('vera')}", json={"role": "viewer"})
    assert r.status_code == 200, r.text
    forbidden = await call(
        mcp_app,
        await new_token("vera"),
        "export_graph",
        {"graph_id": gid, "format": "core.graphml"},
    )
    assert forbidden.structured_content == {"code": "forbidden", "info": {}}  # rol global viewer
    await ana.aclose()
    await viewer.aclose()
