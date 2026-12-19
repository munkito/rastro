import type { CommittedOp, Effect, Entity, GraphState, Link, Op, OpResult, PostOutcome, Transport } from './types'

class Invalid extends Error {}

/** Servidor falso que implementa el contrato mínimo de docs/api/F1.md (fusión por tipo y valor_norm). */
export class FakeServer implements Transport {
  entities = new Map<string, Entity>()
  links = new Map<string, Link>()
  version = 0
  log: CommittedOp[] = []
  results = new Map<string, OpResult>()
  /** Respuestas guionizadas que se devuelven antes de procesar nada. */
  scripted: PostOutcome[] = []
  /** Aplica la petición pero responde "retry", como si la respuesta se hubiera perdido. */
  loseResponses = 0
  posts: { base: number; ops: Op[] }[] = []
  private n = 0

  seed(entities: Entity[], links: Link[] = []): void {
    for (const e of entities) this.entities.set(e.id, e)
    for (const l of links) this.links.set(l.id, l)
  }

  async getState(): Promise<GraphState> {
    return {
      version: this.version,
      entities: [...this.entities.values()].map((e) => ({ ...e })),
      links: [...this.links.values()].map((l) => ({ ...l })),
    }
  }

  async postOps(base: number, ops: Op[]): Promise<PostOutcome> {
    this.posts.push({ base, ops })
    const s = this.scripted.shift()
    if (s) return s
    const fresh = ops.some((o) => !this.results.has(o.op_id))
    // F1.md §7: si lo posterior a `base` son solo operaciones de esta misma petición (respuesta
    // perdida), no hay conflicto.
    const mine = new Set(ops.map((o) => o.op_id))
    const foreign = this.log.some((c) => c.seq > base && !mine.has(c.op_id))
    if (base < this.version && fresh && foreign) {
      return { kind: 'conflict', version: this.version, ops: this.log.filter((c) => c.seq > base) }
    }
    const saved = { e: new Map(this.entities), l: new Map(this.links), n: this.n }
    const out: OpResult[] = []
    const committed: CommittedOp[] = []
    try {
      for (const op of ops) {
        const known = this.results.get(op.op_id)
        if (known) {
          out.push(known)
          continue
        }
        const effects = this.apply(op)
        const seq = ++this.version
        const r = { op_id: op.op_id, seq, effects }
        out.push(r)
        committed.push({ seq, op_id: op.op_id, type: op.type, payload: op.payload, effects })
      }
    } catch (e) {
      if (!(e instanceof Invalid)) throw e
      this.entities = saved.e
      this.links = saved.l
      this.n = saved.n
      this.version -= committed.length
      return { kind: 'invalid', index: out.length, message: e.message }
    }
    for (const c of committed) this.log.push(c)
    for (const r of out) this.results.set(r.op_id, r)
    if (this.loseResponses > 0) {
      this.loseResponses--
      return { kind: 'retry' }
    }
    return { kind: 'ok', version: this.version, results: out }
  }

  async getOps(since: number): Promise<{ version: number; ops: CommittedOp[] }> {
    return { version: this.version, ops: this.log.filter((c) => c.seq > since) }
  }

  /** Como si otro cliente enviara operaciones. */
  external(ops: Op[]): Promise<PostOutcome> {
    return this.postOps(this.version, ops)
  }

  private id(p: string): string {
    return `${p}${++this.n}`
  }

  private norm(v: string): string {
    return v.trim().toLowerCase()
  }

