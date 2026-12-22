"""Centinelas (F7-PLAN §1.5 y §5.7): ningún secreto sale por las herramientas ni por la auditoría
(claves de API, settings `admin_only`, parámetros de la procedencia, el token y su hash)."""

import base64
import io
import json
import uuid
import zipfile

from fastapi import FastAPI
from mcp_support import MakeUser, add_entities, mcp_http, new_case, new_token, user_id
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.agents import tokens
from rastro_api.core.secrets.crypto import load_master_key
from rastro_api.core.secrets.keys import store_key
from rastro_api.db.base import get_engine
from rastro_api.settings import get_settings

SENTINEL = "CENTINELA-9f3c1e7a"
# Parámetros sembrados a mano en la procedencia: en la realidad son los settings que eligió el
# usuario (create_run rechaza los `admin_only` y las claves nunca son settings). `get_entity` no
# los enseña nunca; el fichero `.rastro` sí los conserva, igual que la exportación de la web,
# para poder reimportar el grafo sin perder procedencia. Por eso este centinela se busca en todas
# las salidas menos en el contenido de los ficheros exportados.
PROV_SENTINEL = "PROCEDENCIA-5b2d"


def _unzip(blob: str) -> str:
    """Todo el texto de un ZIP exportado (para buscar centinelas también dentro)."""
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(blob))) as z:
        return "\n".join(z.read(n).decode("utf-8", "replace") for n in z.namelist())


async def test_no_secret_reaches_any_output_or_audit(mcp_app: FastAPI, make_user: MakeUser) -> None:
    ana = await make_user("ana")
    cid, gid = await new_case(ana)
    (eid,) = await add_entities(ana, gid, [{"type_id": "rastro.IPv4Address", "value": "1.2.3.4"}])
    uid = uuid.UUID(await user_id("ana"))
    master = load_master_key(get_settings().master_key.get_secret_value())
    async with AsyncSession(get_engine()) as db:
        await store_key(db, master, source_id="abuseipdb", secret=SENTINEL, created_by=uid)
        await store_key(
            db,
            master,
            source_id="abuseipdb",
            secret=SENTINEL + "u",
            created_by=uid,
            owner_user_id=uid,
        )
        await db.execute(
            text(
                "INSERT INTO transform_settings (transform_id, enabled, settings, updated_at)"
                " VALUES ('core.dns.domain_to_ipv4', true, CAST(:s AS jsonb), now())"
            ),
            {"s": json.dumps({"resolver": f"https://{SENTINEL}.example/dns-query"})},
        )
        await db.execute(
            text(
                "INSERT INTO provenance (id, graph_id, subject_kind, subject_id, transform_id,"
                " transform_version, parameters, executed_by, executed_at, source_name)"
                " VALUES (:id, :g, 'entity', :e, 'core.abuseipdb.check', '1', CAST(:p AS jsonb),"
                " 'ana', now(), 'AbuseIPDB')"
            ),
            {
                "id": uuid.uuid4(),
                "g": gid,
                "e": eid,
                "p": json.dumps({"api_key": PROV_SENTINEL, "resolver": PROV_SENTINEL}),
            },
        )
        await db.commit()
    raw = await new_token("ana", "read_write")
    (dom,) = await add_entities(ana, gid, [{"type_id": "rastro.Domain", "value": "ejemplo.com"}])
    outputs, files = [], []
    async with mcp_http(mcp_app, raw) as c:
        outputs.append((await c.list_tools()).model_dump_json())
        for tool, args in [
            ("list_cases", {"status": "all"}),
            ("get_graph_summary", {"graph_id": gid}),
            ("search_entities", {"q": "1.2.3"}),
            ("get_entity", {"graph_id": gid, "entity_id": eid}),
            ("list_transforms", {"for_type": "rastro.IPv4Address", "graph_id": gid}),
            ("list_transforms", {"for_type": "rastro.Domain"}),
            # E5: las que escriben, proponen y exportan
            ("add_entities", {"graph_id": gid, "entities": [{"type_id": "rastro.Domain",
                                                             "value": "nuevo.example"}]}),
            ("add_link", {"graph_id": gid, "source_id": dom, "target_id": eid}),
            ("annotate", {"graph_id": gid, "entity_id": eid, "note": "visto", "bookmark": "red"}),
            ("run_transform", {"graph_id": gid, "transform_id": "core.dns.domain_to_ipv4",
                               "entity_ids": [dom]}),
            ("run_transform", {"graph_id": gid, "transform_id": "core.abuseipdb.ip",
                               "entity_ids": [eid]}),
            ("run_machine", {"graph_id": gid, "machine_ref": "core.domain_footprint",
                             "entity_ids": [dom]}),
            ("export_graph", {"graph_id": gid, "format": "core.graphml"}),
            ("export_graph", {"graph_id": gid, "format": "core.rastro"}),
            ("export_graph", {"graph_id": gid, "format": "core.csv"}),
        ]:  # fmt: skip
            res = await c.call_tool(tool, args)
            assert not res.is_error, (tool, res.content)
            outputs.append(res.model_dump_json())
            if tool.startswith("run_"):
                st = await c.call_tool(
                    "get_agent_request", {"request_id": res.structured_content["request_id"]}
                )
                outputs.append(st.model_dump_json())
            if tool == "export_graph":
                resource = res.content[1].resource
                files.append(_unzip(resource.blob) if hasattr(resource, "blob") else resource.text)
                outputs[-1] = outputs[-1].replace(resource.model_dump_json(), "")
    ent = json.loads(outputs[4])["structured_content"]
    assert ent["provenance"][0]["transform_id"] == "core.abuseipdb.check"
    ips = json.loads(outputs[5])["structured_content"]["transforms"]
    abuse = [t for t in ips if t["id"].startswith("core.abuseipdb")]
    assert abuse and abuse[0]["has_api_key"] is True
    async with get_engine().connect() as conn:
        audit = (await conn.execute(text("SELECT details::text FROM audit_log"))).scalars().all()
    everything = "\n".join(outputs + list(audit))
    for secret in (SENTINEL, PROV_SENTINEL, raw, tokens.hash_token(raw)):
        assert secret not in everything
    exported = "\n".join(files)
    assert "1.2.3.4" in exported  # los ficheros se miran de verdad
    for secret in (SENTINEL, raw, tokens.hash_token(raw)):
        assert secret not in exported
    assert cid in everything  # la prueba mira donde debe
    await ana.aclose()
