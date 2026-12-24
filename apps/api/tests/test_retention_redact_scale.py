"""Tachado del registro (F8-03, F13 del escaneo): coste lineal en los elementos de una operación,
no cuadrático, y un caso que no cabe en su presupuesto no impide purgar los siguientes.

La medida no usa umbrales absolutos: compara el tiempo de un grafo con el de otro cuatro veces más
grande medido en la misma ejecución (lineal: ≈4; cuadrático: ≈16)."""

import asyncio
import time
import uuid
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.cases.purge import _purge_graph, safe_types
from rastro_api.core.cases.purge_redact import redact_graph
from rastro_api.db.base import get_engine
from rastro_api.db.models import Case
from rastro_api.main import app
from rastro_worker import retention_tick
from tests.conftest import MakeClient
from tests.graph_api_helpers import add, post_ok
from tests.retention_support import TODAY, days, make_case, set_retention

SMALL, BIG = 500, 2000


async def _timed_redaction(client: httpx.AsyncClient, n: int) -> float:
    _, gid = await make_case(client, f"escala {n}")
    await post_ok(client, gid, 0, add(*(f"Persona {i}" for i in range(n)), type_id="rastro.Person"))
    catalog = app.state.catalog
    safe = safe_types(catalog)
    async with AsyncSession(get_engine()) as db:
        entities, links = await _purge_graph(db, uuid.UUID(gid), safe, catalog)
        assert len(entities) == n
        start = time.perf_counter()
        out = await redact_graph(
            db, uuid.UUID(gid), safe_types=safe, entities=entities, links=links
        )
        elapsed = time.perf_counter() - start
        assert out["ops_redacted"] >= 1
        await db.rollback()
    return elapsed


async def test_redaction_cost_is_linear_in_op_items(make_user: MakeClient) -> None:
    ana = await make_user("ana")
    # el mejor de 3 por tamaño: con la máquina cargada, un pico suelto en la referencia pequeña
    # (décimas de segundo) bastaba para fallar (check_full de F8); el mínimo no oculta lo cuadrático
    reference = min([await _timed_redaction(ana, SMALL) for _ in range(3)])
    big = min([await _timed_redaction(ana, BIG) for _ in range(3)])
    # lineal ≈ 4 veces; cuadrático ≈ 16. Margen para el ruido de una máquina cargada.
    assert big < reference * 9, f"{SMALL} elementos: {reference:.2f}s; {BIG}: {big:.2f}s"


async def test_slow_case_does_not_block_later_ones(make_user: MakeClient, monkeypatch: Any) -> None:
    ana = await make_user("ana")
    slow, slow_gid = await make_case(ana, "lento")
    fast, fast_gid = await make_case(ana, "rápido")
    for gid, name in ((slow_gid, "Lenta"), (fast_gid, "Rápida")):
        await post_ok(ana, gid, 0, add(name, type_id="rastro.Person"))
    await set_retention(slow, TODAY - days(30))  # el más antiguo va primero
    await set_retention(fast, TODAY - days(10))
    real = retention_tick.purge_case

    async def maybe_hang(db: AsyncSession, case_id: uuid.UUID, **kw: Any) -> dict[str, Any]:
        if str(case_id) == slow:
            await asyncio.sleep(30)
        return await real(db, case_id, **kw)

    monkeypatch.setattr(retention_tick, "purge_case", maybe_hang)
    monkeypatch.setattr(retention_tick, "CASE_BUDGET_S", 0.5)

    out = await retention_tick.run({"catalog": app.state.catalog}, today=TODAY)

    assert (out["purged"], out["failed"]) == (1, 1)
    async with AsyncSession(get_engine()) as db:
        done = await db.get(Case, uuid.UUID(fast))
        stuck = await db.get(Case, uuid.UUID(slow))
    assert done is not None and done.purged_at is not None
    assert stuck is not None and stuck.purged_at is None
