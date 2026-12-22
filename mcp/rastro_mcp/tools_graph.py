"""Herramientas de lectura del grafo `get_graph_summary` y `get_entity`
(docs/api/F7-mcp.md §4.2 y §4.4). Valores, propiedades, notas, etiquetas y procedencia van dentro
de `untrusted`, limpios y cortados."""

from typing import Any

from sqlalchemy import func, literal, or_, select, union_all

from rastro_api.core.transforms.runs import legal_basis_ok
from rastro_api.db.graph_models import Entity, Link, Provenance
from rastro_mcp import access
from rastro_mcp.envelope import ToolCall, ToolFail, tool
from rastro_mcp.schemas import EntityIn, EntityOut, GraphIn, GraphSummaryOut
from rastro_mcp.tools_read import UNTRUSTED_NOTE
from rastro_mcp.untrusted import clean_text, clean_value

TOP_ENTITIES = 20
PROVENANCE_ROWS = 20


async def _count(call: ToolCall, stmt: Any) -> int:
    return int(await call.db.scalar(stmt) or 0)


@tool(
    "get_graph_summary",
    input=GraphIn,
    output=GraphSummaryOut,
    description=(
        "Resumen de un grafo: versión, entidades por tipo, enlaces, nº de etiquetas de enlace "
        "distintas, las 20 entidades con más enlaces, marcadores, notas y si la base jurídica del "
        "caso está vigente." + UNTRUSTED_NOTE
    ),
)
async def get_graph_summary(call: ToolCall, args: GraphIn) -> dict[str, Any]:
    graph, case, _ = await access.graph_for_agent(call.db, call.user, args.graph_id)
    call.ids["graph_id"], call.case_id = str(graph.id), case.id
    gid = graph.id
    by_type: dict[str, int] = dict(
        (
            await call.db.execute(
                select(Entity.type_id, func.count()).where(Entity.graph_id == gid)
                .group_by(Entity.type_id)
            )
        ).all()
    )  # fmt: skip
    ends = union_all(
        select(Link.source_id.label("eid")).where(Link.graph_id == gid),
        select(Link.target_id.label("eid")).where(Link.graph_id == gid),
    ).subquery()
    degree = select(ends.c.eid, func.count().label("deg")).group_by(ends.c.eid).subquery()
    deg = func.coalesce(degree.c.deg, literal(0))
    top = (
        await call.db.execute(
            select(Entity.id, Entity.type_id, Entity.value, deg)
            .outerjoin(degree, degree.c.eid == Entity.id)
            .where(Entity.graph_id == gid)
            .order_by(deg.desc(), Entity.id)
            .limit(TOP_ENTITIES)
        )
    ).all()
    entity_count = sum(by_type.values())
    call.counts["entities"] = entity_count
    return {
        "graph_id": gid,
        "case_id": case.id,
        "name": clean_text(graph.name),
        "version": graph.version,
        "entity_count": entity_count,
        "link_count": await _count(
            call, select(func.count()).select_from(Link).where(Link.graph_id == gid)
        ),
        "entities_by_type": {k: int(v) for k, v in by_type.items()},
        "links_by_label_count": await _count(
            call, select(func.count(func.distinct(Link.label))).where(Link.graph_id == gid)
        ),
        "top_entities": [
            {"id": i, "type_id": t, "degree": int(d), "untrusted": {"value": clean_text(v)}}
            for i, t, v, d in top
        ],
        "bookmarks": await _count(
            call,
            select(func.count())
            .select_from(Entity)
            .where(Entity.graph_id == gid, Entity.bookmark.is_not(None)),
        ),
        "notes": await _count(
            call,
            select(func.count())
            .select_from(Entity)
            .where(Entity.graph_id == gid, Entity.note != ""),
        ),
        "legal_basis": {"basis": case.legal_basis, "valid": legal_basis_ok(case)},
    }