  private apply(op: Op): Effect[] {
    const fx: Effect[] = []
    const up = (e: Entity, before: Entity | null) => {
      this.entities.set(e.id, e)
      fx.push({ kind: 'entity_upsert', entity: e, before })
    }
    const upL = (l: Link, before: Link | null) => {
      this.links.set(l.id, l)
      fx.push({ kind: 'link_upsert', link: l, before })
    }
    const need = (id: string): Entity => {
      const e = this.entities.get(id)
      if (!e) throw new Invalid(`entity ${id} not found`)
      return e
    }
    switch (op.type) {
      case 'add_entities':
        for (const n of op.payload.entities) {
          if (!n.value.trim()) throw new Invalid('empty value')
          const norm = this.norm(n.value)
          const hit = [...this.entities.values()].find((e) => e.type_id === n.type_id && e.value_norm === norm)
          if (hit) {
            up({ ...hit, weight: Math.max(hit.weight, n.weight ?? 0), note: n.note ? `${hit.note}\n\n---\n${n.note}` : hit.note }, hit)
            fx.push({ kind: 'id_map', tmp_id: n.tmp_id, id: hit.id, merged: true })
          } else {
            const e: Entity = {
              id: this.id('e'), type_id: n.type_id, value: n.value, value_norm: norm,
              properties: n.properties ?? {}, display_overrides: {}, weight: n.weight ?? 0,
              bookmark: n.bookmark ?? null, note: n.note ?? '', overlays: [], pinned: false, x: n.x ?? 0, y: n.y ?? 0,
            }
            up(e, null)
            fx.push({ kind: 'id_map', tmp_id: n.tmp_id, id: e.id, merged: false })
          }
        }
        return fx
      case 'update_entity': {
        const e = need(op.payload.id)
        const set = op.payload.set
        const next = { ...e, ...set, ...(set.value !== undefined ? { value_norm: this.norm(set.value) } : {}) }
        // fusión (F1.md §3.2): gana la otra entidad; efectos: enlaces, entity_delete de la editada,
        // entity_upsert de la superviviente e id_map con tmp_id = id de la editada
        const other = [...this.entities.values()].find(
          (o) => o.id !== e.id && o.type_id === next.type_id && o.value_norm === next.value_norm,
        )
        if (other && (set.value !== undefined || set.type_id !== undefined)) {
          for (const l of [...this.links.values()].filter((l) => l.source_id === e.id || l.target_id === e.id)) {
            const moved = { ...l, source_id: l.source_id === e.id ? other.id : l.source_id, target_id: l.target_id === e.id ? other.id : l.target_id }
            if (moved.source_id === moved.target_id) {
              this.links.delete(l.id)
              fx.push({ kind: 'link_delete', id: l.id, before: l })
            } else upL(moved, l)
          }
          this.entities.delete(e.id)
          fx.push({ kind: 'entity_delete', id: e.id, before: e })
          up({ ...other, weight: Math.max(other.weight, next.weight) }, other)
          fx.push({ kind: 'id_map', tmp_id: e.id, id: other.id, merged: true })
          return fx
        }
        up(next, e)
        return fx
      }
      case 'delete':
        for (const lid of op.payload.link_ids) {
          const l = this.links.get(lid)
          if (!l) throw new Invalid(`link ${lid} not found`)
          this.links.delete(lid)
          fx.push({ kind: 'link_delete', id: lid, before: l })
        }
        for (const id of op.payload.entity_ids) {
          const e = need(id)
          for (const l of [...this.links.values()].filter((l) => l.source_id === id || l.target_id === id)) {
            this.links.delete(l.id)
            fx.push({ kind: 'link_delete', id: l.id, before: l })
          }
          this.entities.delete(id)
          fx.push({ kind: 'entity_delete', id, before: e })
        }
        return fx
      case 'add_links':
        for (const n of op.payload.links) {
          need(n.source_id)
          need(n.target_id)
          const label = n.label ?? ''
          const hit = [...this.links.values()].find((l) => l.source_id === n.source_id && l.target_id === n.target_id && l.label === label)
          if (hit) {
            upL({ ...hit, count: hit.count + 1 }, hit)
            fx.push({ kind: 'id_map', tmp_id: n.tmp_id, id: hit.id, merged: true })
          } else {
            const l: Link = {
              id: this.id('l'), source_id: n.source_id, target_id: n.target_id, label, properties: n.properties ?? {},
              direction: n.direction ?? 'forward', style: n.style ?? 'solid', thickness: n.thickness ?? 1,
              color: n.color ?? null, count: 1, manual: true,
            }
            upL(l, null)
            fx.push({ kind: 'id_map', tmp_id: n.tmp_id, id: l.id, merged: false })
          }
        }
        return fx
      case 'update_link': {
        const l = this.links.get(op.payload.id)
        if (!l) throw new Invalid('link not found')
        upL({ ...l, ...op.payload.set }, l)
        return fx
      }
      case 'move': {
        // como el servidor: un `entity_move` por entidad, con la posición de antes de la operación
        const moved = new Map<string, Extract<Effect, { kind: 'entity_move' }>>()
        for (const p of op.payload.positions) {
          const e = need(p.id)
          if (e.x === p.x && e.y === p.y) continue
          this.entities.set(e.id, { ...e, x: p.x, y: p.y })
          const m = moved.get(e.id)
          if (m) Object.assign(m, { x: p.x, y: p.y })
          else {
            const f = { kind: 'entity_move' as const, id: e.id, x: p.x, y: p.y, before: { x: e.x, y: e.y } }
            moved.set(e.id, f)
            fx.push(f)
          }
        }
        return fx
      }
      case 'restore':
        for (const e of op.payload.entities) {
          if (this.entities.has(e.id)) throw new Invalid('exists')
          up({ ...e }, null)
        }
        for (const l of op.payload.links) {
          if (this.links.has(l.id)) throw new Invalid('exists')
          need(l.source_id)
          need(l.target_id)
          upL({ ...l }, null)
        }
        return fx
    }
  }
}
