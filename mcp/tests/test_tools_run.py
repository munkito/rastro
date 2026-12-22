"""`run_transform`, `run_machine` y `get_agent_request` por un cliente MCP real (F7 · E5;
docs/api/F7-mcp.md §4.6 a §4.8): lo que trata datos personales, gasta cuota o es activo espera a
una persona en la web; lo demás corre ya; nada se aprueba desde el MCP."""

import json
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
    new_case,
    new_token,
)
from sqlalchemy import text

from rastro_api.core.secrets.crypto import load_master_key
from rastro_api.db.base import get_engine
from rastro_api.settings import get_settings
from rastro_worker.execute import run_transform as worker_run

DNS = "core.dns.domain_to_ipv4"


async def _runs() -> int:
    return await count("SELECT count(*) FROM transform_runs")


def _worker_ctx(app: FastAPI) -> dict[str, Any]:
    master = load_master_key(get_settings().master_key.get_secret_value())
    return {
        "redis": app.state.redis,
        "registry": app.state.transforms,
        "catalog": app.state.catalog,
        "master": master,
        "allow": (),
    }


async def _propose(
    app: FastAPI, raw: str, gid: str, tid: str, ids: list[str], **kw: Any
) -> dict[str, Any]:
    res = await call(app, raw, "run_transform", {"graph_id": gid, "transform_id": tid,
                                                 "entity_ids": ids, **kw})  # fmt: skip
    assert not res.is_error, res.structured_content
    out: dict[str, Any] = res.structured_content
    return out


async def test_personal_data_waits_for_a_human_then_runs(
    mcp_app: FastAPI, make_user: MakeUser
) -> None:
    ana = await make_user("ana")
    _, gid = await new_case(ana)
    (eid,) = await add_entities(
        ana, gid, [{"type_id": "rastro.PhoneNumber", "value": "+34600111222"}]
    )
    raw = await new_token("ana", "read_write")
    out = await _propose(mcp_app, raw, gid, "core.phone.parse", [eid], reason="ver el operador")
    assert out["status"] == "pending_approval" and out["reasons"] == ["personal_data"]
    assert out["run_id"] is None and out["expires_at"]
    rid = out["request_id"]
    assert out["approve_url"] == f"https://localhost/agent-requests?id={rid}"
    assert "/agent-requests" in out["message"] and "aprob" in out["message"]
    assert await _runs() == 0  # nada en marcha ni en cola
    assert await mcp_app.state.redis.keys("arq:job:*") == []
    status = await call(mcp_app, raw, "get_agent_request", {"request_id": rid})
    assert status.structured_content["status"] == "pending"
    assert status.structured_content["retry_after_seconds"] == 5
    r = await ana.post(f"/api/agent-requests/{rid}/approve")  # la persona, con cookie + CSRF
    assert r.status_code == 200, r.text
    run_id = r.json()["run_id"]
    [job] = (await ana.get(f"/api/runs/{run_id}")).json()["jobs"]
    assert await worker_run(_worker_ctx(mcp_app), job["id"]) == "done"
    status = await call(mcp_app, raw, "get_agent_request", {"request_id": rid})
    st = status.structured_content
    assert st["status"] == "approved" and st["run"]["id"] == run_id
    assert st["run"]["finished"] == 1
    [run_audit] = await audit_rows("transform.run")
    assert run_audit["actor_kind"] == "agent"
    assert run_audit["details"]["agent"]["request_id"] == rid
    created = await audit_rows("agent.request_created")
    assert created[0]["actor_kind"] == "agent"
    await ana.aclose()


async def test_quota_and_active_transforms_wait(mcp_app: FastAPI, make_user: MakeUser) -> None:
    ana = await make_user("ana")
    _, gid = await new_case(ana)
    dom, url = await add_entities(
        ana, gid,
        [{"type_id": "rastro.Domain", "value": "ejemplo.com"},
         {"type_id": "rastro.URL", "value": "https://ejemplo.com/"}],
    )  # fmt: skip
    async with get_engine().begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO transform_settings (transform_id, enabled, settings, updated_at,"
                " user_daily_quota) VALUES (:t, true, '{}'::jsonb, now(), 5)"
            ),
            {"t": DNS},
        )
    raw = await new_token("ana", "read_write")
    quota = await _propose(mcp_app, raw, gid, DNS, [dom])
    assert quota["status"] == "pending_approval" and quota["reasons"] == ["quota"]
    active = await _propose(mcp_app, raw, gid, "core.web.page", [url])
    assert active["status"] == "pending_approval" and "active" in active["reasons"]
    assert await _runs() == 0
    await ana.aclose()


async def test_harmless_transform_runs_directly(mcp_app: FastAPI, make_user: MakeUser) -> None:
    ana = await make_user("ana")
    _, gid = await new_case(ana)
    (dom,) = await add_entities(ana, gid, [{"type_id": "rastro.Domain", "value": "ejemplo.com"}])
    raw = await new_token("ana", "read_write")
    out = await _propose(mcp_app, raw, gid, DNS, [dom])
    assert out["status"] == "running" and out["reasons"] == [] and out["run_id"]
    assert out["approve_url"] is None
    [job] = (await ana.get(f"/api/runs/{out['run_id']}")).json()["jobs"]
    assert await mcp_app.state.redis.exists(f"arq:job:tj:{job['id']}")  # encolado tras confirmar
    [run_audit] = await audit_rows("transform.run")
    assert run_audit["actor_kind"] == "agent"
    [call_row] = await audit_rows("agent.call")
    assert call_row["details"]["ids"]["request_id"] == out["request_id"]
    await ana.aclose()