async def _neighbors(call: ToolCall, entity: Entity, offset: int, limit: int) -> list[Any]:
    other = Entity.__table__.alias("other")
    other_id = func.coalesce(
        func.nullif(Link.source_id, entity.id), Link.target_id
    )  # el extremo que no es la entidad (en un bucle, ella misma)
    rows = await call.db.execute(
        select(Link.id, Link.source_id, Link.label, other.c.id, other.c.type_id, other.c.value)
        .join(other, other.c.id == other_id)
        .where(
            Link.graph_id == entity.graph_id,
            or_(Link.source_id == entity.id, Link.target_id == entity.id),
        )
        .order_by(Link.id)
        .offset(offset)
        .limit(limit + 1)
    )
    return list(rows.all())


@tool(
    "get_entity",
    input=EntityIn,
    output=EntityOut,
    description=(
        "Una entidad de un grafo: tipo, valor, propiedades, nota, marcador, procedencia (las 20 "
        "últimas aportaciones) y vecinos con su enlace (`direction` out/in respecto a ella), "
        "paginados con `links_limit` y `cursor`." + UNTRUSTED_NOTE
    ),
)
async def get_entity(call: ToolCall, args: EntityIn) -> dict[str, Any]:
    graph, case, _ = await access.graph_for_agent(call.db, call.user, args.graph_id)
    call.ids["graph_id"], call.case_id = str(graph.id), case.id
    call.ids["entity_id"] = str(args.entity_id)
    bound = {"graph_id": str(args.graph_id), "entity_id": str(args.entity_id)}
    limit, offset = args.links_limit, 0
    if args.cursor is not None:
        cur = call.read_cursor(args.cursor)
        if {k: cur.filters.get(k) for k in bound} != bound:
            raise ToolFail("invalid_cursor")  # de otra entidad o de otro grafo
        lim = cur.filters.get("links_limit")
        if not isinstance(lim, int) or not 0 <= lim <= 100:
            raise ToolFail("invalid_cursor")
        limit, offset = lim, cur.offset
    entity = await call.db.scalar(
        select(Entity).where(Entity.id == args.entity_id, Entity.graph_id == graph.id)
    )
    if entity is None:
        raise ToolFail("not_found")
    prov = (
        await call.db.scalars(
            select(Provenance)
            .where(
                Provenance.graph_id == graph.id,
                Provenance.subject_kind == "entity",
                Provenance.subject_id == entity.id,
            )
            .order_by(Provenance.executed_at.desc(), Provenance.id)
            .limit(PROVENANCE_ROWS)
        )
    ).all()
    rows = await _neighbors(call, entity, offset, limit) if limit else []
    has_more = len(rows) > limit
    neighbors = [
        {
            "link_id": link_id,
            "direction": "out" if source_id == entity.id else "in",
            "entity_id": oid,
            "type_id": otype,
            "untrusted": {"label": clean_text(label), "value": clean_text(ovalue)},
        }
        for link_id, source_id, label, oid, otype, ovalue in rows[:limit]
    ]
    base = {
        "id": entity.id,
        "type_id": entity.type_id,
        "bookmark": entity.bookmark,
        "untrusted": {
            "value": clean_text(entity.value),
            "properties": clean_value(entity.properties),
            "note": clean_text(entity.note),
        },
        # nunca `parameters`: pueden llevar settings de la ejecución
        "provenance": [
            {
                "transform_id": p.transform_id,
                "run_id": p.run_id,
                "at": p.executed_at.isoformat(),
                "untrusted": {
                    "source": clean_text(p.source_name),
                    "executed_by": clean_text(p.executed_by),
                },
            }
            for p in prov
        ],
    }
    page = call.fit_page(
        neighbors,
        offset=offset,
        has_more=has_more,
        key="neighbors",
        base=base,
        filters={**bound, "links_limit": limit},
    )
    call.counts["neighbors"] = len(page["neighbors"])
    return page
