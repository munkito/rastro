"""Cada clave foránea tiene un índice que empieza por su columna.

Sin él, borrar una fila padre obliga a PostgreSQL a recorrer la tabla hija entera por cada fila
borrada. Visto al verificar F1: borrar un caso con un grafo de 50.000 entidades y 100.000 enlaces
tardaba unos 150 s (y bloqueaba la lista de casos), porque `links.source_id` no tenía índice.
"""

from sqlalchemy import text

from rastro_api.db.base import get_engine

FK_WITHOUT_LEADING_INDEX = """
SELECT c.conrelid::regclass::text AS tabla, a.attname AS columna
FROM pg_constraint c
JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
WHERE c.contype = 'f'
  AND c.connamespace = 'public'::regnamespace
  AND NOT EXISTS (
    SELECT 1 FROM pg_index i
    WHERE i.indrelid = c.conrelid AND i.indkey[0] = c.conkey[1]
  )
ORDER BY 1, 2
"""


async def test_every_foreign_key_has_a_leading_index(started_app: None) -> None:
    async with get_engine().connect() as conn:
        rows = (await conn.execute(text(FK_WITHOUT_LEADING_INDEX))).all()
    assert [f"{t}.{c}" for t, c in rows] == []
