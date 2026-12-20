"""Generación del catálogo (F6 · E5): una fila en `catalog_state` que sube al instalar o
desinstalar un paquete.

- `bump` la sube con `UPDATE` (bloqueo exclusivo de la fila hasta el commit): instalar y
  desinstalar se ponen en fila.
- `check` la lee con `FOR SHARE` dentro de la transacción que escribe en un grafo: si el
  catálogo con el que se validó el lote es de otra generación, lanza `CatalogChanged` y quien
  llama recarga y reintenta. Como el bloqueo compartido dura hasta el commit, una
  desinstalación no puede colarse entre la validación y la escritura: o cuenta las entidades
  nuevas (y se niega) o el lote ve la generación nueva.
"""

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


class CatalogChanged(Exception):
    """El catálogo cambió (otra generación) desde que se cargó el que se está usando."""

    def __init__(self, generation: int) -> None:
        super().__init__(f"el catálogo cambió (generación {generation})")
        self.generation = generation


async def current(db: AsyncSession) -> int:
    value = await db.scalar(text("SELECT generation FROM catalog_state WHERE id = 1"))
    return int(value or 0)


async def bump(db: AsyncSession) -> int:
    """Sube la generación y bloquea la fila hasta el commit. Devuelve la nueva."""
    value = await db.scalar(
        text(
            "UPDATE catalog_state SET generation = generation + 1 WHERE id = 1 RETURNING generation"
        )
    )
    if value is None:  # BD sin la fila (no debería: la crea la migración 0011)
        await db.execute(text("INSERT INTO catalog_state (id, generation) VALUES (1, 1)"))
        return 1
    return int(value)


async def check(db: AsyncSession, catalog: Any) -> None:
    """`CatalogChanged` si `catalog.generation` no es la de la BD. Un catálogo sin generación
    (pruebas con un catálogo hecho a mano) no se comprueba."""
    gen = getattr(catalog, "generation", None)
    if gen is None:
        return
    value = await db.scalar(text("SELECT generation FROM catalog_state WHERE id = 1 FOR SHARE"))
    if int(value or 0) != gen:
        raise CatalogChanged(int(value or 0))
