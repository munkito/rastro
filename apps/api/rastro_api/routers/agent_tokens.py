"""Tokens personales del MCP (F7; docs/api/F7.md §1). Reservado por E1 y montado en `main.py`;
las rutas las añade E3 (`/api/me/agent-tokens` y `/api/admin/agent-tokens`) sobre
`core/agents/tokens.py`."""

from fastapi import APIRouter

router = APIRouter(prefix="/api", tags=["agents"])
