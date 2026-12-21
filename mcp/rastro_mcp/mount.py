"""Montaje del servidor MCP en la API (F7-PLAN §1.2).

Reservado por E1: `mount(app)` todavía no registra ninguna herramienta ni ruta. E4 crea aquí el
`FastMCP` sin estado y con respuestas JSON, lo monta en `/mcp` (ruta exacta) con su middleware
`BearerAuth` y devuelve el contexto de vida que arranca el gestor de sesiones del SDK.
"""

from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from fastapi import FastAPI


@asynccontextmanager
async def _lifespan() -> AsyncIterator[None]:
    yield


def mount(app: FastAPI) -> AbstractAsyncContextManager[None]:
    """Monta el MCP en `app` y devuelve su contexto de vida (lo abre el `lifespan` de la API)."""
    return _lifespan()
