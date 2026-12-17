import type { GraphModel } from './model'
import type { Entity, Link, NewEntity, NewLink, OpBody } from './types'

/** Un cambio local reversible. Los parches de una operación se deshacen en orden inverso. */
export type Change =
  | { t: 'e+'; id: string }
  | { t: 'e-'; entity: Entity; links: Link[] }
  | { t: 'e~'; id: string; before: Entity; keepPos: boolean }
  | { t: 'l+'; id: string }
  | { t: 'l-'; link: Link }
  | { t: 'l~'; id: string; before: Link }

export type Patch = Change[]

export const MAX_VALUE = 2048

export function entityFromNew(n: NewEntity, provisional = true): Entity {
  return {
    id: n.tmp_id,
    type_id: n.type_id,
    value: n.value,
    properties: n.properties ?? {},
    display_overrides: {},
    weight: n.weight ?? 0,
    bookmark: n.bookmark ?? null,
    note: n.note ?? '',
    overlays: [],
    pinned: false,
    x: n.x ?? 0,
    y: n.y ?? 0,
    ...(provisional ? { provisional: true } : {}),
  }
}

export function linkFromNew(n: NewLink): Link {
  return {
    id: n.tmp_id,
    source_id: n.source_id,
    target_id: n.target_id,
    label: n.label ?? '',
    properties: n.properties ?? {},
    direction: n.direction ?? 'forward',
    style: n.style ?? 'solid',
    thickness: n.thickness ?? 1,
    color: n.color ?? null,
    count: 1,
    manual: true,
  }
}

const validValue = (v: unknown): v is string => typeof v === 'string' && v.trim().length > 0 && v.length <= MAX_VALUE

/**
 * Aplica una operación al modelo sin esperar al servidor. Solo lo que no puede fusionar se ve
 * como definitivo (ADR 0002): las altas y los cambios de valor o tipo quedan `provisional`.
 * Devuelve `null` (sin tocar nada) si la operación ya no es válida sobre el estado actual.
 */
export function applyOptimistic(m: GraphModel, op: OpBody): Patch | null {
  const patch: Patch = []
  switch (op.type) {
    case 'add_entities': {
      const list = op.payload.entities
      if (list.some((n) => !validValue(n.value) || m.entities.has(n.tmp_id))) return null
      for (const n of list) {
        m.setEntity(entityFromNew(n))
        patch.push({ t: 'e+', id: n.tmp_id })
      }
      return patch
    }
    case 'update_entity': {
      const { id, set } = op.payload
      const e = m.entities.get(id)
      if (!e) return null
      if ('value' in set && !validValue(set.value)) return null
      patch.push({ t: 'e~', id, before: e, keepPos: true })
      const changesIdentity = ('value' in set && set.value !== e.value) || ('type_id' in set && set.type_id !== e.type_id)
      m.setEntity({ ...e, ...set, ...(changesIdentity ? { provisional: true } : {}) })
      return patch
    }
    case 'delete': {
      const { entity_ids, link_ids } = op.payload
      if (entity_ids.some((id) => !m.entities.has(id)) || link_ids.some((id) => !m.links.has(id))) return null
      for (const id of link_ids) {
        const l = m.removeLink(id)
        if (l) patch.push({ t: 'l-', link: l })
      }
      for (const id of entity_ids) {
        const e = m.entities.get(id)!
        const links = m.removeEntity(id)
        patch.push({ t: 'e-', entity: e, links })
      }
      return patch
    }
    case 'add_links': {
      const list = op.payload.links
      if (list.some((n) => !m.entities.has(n.source_id) || !m.entities.has(n.target_id) || m.links.has(n.tmp_id))) return null
      for (const n of list) {
        m.setLink(linkFromNew(n))
        patch.push({ t: 'l+', id: n.tmp_id })
      }
      return patch
    }
    case 'update_link': {
      const { id, set } = op.payload
      const l = m.links.get(id)
      if (!l) return null
      patch.push({ t: 'l~', id, before: l })
      m.setLink({ ...l, ...set })
      return patch
    }
    case 'move': {
      const { positions } = op.payload
      if (positions.some((p) => !m.entities.has(p.id))) return null
      for (const p of positions) {
        const e = m.entities.get(p.id)!
        patch.push({ t: 'e~', id: p.id, before: e, keepPos: false })
        m.setEntity({ ...e, x: p.x, y: p.y })
      }
      return patch
    }
    case 'restore': {
      const { entities, links } = op.payload
      if (entities.some((e) => m.entities.has(e.id)) || links.some((l) => m.links.has(l.id))) return null
      for (const e of entities) {
        m.setEntity(e)
        patch.push({ t: 'e+', id: e.id })
      }
      for (const l of links) {
        m.setLink(l)
        patch.push({ t: 'l+', id: l.id })
      }
      return patch
    }
  }
}

/**
 * Deshace un parche. Para los cambios de campos (`e~`) solo vuelven los campos que la operación
 * tocó, así que una posición arrastrada mientras tanto no salta atrás.
 */
export function undoPatch(m: GraphModel, patch: Patch): void {
  for (let i = patch.length - 1; i >= 0; i--) {
    const c = patch[i]!
    switch (c.t) {
      case 'e+':
        m.removeEntity(c.id)
        break
      case 'e-':
        m.setEntity(c.entity)
        for (const l of c.links) m.setLink(l)
        break
      case 'e~': {
        const cur = m.entities.get(c.id)
        m.setEntity(cur && c.keepPos ? { ...c.before, x: cur.x, y: cur.y } : c.before)
        break
      }
      case 'l+':
        m.removeLink(c.id)
        break
      case 'l-':
        m.setLink(c.link)
        break
      case 'l~':
        m.setLink(c.before)
        break
    }
  }
}
