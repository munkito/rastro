import { uuidv7 } from './uuid7'
import type { Entity, Link, NewEntity, NewLink, Op, OpBody } from './types'

/** Ids a los que se refiere una operación (no cuenta `tmp_id`, que es lo que crea). */
export function refsOf(op: OpBody): string[] {
  const p = op.payload
  switch (op.type) {
    case 'add_entities':
      return []
    case 'update_entity':
    case 'update_link':
      return [(p as { id: string }).id]
    case 'delete': {
      const d = p as { entity_ids: string[]; link_ids: string[] }
      return [...d.entity_ids, ...d.link_ids]
    }
    case 'add_links':
      return (p as { links: NewLink[] }).links.flatMap((l) => [l.source_id, l.target_id])
    case 'move':
      return (p as { positions: { id: string }[] }).positions.map((x) => x.id)
    case 'restore':
      return []
  }
}

/** Ids que una operación crea con su id provisional. */
export function createdTmpIds(op: OpBody): string[] {
  if (op.type === 'add_entities') return op.payload.entities.map((e) => e.tmp_id)
  if (op.type === 'add_links') return op.payload.links.map((l) => l.tmp_id)
  return []
}

/** Sustituye ids provisionales por los definitivos en una operación pendiente. */
export function remapOp<T extends OpBody>(op: T, map: ReadonlyMap<string, string>): T {
  if (map.size === 0) return op
  const m = (id: string) => map.get(id) ?? id
  const o = op as OpBody
  switch (o.type) {
    case 'update_entity':
    case 'update_link':
      return { ...o, payload: { ...o.payload, id: m(o.payload.id) } } as T
    case 'delete':
      return {
        ...o,
        payload: { entity_ids: o.payload.entity_ids.map(m), link_ids: o.payload.link_ids.map(m) },
      } as T
    case 'add_links':
      return {
        ...o,
        payload: { links: o.payload.links.map((l) => ({ ...l, source_id: m(l.source_id), target_id: m(l.target_id) })) },
      } as T
    case 'move':
      return { ...o, payload: { positions: o.payload.positions.map((p) => ({ ...p, id: m(p.id) })) } } as T
    default:
      return op
  }
}

export const withId = (body: OpBody): Op => ({ ...body, op_id: uuidv7() }) as Op

export const opAddEntities = (entities: NewEntity[]): OpBody => ({ type: 'add_entities', payload: { entities } })
export const opAddLinks = (links: NewLink[]): OpBody => ({ type: 'add_links', payload: { links } })
export const opDelete = (entity_ids: string[], link_ids: string[] = []): OpBody => ({
  type: 'delete',
  payload: { entity_ids, link_ids },
})
export const opUpdateEntity = (id: string, set: Partial<Entity>): OpBody =>
  ({ type: 'update_entity', payload: { id, set } }) as OpBody
export const opUpdateLink = (id: string, set: Partial<Link>): OpBody =>
  ({ type: 'update_link', payload: { id, set } }) as OpBody
export const opMove = (positions: { id: string; x: number; y: number }[]): OpBody => ({
  type: 'move',
  payload: { positions },
})
export const opRestore = (entities: Entity[], links: Link[]): OpBody => ({
  type: 'restore',
  payload: { entities, links },
})
