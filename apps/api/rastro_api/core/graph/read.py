"""`GET /state`: el JSON lo construye PostgreSQL (50.000 entidades sin pasar por Python).

Las consultas solo interpolan fragmentos fijos del código (nunca datos): por eso los `noqa: S608`.
"""

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.graph.oplog import TS_SQL

_ENTITIES = f"""
SELECT coalesce(json_agg(json_build_object(
  'id', id, 'type_id', type_id, 'value', value, 'value_norm', value_norm,
  'properties', properties, 'display_overrides', display_overrides, 'weight', weight,
  'bookmark', bookmark, 'note', note, 'overlays', overlays, 'pinned', pinned, 'x', x, 'y', y,
  'created_by', created_by, 'created_at', {TS_SQL.format(col="created_at")},
  'updated_at', {TS_SQL.format(col="updated_at")}, 'provenance', provenance
) ORDER BY created_at, id), '[]')
FROM entities WHERE graph_id = g.id
"""  # noqa: S608

_LINKS = """
SELECT coalesce(json_agg(json_build_object(
  'id', id, 'source_id', source_id, 'target_id', target_id, 'label', label,
  'properties', properties, 'direction', direction, 'style', style, 'thickness', thickness,
  'color', color, 'count', count, 'manual', manual, 'provenance', provenance
) ORDER BY id), '[]')
FROM links WHERE graph_id = g.id
"""

# Una sola sentencia: versión, entidades y enlaces salen de la misma instantánea.
_STATE = f"""
SELECT json_build_object('version', g.version, 'entities', ({_ENTITIES}), 'links', ({_LINKS}))::text
FROM graphs g WHERE g.id = :gid
"""  # noqa: S608


async def state_json(db: AsyncSession, graph_id: uuid.UUID) -> bytes | None:
    """`{version, entities, links}` en JSON, o None si el grafo no existe."""
    row = (await db.execute(text(_STATE), {"gid": graph_id})).scalar_one_or_none()
    return row.encode() if row is not None else None
