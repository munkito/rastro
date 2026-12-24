"""Tachado del registro de operaciones en la purga por retención (F8-03, migración 0020).

`graph_ops` es append-only, pero guarda valores: el payload de cada alta, cambio o restauración y
el estado (`entity`, `link`, `before`) de cada efecto, también la copia que deja un `delete`. La
purga tacha esos valores en las operaciones de:

- las entidades purgadas ahora y las que **alguna vez** tuvieron en el registro un tipo personal
  o desconocido (una persona borrada antes o cambiada de tipo sigue en la copia de su `delete`);
- los enlaces purgados ahora y los que alguna vez tocaron una de esas entidades.

Registra los ids en `graph_ops_redactions` y lanza un UPDATE sin contenido: el trigger rehace
`payload` y `effects` desde la fila anterior con `graph_ops_redact_*` (solo tacha, no escribe lo
que traiga el UPDATE). Lo tachado lleva `"redacted": true` y `restore` lo rechaza (`purged`).
La historia (`entity_history`) de esos ids se borra, y su procedencia si ya no existen.
"""

import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.db.graph_models import GraphOpRedaction

ROWS_PER_INSERT = 5_000

# entidades que alguna vez tuvieron un tipo que no es de los no personales conocidos
_ENTITY_IDS = """
SELECT DISTINCT s.e->>'id' AS id
FROM graph_ops o
CROSS JOIN LATERAL jsonb_array_elements(o.effects) AS fx
CROSS JOIN LATERAL (VALUES (fx->'entity'), (fx->'before')) AS s(e)
WHERE o.graph_id = :g AND fx->>'kind' IN ('entity_upsert', 'entity_delete')
  AND jsonb_typeof(s.e) = 'object' AND s.e->>'id' IS NOT NULL
  AND NOT coalesce(s.e->>'type_id' = ANY(CAST(:safe AS text[])), false)
"""

# enlaces que alguna vez tocaron una de esas entidades
_LINK_IDS = """
SELECT DISTINCT s.l->>'id' AS id
FROM graph_ops o
CROSS JOIN LATERAL jsonb_array_elements(o.effects) AS fx
CROSS JOIN LATERAL (VALUES (fx->'link'), (fx->'before')) AS s(l)
WHERE o.graph_id = :g AND fx->>'kind' IN ('link_upsert', 'link_delete')
  AND jsonb_typeof(s.l) = 'object' AND s.l->>'id' IS NOT NULL
  AND (s.l->>'source_id' = ANY(CAST(:ids AS text[]))
       OR s.l->>'target_id' = ANY(CAST(:ids AS text[])))
"""

_REDACT = """
UPDATE graph_ops SET payload = payload
WHERE graph_id = :g AND type <> 'move'
  AND (graph_ops_redact_effects(graph_id, effects) IS DISTINCT FROM effects
       OR graph_ops_redact_payload(graph_id, type, payload, effects) IS DISTINCT FROM payload)
"""

_HISTORY = (
    "DELETE FROM entity_history WHERE graph_id = :g AND entity_id::text = ANY(CAST(:ids AS text[]))"
)

# procedencia de lo que ya no está en el grafo (la de lo que sigue es la de su estado actual)
_PROVENANCE = """
DELETE FROM provenance p
WHERE p.graph_id = :g AND p.subject_id::text = ANY(CAST(:ids AS text[]))
  AND NOT EXISTS (SELECT 1 FROM entities e WHERE e.id = p.subject_id)
  AND NOT EXISTS (SELECT 1 FROM links l WHERE l.id = p.subject_id)
"""


def _rowcount(res: Any) -> int:
    return int(getattr(res, "rowcount", 0) or 0)


async def redact_graph(
    db: AsyncSession,
    gid: uuid.UUID,
    *,
    safe_types: list[str],
    entities: list[str],
    links: list[str],
) -> dict[str, int]:
    """Tacha el registro del grafo; devuelve `ops_redacted`, `history` y `provenance`."""
    ever = (await db.scalars(text(_ENTITY_IDS), {"g": gid, "safe": safe_types})).all()
    ent_ids = sorted({*entities, *(str(i) for i in ever)})
    link_ids: list[str] = list(links)
    if ent_ids:
        found = (await db.scalars(text(_LINK_IDS), {"g": gid, "ids": ent_ids})).all()
        link_ids = sorted({*links, *(str(i) for i in found)})
    ids = [i.lower() for i in (*ent_ids, *link_ids)]
    if not ids:
        return {"ops_redacted": 0, "history": 0, "provenance": 0}
    for start in range(0, len(ids), ROWS_PER_INSERT):
        rows = [{"graph_id": gid, "subject_id": i} for i in ids[start : start + ROWS_PER_INSERT]]
        await db.execute(insert(GraphOpRedaction).values(rows).on_conflict_do_nothing())
    ops = _rowcount(await db.execute(text(_REDACT), {"g": gid}))
    history = _rowcount(await db.execute(text(_HISTORY), {"g": gid, "ids": ent_ids}))
    prov = _rowcount(await db.execute(text(_PROVENANCE), {"g": gid, "ids": ids}))
    return {"ops_redacted": ops, "history": history, "provenance": prov}
