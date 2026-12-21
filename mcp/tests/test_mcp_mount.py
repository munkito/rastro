"""El plugin se puede montar y su contexto de vida se abre y se cierra (F7 · E1)."""

from fastapi import FastAPI

import rastro_mcp


async def test_mount_returns_a_lifespan_context() -> None:
    app = FastAPI()
    ctx = rastro_mcp.mount(app)
    async with ctx:
        pass
