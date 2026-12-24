"""Recarga del catálogo con muchas peticiones a la vez (check_full de F8, adversarial F7-17).

Una llamada MCP tiene ya su conexión cuando pide la recarga; si las demás esperaban el cerrojo de la
que recarga (y esta, una conexión más), el pool se agotaba y las llamadas daban 500 a los 30 s."""

import asyncio

from rastro_api.core.packages.runtime import CatalogRuntime
from tests.test_packages_reload import other_instance


async def test_refresh_does_not_wait_for_a_refresh_in_progress() -> None:
    rt: CatalogRuntime = other_instance(check_seconds=0.0)
    await rt._lock.acquire()  # otra petición está recargando
    try:
        changed = await asyncio.wait_for(rt.refresh(), timeout=2)
    finally:
        rt._lock.release()
    assert changed is False  # sigue con el catálogo que tiene, sin esperar ni pedir conexión


async def test_forced_refresh_still_waits_its_turn() -> None:
    rt: CatalogRuntime = other_instance(check_seconds=0.0)
    await rt._lock.acquire()
    task = asyncio.create_task(rt.refresh(force=True))
    await asyncio.sleep(0.05)
    assert not task.done()  # forzada (tras instalar un paquete): espera a la que está en curso
    rt._lock.release()
    await asyncio.wait_for(task, timeout=10)
