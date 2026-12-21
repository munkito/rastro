"""Solicitudes del agente en el barrido (F7; F7-PLAN §1.4). `machine_tick` llama a `run(ctx)` en
cada barrido, con el cerrojo consultivo ya tomado. Reservado por E1: E3 caduca aquí las
solicitudes pendientes vencidas (`agent.request_expired`)."""

from typing import Any


async def run(ctx: dict[str, Any]) -> int:
    """Cuántas solicitudes caducó. Por ahora, ninguna."""
    return 0
