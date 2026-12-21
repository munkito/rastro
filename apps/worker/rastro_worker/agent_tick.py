"""Solicitudes del agente en el barrido (F7; F7-PLAN §1.4). `machine_tick` llama a `run(ctx)` en
cada barrido, con el cerrojo consultivo ya tomado: caduca las solicitudes pendientes vencidas
(`agent.request_expired`, como sistema) y resuelve su aviso en la campana."""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.agents import requests
from rastro_api.db.base import get_engine


async def run(ctx: dict[str, Any]) -> int:
    """Cuántas solicitudes caducó en este barrido (como mucho `requests.EXPIRE_BATCH`)."""
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        n = await requests.expire_due(db)
        await db.commit()
    return n
