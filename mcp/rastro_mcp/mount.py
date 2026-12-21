"""Montaje del servidor MCP en la API (F7-PLAN §1.2; ADR 0014).

`mount(app)` crea el servidor (sin estado, respuestas JSON, protección de DNS rebinding), lo
pone en la ruta exacta `/mcp` detrás de `BearerAuth` y devuelve el contexto de vida que arranca
el gestor de sesiones del SDK; lo abre el `lifespan` de la API.
"""

from contextlib import AbstractAsyncContextManager

from fastapi import FastAPI
from mcp.server.streamable_http_manager import StreamableHTTPASGIApp, StreamableHTTPSessionManager
from starlette.routing import Route

from rastro_api.settings import get_settings
from rastro_mcp.auth import BearerAuth, security_settings
from rastro_mcp.server import build_server

PATH = "/mcp"
MAX_BODY = 2 * 1024 * 1024  # como Caddy


def mount(app: FastAPI) -> AbstractAsyncContextManager[None]:
    """Monta el MCP en `app` y devuelve su contexto de vida (lo abre el `lifespan` de la API)."""
    s = get_settings()
    security = security_settings(s.public_url, s.mcp_allowed_origins)
    server = build_server(app.state)
    manager = StreamableHTTPSessionManager(
        app=server,
        json_response=True,
        stateless=True,
        security_settings=security,
        max_request_body_size=MAX_BODY,
    )
    app.state.mcp_server = server
    endpoint = BearerAuth(StreamableHTTPASGIApp(manager), app.state, security)
    app.router.routes.append(Route(PATH, endpoint=endpoint))
    ctx: AbstractAsyncContextManager[None] = manager.run()
    return ctx