async def test_run_transform_rejections(mcp_app: FastAPI, make_user: MakeUser) -> None:
    ana = await make_user("ana")
    _, gid = await new_case(ana)
    _, other = await new_case(ana, "Otro")
    (dom,) = await add_entities(ana, gid, [{"type_id": "rastro.Domain", "value": "ejemplo.com"}])
    (foreign,) = await add_entities(ana, other, [{"type_id": "rastro.Domain", "value": "x.com"}])
    raw = await new_token("ana", "read_write")
    base = {"graph_id": gid, "transform_id": DNS}
    cases: list[tuple[dict[str, Any], str]] = [
        ({**base, "entity_ids": [foreign]}, "not_found"),
        ({**base, "transform_id": "core.no.existe", "entity_ids": [dom]}, "not_found"),
        ({**base, "entity_ids": [dom, dom]}, "invalid_input"),
        ({**base, "entity_ids": [dom] * 101}, "invalid_input"),
        ({**base, "entity_ids": [dom], "limit": 13}, "invalid_input"),
        (
            {**base, "entity_ids": [dom], "settings": {"resolver": "https://evil"}},
            "invalid_setting",
        ),
        ({**base, "transform_id": "core.phone.parse", "entity_ids": [dom]}, "not_applicable"),
    ]
    async with mcp_http(mcp_app, raw) as c:
        for args, code in cases:
            res = await c.call_tool("run_transform", args)
            assert res.structured_content["code"] == code, (args, res.structured_content)
    assert await count("SELECT count(*) FROM agent_requests") == 0
    await ana.aclose()


async def test_pending_cap_per_token(mcp_app: FastAPI, make_user: MakeUser) -> None:
    ana = await make_user("ana")
    _, gid = await new_case(ana)
    (eid,) = await add_entities(
        ana, gid, [{"type_id": "rastro.PhoneNumber", "value": "+34600111222"}]
    )
    raw = await new_token("ana", "read_write")
    args = {"graph_id": gid, "transform_id": "core.phone.parse", "entity_ids": [eid]}
    async with mcp_http(mcp_app, raw) as c:
        for _ in range(5):
            assert not (await c.call_tool("run_transform", args)).is_error
        sixth = await c.call_tool("run_transform", args)
    assert sixth.structured_content == {"code": "too_many_pending_requests", "info": {"limit": 5}}
    await ana.aclose()


async def test_run_machine_is_always_pending(mcp_app: FastAPI, make_user: MakeUser) -> None:
    ana = await make_user("ana")
    _, gid = await new_case(ana)
    (dom,) = await add_entities(ana, gid, [{"type_id": "rastro.Domain", "value": "ejemplo.com"}])
    raw = await new_token("ana", "read_write")
    res = await call(
        mcp_app, raw, "run_machine",
        {"graph_id": gid, "machine_ref": "core.domain_footprint", "entity_ids": [dom]},
    )  # fmt: skip
    assert not res.is_error, res.structured_content
    out = res.structured_content
    assert out["status"] == "pending_approval" and "/agent-requests?id=" in out["approve_url"]
    assert isinstance(out["confirm_steps"], list) and out["message"]
    assert await count("SELECT count(*) FROM machine_runs") == 0
    st = await call(mcp_app, raw, "get_agent_request", {"request_id": out["request_id"]})
    assert st.structured_content["kind"] == "machine"
    assert st.structured_content["status"] == "pending"
    unknown = await call(
        mcp_app, raw, "run_machine",
        {"graph_id": gid, "machine_ref": "core.no_existe", "entity_ids": [dom]},
    )  # fmt: skip
    assert unknown.structured_content["code"] in ("not_found", "unavailable_machine")
    await ana.aclose()


async def test_get_agent_request_only_for_its_token(mcp_app: FastAPI, make_user: MakeUser) -> None:
    ana = await make_user("ana")
    _, gid = await new_case(ana)
    (eid,) = await add_entities(
        ana, gid, [{"type_id": "rastro.PhoneNumber", "value": "+34600111222"}]
    )
    mine, other = await new_token("ana", "read_write"), await new_token("ana", "read")
    out = await _propose(mcp_app, mine, gid, "core.phone.parse", [eid])
    theirs = await call(mcp_app, other, "get_agent_request", {"request_id": out["request_id"]})
    assert theirs.structured_content == {"code": "not_found", "info": {}}
    rooted = await call(
        mcp_app, await new_token("root"), "get_agent_request", {"request_id": out["request_id"]}
    )
    assert rooted.structured_content == {"code": "not_found", "info": {}}
    await ana.aclose()


@pytest.mark.parametrize("tool", ["run_transform", "run_machine"])
async def test_proposals_on_a_case_without_agent_access(
    mcp_app: FastAPI, make_user: MakeUser, tool: str
) -> None:
    ana = await make_user("ana")
    _, gid = await new_case(ana, agent_access=False)
    (dom,) = await add_entities(ana, gid, [{"type_id": "rastro.Domain", "value": "ejemplo.com"}])
    ref = (
        {"transform_id": DNS}
        if tool == "run_transform"
        else {"machine_ref": "core.domain_footprint"}
    )
    res = await call(
        mcp_app, await new_token("ana", "read_write"), tool,
        {"graph_id": gid, "entity_ids": [dom], **ref},
    )  # fmt: skip
    assert res.structured_content == {"code": "agent_access_disabled", "info": {}}
    calls = await audit_rows("agent.call")
    assert calls[-1]["details"]["result"] == "agent_access_disabled"
    assert json.dumps(calls[-1]["details"]).count("ejemplo.com") == 0
    await ana.aclose()
