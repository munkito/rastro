"""Job `advance_machine` (F5 · E4): avanza una ejecución de machine de forma idempotente.

Bloquea la fila (`FOR UPDATE`); si el `step_seq` del job ya no es el actual o el estado no
avanza, no hace nada. Un fallo inesperado cierra la ejecución en error (`internal`): nunca se
queda «en curso» para siempre.
"""

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.catalog.generation import CatalogChanged
from rastro_api.core.graph.ops import CasePurged
from rastro_api.core.machines.advance import flush
from rastro_api.core.machines.control import advance_run, fail_run
from rastro_api.core.machines.deps import Deps
from rastro_api.core.packages.runtime import refresh_ctx
from rastro_api.core.transforms.remote import with_remotes
from rastro_api.db.base import get_engine
from rastro_api.logging_setup import log


async def deps_for(ctx: dict[str, Any], db: AsyncSession) -> Deps:
    """Sin el token de los remotos: `create_run` solo necesita su especificación; el job de
    cada entidad lo descifra al ejecutar."""
    return Deps(
        redis=ctx["redis"],
        registry=await with_remotes(db, ctx["registry"]),
        catalog=ctx["catalog"],
        master=ctx["master"],
    )


async def advance_machine(ctx: dict[str, Any], run_id: str, seq: int) -> str:
    """Punto de entrada de arq. Devuelve el estado de la ejecución tras el avance."""
    await refresh_ctx(ctx)
    rid = uuid.UUID(run_id)
    for attempt in range(2):
        async with AsyncSession(get_engine(), expire_on_commit=False) as db:
            deps = await deps_for(ctx, db)
            try:
                status = await advance_run(db, rid, int(seq), deps)
                await db.commit()
            except CatalogChanged:
                await db.rollback()
                await refresh_ctx(ctx, force=True)
                if attempt == 0:
                    continue
                return await _fail(ctx, rid, "internal")
            except CasePurged:  # se purgó a mitad de un paso (F8-03): no entra nada
                await db.rollback()
                return await _fail(ctx, rid, "case_purged")
            except Exception as exc:
                await db.rollback()
                log.error("machine.advance_failed", run_id=run_id, error=type(exc).__name__)
                return await _fail(ctx, rid, "internal")
            await flush(deps.out, rid, ctx["redis"])
            return status or "missing"
    return "missing"  # pragma: no cover


async def _fail(ctx: dict[str, Any], rid: uuid.UUID, code: str) -> str:
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        deps = await deps_for(ctx, db)
        await fail_run(db, rid, deps, code)
        await db.commit()
    await flush(deps.out, rid, ctx["redis"])
    return "error"
