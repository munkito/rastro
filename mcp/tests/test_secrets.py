"""Centinelas (F7-PLAN §1.5 y §5.7): ningún secreto sale por las herramientas ni por la auditoría
(claves de API, settings `admin_only`, parámetros de la procedencia, el token y su hash)."""

import json
import uuid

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
                "p": json.dumps({"api_key": SENTINEL, "resolver": SENTINEL}),
            },
        )
        await db.commit()
    raw = await new_token("ana")
    outputs = []
    async with mcp_http(mcp_app, raw) as c:
        outputs.append((await c.list_tools()).model_dump_json())
        for tool, args in [
            ("list_cases", {"status": "all"}),
            ("get_graph_summary", {"graph_id": gid}),
            ("search_entities", {"q": "1.2.3"}),
            ("get_entity", {"graph_id": gid, "entity_id": eid}),
            ("list_transforms", {"for_type": "rastro.IPv4Address", "graph_id": gid}),
            ("list_transforms", {"for_type": "rastro.Domain"}),
        ]:
            res = await c.call_tool(tool, args)
            assert not res.is_error, (tool, res.content)
            outputs.append(res.model_dump_json())
    ent = json.loads(outputs[4])["structured_content"]
    assert ent["provenance"][0]["transform_id"] == "core.abuseipdb.check"
    ips = json.loads(outputs[5])["structured_content"]["transforms"]
    abuse = [t for t in ips if t["id"].startswith("core.abuseipdb")]
    assert abuse and abuse[0]["has_api_key"] is True
    async with get_engine().connect() as conn:
        audit = (await conn.execute(text("SELECT details::text FROM audit_log"))).scalars().all()
    everything = "\n".join(outputs + list(audit))
    for secret in (SENTINEL, raw, tokens.hash_token(raw)):
        assert secret not in everything
    assert cid in everything  # la prueba mira donde debe
    await ana.aclose()
