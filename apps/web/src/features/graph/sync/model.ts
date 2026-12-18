import type { Entity, Link } from './types'

export interface ModelListener {
  entity(id: string, e: Entity | null): void
  link(id: string, l: Link | null): void
  reset(): void
}

/**
 * Estado del grafo en el cliente: entidades y enlaces por id. Los objetos son inmutables
 * (cada cambio pone uno nuevo), así que un parche puede guardar referencias sin copiarlas.
 * Un enlace puede referirse a una entidad que aún no está (los efectos llegan en orden libre).
 */
export class GraphModel {
  readonly entities = new Map<string, Entity>()
  readonly links = new Map<string, Link>()
  private readonly byNode = new Map<string, Set<string>>()
  listener: ModelListener | null = null

  load(entities: Entity[], links: Link[]): void {
    this.entities.clear()
    this.links.clear()
    this.byNode.clear()
    for (const e of entities) this.entities.set(e.id, e)
    for (const l of links) this.indexLink(l)
    performance.mark('rastro:index')
    this.listener?.reset()
  }

  private indexLink(l: Link): void {
    this.links.set(l.id, l)
    for (const n of [l.source_id, l.target_id]) {
      let s = this.byNode.get(n)
      if (!s) this.byNode.set(n, (s = new Set()))
      s.add(l.id)
    }
  }

  private unindexLink(l: Link): void {
    for (const n of [l.source_id, l.target_id]) {
      const s = this.byNode.get(n)
      s?.delete(l.id)
      if (s?.size === 0) this.byNode.delete(n)
    }
  }

  linkIdsOf(entityId: string): string[] {
    return [...(this.byNode.get(entityId) ?? [])]
  }

  setEntity(e: Entity): void {
    this.entities.set(e.id, e)
    this.listener?.entity(e.id, e)
  }

  /** Quita la entidad y, con ella, sus enlaces. Devuelve los enlaces quitados. */
  removeEntity(id: string): Link[] {
    const removed: Link[] = []
    for (const lid of this.linkIdsOf(id)) {
      const l = this.removeLink(lid)
      if (l) removed.push(l)
    }
    if (this.entities.delete(id)) this.listener?.entity(id, null)
    return removed
  }

  setLink(l: Link): void {
    const old = this.links.get(l.id)
    if (old) this.unindexLink(old)
    this.indexLink(l)
    this.listener?.link(l.id, l)
  }

  removeLink(id: string): Link | undefined {
    const l = this.links.get(id)
    if (!l) return undefined
    this.unindexLink(l)
    this.links.delete(id)
    this.listener?.link(id, null)
    return l
  }
}
