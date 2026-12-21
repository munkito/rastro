"""Triggers del barrido (F5 · E5). E4 lo deja vacío; E5 solo edita este fichero.

`machine_tick` llama a `run(ctx)` en cada barrido, con el cerrojo consultivo ya tomado.
"""

from typing import Any


async def run(ctx: dict[str, Any]) -> None:
    return None
