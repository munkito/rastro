import type { Effect, Entity, Link, OpBody } from './types'
import { opDelete, opMove, opRestore, opUpdateEntity, opUpdateLink } from './ops'

const ENTITY_FIELDS = [
  'value',
  'type_id',
  'properties',
  'display_overrides',
  'weight',
  'bookmark',
  'note',
  'overlays',
  'pinned',
] as const
const LINK_FIELDS = ['label', 'direction', 'style', 'thickness', 'color', 'properties'] as const

/** Igualdad de valores JSON (los de `effects`), sin depender del orden de las claves. */
function same(a: unknown, b: unknown): boolean {
  if (a === b) return true
  if (typeof a !== 'object' || typeof b !== 'object' || a === null || b === null) return false
  if (Array.isArray(a) !== Array.isArray(b)) return false
  const ka = Object.keys(a)
  const kb = Object.keys(b)
  if (ka.length !== kb.length) return false
  return ka.every((k) => Object.prototype.hasOwnProperty.call(b, k) && same((a as Record<string, unknown>)[k], (b as Record<string, unknown>)[k]))
}

const pick = <T extends object>(o: T, keys: readonly string[]): Partial<T> =>
  Object.fromEntries(keys.map((k) => [k, (o as Record<string, unknown>)[k]])) as Partial<T>

/** Sin el estado solo del cliente (`provisional`). */
export function clean<T extends Entity | Link>(x: T): T {
  if (!('provisional' in x)) return x
  const rest = { ...x } as Entity
  delete rest.provisional
  return rest as T
}

/**
 * Operaciones que deshacen una lista de `effects` (docs/api/F1.md §3.2). Se agrupan por fases para
 * que no dependan del orden en que el servidor emitió los efectos:
 * 1. borrar lo que se creó, 2. volver a los valores anteriores, 3. restaurar lo borrado (entidades y
 * enlaces juntos) y 4. volver a las posiciones anteriores (F1.md §3.2).
 */
export function invertEffects(effects: Effect[]): OpBody[] {
  const delE: string[] = []
  const delL: string[] = []
  const resE: Entity[] = []
  const resL: Link[] = []
  const updates: OpBody[] = []
  const moves: { id: string; x: number; y: number }[] = []
  for (let i = effects.length - 1; i >= 0; i--) {
    const f = effects[i]!
    switch (f.kind) {
      case 'entity_upsert':
        if (!f.before) delE.push(f.entity.id)
        else {
          // solo si cambió algo más que la posición: si no, deshacer un arrastre de 50.000 nodos
          // mandaba 50.000 `update_entity` vacíos (y el servidor los registraba)
          if (ENTITY_FIELDS.some((k) => !same(f.before![k], f.entity[k]))) {
            updates.push(opUpdateEntity(f.before.id, pick(f.before, ENTITY_FIELDS)))
          }
          if (f.before.x !== f.entity.x || f.before.y !== f.entity.y) {
            moves.push({ id: f.before.id, x: f.before.x, y: f.before.y })
          }
        }
        break
      case 'entity_move':
        moves.push({ id: f.id, x: f.before.x, y: f.before.y })
        break
      case 'entity_delete':
        resE.push(clean(f.before))
        break
      case 'link_upsert':
        if (!f.before) delL.push(f.link.id)
        else if (
          f.before.source_id === f.link.source_id &&
          f.before.target_id === f.link.target_id &&
          f.before.count === f.link.count
        ) {
          updates.push(opUpdateLink(f.before.id, pick(f.before, LINK_FIELDS)))
        } else {
          // Ni los extremos ni `count` se pueden cambiar con update_link: se recrea el enlace.
          delL.push(f.link.id)
          resL.push(f.before)
        }
        break
      case 'link_delete':
        resL.push(f.before)
        break
      case 'id_map':
        break
    }
  }
  const ops: OpBody[] = []
  if (delE.length || delL.length) ops.push(opDelete(delE, delL))
  ops.push(...updates)
  if (resE.length || resL.length) ops.push(opRestore(resE, resL))
  if (moves.length) ops.push(opMove(moves))
  return ops
}
