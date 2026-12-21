"""Piezas reservadas de F7 · E1 (F7-PLAN §2.5): interruptor del MCP, routers vacíos montados y
gancho `agent_tick` en el barrido del worker."""

from typing import Any

import httpx
import pytest

from rastro_api import main
from rastro_api.settings import get_settings


async def test_mcp_is_off_by_default(anon: httpx.AsyncClient) -> None:
    assert get_settings().mcp_enabled is False
    assert main.app.state.mcp_lifespan is None
    for path in ("/mcp", "/mcp/"):
        assert (await anon.post(path, json={})).status_code == 404


async def test_mcp_switch_mounts_the_plugin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "mcp_enabled", True)
    app = main.create_app()
    ctx = app.state.mcp_lifespan
    assert ctx is not None
    async with ctx:  # el contexto de vida del plugin se puede abrir y cerrar
        pass


def test_agent_routers_are_mounted() -> None:
    from rastro_api.routers import agent_requests, agent_tokens

    assert agent_tokens.router.prefix == "/api"
    assert agent_requests.router.prefix == "/api/agent-requests"
    assert main.agent_tokens is agent_tokens and main.agent_requests is agent_requests


async def test_machine_tick_calls_agent_tick(monkeypatch: pytest.MonkeyPatch) -> None:
    from rastro_worker import agent_tick, machine_tick, schedule_tick, triggers_tick

    calls: list[str] = []

    async def fake(ctx: dict[str, Any]) -> int:
        calls.append("agent")
        return 0

    async def noop(ctx: dict[str, Any]) -> None:
        return None

    monkeypatch.setattr(agent_tick, "run", fake)
    monkeypatch.setattr(triggers_tick, "run", noop)
    monkeypatch.setattr(schedule_tick, "run", noop)
    assert await machine_tick.machine_tick({"redis": main.app.state.redis}) >= 0
    assert calls == ["agent"]


async def test_agent_tick_stub_does_nothing_yet() -> None:
    from rastro_worker import agent_tick

    assert await agent_tick.run({"redis": main.app.state.redis}) == 0
