import { invertEffects, clean } from './invert'
import { MoveBatcher } from './moves'
import type { MoveTimers } from './moves'
import { GraphModel } from './model'
import { applyOptimistic, undoPatch } from './optimistic'
import type { Patch } from './optimistic'
import { createdTmpIds, opMove, refsOf, remapOp, withId } from './ops'
import type { Effect, Op, OpBody, PostOutcome, Transport } from './types'

export type SyncStatus = 'idle' | 'syncing' | 'offline'

export type Notice =
  /** Una acción local ya no era válida sobre el estado actual (p. ej. otro usuario borró la entidad). */
  | { code: 'dropped' }
  /** El servidor rechazó una operación (422). Ninguna de su petición se aplicó. */
  | { code: 'rejected'; message: string; reason?: string }
  | { code: 'undo_failed' }
  | { code: 'fatal'; detail: string }

export interface EngineOptions {
  sleep?: (ms: number) => Promise<void>
  moveDelay?: number
  moveTimers?: MoveTimers
  onNotice?: (n: Notice) => void
  /** Id provisional → definitivo, para conservar la selección. `merged`: los provisionales que el servidor fundió con una entidad ya existente. */
  onIdMap?: (map: ReadonlyMap<string, string>, merged: ReadonlySet<string>) => void
  onChange?: () => void
}

/** `quiet`: se aplica y se sincroniza, pero no entra en deshacer (la colocación de lo importado, que ya deshace la importación). */
type Mode = 'do' | 'undo' | 'redo' | 'quiet'
interface PendingOp {
  op: Op
  action: number
  idx: number
  patch: Patch | null
}
interface ActionRec {
  mode: Mode
  effects: Effect[][]
  left: number
}

const MAX_BATCH = 5000
/** Altas por petición: 10.000 entidades ocupan ≈ 1,5 MiB, bien por debajo del límite de 5 MiB. */
const MAX_ITEMS = 10000
const itemsOf = (op: OpBody): number =>
  op.type === 'add_entities' ? op.payload.entities.length : op.type === 'add_links' ? op.payload.links.length : 1

/**
 * Motor de sincronización (sin React). Mantiene el modelo local, la cola de operaciones pendientes
 * y el historial. El cliente no fusiona (ADR 0002): lo que puede fusionar se pinta provisional y
 * se sustituye por los `effects` del servidor. Con una versión antigua (409) se hace rebase:
 * se deshacen las pendientes en local, se aplican las del servidor y se reaplican y reenvían las
 * propias, descartando las que ya no valen.
 */
export class GraphEngine {
  readonly model = new GraphModel()
  readonly moves: MoveBatcher
  readonly dragging = new Set<string>()
  version = 0
  status: SyncStatus = 'idle'

  private pending: PendingOp[] = []
  private readonly mergedTmp = new Set<string>()
  private readonly actions = new Map<number, ActionRec>()
  private nextAction = 1
  private undoStack: OpBody[][] = []
  private redoStack: OpBody[][] = []
  private running: Promise<void> | null = null
  private chain: Promise<void> = Promise.resolve()
  private readonly sleep: (ms: number) => Promise<void>

  constructor(
    private readonly transport: Transport,
    private readonly opts: EngineOptions = {},
  ) {
    this.sleep = opts.sleep ?? ((ms) => new Promise((r) => setTimeout(r, ms)))
    this.moves = new MoveBatcher((positions) => this.submit([opMove(positions)]), opts.moveDelay, opts.moveTimers)
  }

  get canUndo(): boolean {
    return this.undoStack.length > 0
  }
  get canRedo(): boolean {
    return this.redoStack.length > 0
  }
  /**
   * Apila en deshacer una acción que el servidor hizo por su cuenta (una importación) y que ya está
   * en el modelo: `inverse` es lo que la deshace. Como cualquier acción nueva, vacía el rehacer.
   */
  pushExternalUndo(inverse: OpBody[]): void {
    if (!inverse.length) return
    this.undoStack.push(inverse)
    this.redoStack = []
    this.emit()
  }
  get undoDepth(): number {
    return this.undoStack.length
  }
  get pendingCount(): number {
    return this.pending.length
  }

  async load(): Promise<void> {
    const s = await this.transport.getState()
    performance.mark('rastro:state') // fases de la apertura: las lee e2e/bench-50k.mjs
    this.pending = []
    this.actions.clear()
    this.undoStack = []
    this.redoStack = []
    this.version = s.version
    this.model.load(s.entities, s.links)
    performance.mark('rastro:model')
    this.emit()
  }

  private emit(): void {
    this.opts.onChange?.()
  }
  private notice(n: Notice): void {
    this.opts.onNotice?.(n)
  }
  private setStatus(s: SyncStatus): void {
    if (this.status === s) return
    this.status = s
    this.emit()
  }

  // ---- entrada del usuario -------------------------------------------------------------

  /** Aplica ya, en local, y encola. Devuelve false (sin cambios) si no es válida. */
  submit(bodies: OpBody[], mode: Mode = 'do'): boolean {
    const action = this.nextAction++
    const added: PendingOp[] = []
    for (const [idx, body] of bodies.entries()) {
      const op = withId(body)
      const patch = applyOptimistic(this.model, op)
      if (!patch) break
      added.push({ op, action, idx, patch })
    }
    if (added.length !== bodies.length) {
      for (let i = added.length - 1; i >= 0; i--) undoPatch(this.model, added[i]!.patch!)
      if (mode !== 'quiet') this.notice({ code: mode === 'do' ? 'dropped' : 'undo_failed' })
      return false
    }
    if (mode === 'do') this.redoStack = []
    this.pending.push(...added)
    this.actions.set(action, { mode, effects: bodies.map(() => []), left: bodies.length })
    this.emit()
    this.kick()
    return true
  }

  /** Movimiento en vivo (arrastre): se ve ya y sale al servidor agrupado (F1-12). */
  moveTo(id: string, x: number, y: number): void {
    const e = this.model.entities.get(id)
    if (!e) return
    this.model.setEntity({ ...e, x, y })
    this.moves.move(id, x, y)
  }

  endDrag(ids: string[]): void {
    for (const id of ids) this.dragging.delete(id)
    this.moves.flush(ids)
  }

  undo(): Promise<void> {
    return this.enqueue('undo')
  }
  redo(): Promise<void> {
    return this.enqueue('redo')
  }

  private enqueue(mode: 'undo' | 'redo'): Promise<void> {
    const p = this.chain.then(async () => {
      this.moves.flush()
      await this.drain()
      const bodies = (mode === 'undo' ? this.undoStack : this.redoStack).pop()
      if (!bodies) return
      this.emit()
      this.submit(bodies, mode)
      await this.drain()
    })
    this.chain = p.catch(() => undefined)
    return p
  }

  /** Espera a que no quede nada pendiente de enviar. */
  async drain(): Promise<void> {
    while (this.running) await this.running
  }

  /**
   * Trae las operaciones de otros (p. ej. las que aplica un transform, ADR 0004) y las integra
   * como en un rebase. Si hay un envío en curso no hace nada: su respuesta 409 ya las traerá.
   */
  refresh(): Promise<void> {
    this.chain = this.chain.then(async () => {
      if (this.running || !this.transport.getOps) return
      const base = this.version
      let page: { version: number; ops: { op_id: string; effects: Effect[] }[] }
      try {
        page = await this.transport.getOps(base)
      } catch {
        return
      }
      // mientras tanto pudo empezar un envío o llegar otra respuesta: entonces se descarta
      if (this.running || this.version !== base || page.version <= base) return
      this.onConflict(page.version, page.ops)
    })
    return this.chain
  }

  // ---- envío ---------------------------------------------------------------------------

  private kick(): void {
    if (this.running) return
    this.running = this.loop().finally(() => {
      this.running = null
      this.setStatus('idle')
    })
  }

  private async loop(): Promise<void> {
    await Promise.resolve() // junta las operaciones encoladas en el mismo turno
    let fails = 0
    let stalled = 0
    while (this.pending.length) {
      const batch = this.pickBatch()
      this.setStatus(fails ? 'offline' : 'syncing')
      let out: PostOutcome
      try {
        out = await this.transport.postOps(this.version, batch.map((p) => p.op))
      } catch {
        out = { kind: 'retry' }
      }
      if (out.kind === 'retry') {
        this.setStatus('offline')
        await this.sleep(Math.min(1000 * 2 ** fails++, 15000))
        continue
      }
      fails = 0
      if (out.kind === 'ok') this.onOk(batch, out.version, out.results.map((r) => r.effects))
      else if (out.kind === 'conflict') {
        const before = this.version
        this.onConflict(out.version, out.ops)
        stalled = this.version > before ? 0 : stalled + 1
        if (stalled > 2) await this.sleep(Math.min(250 * stalled, 5000))
      } else if (out.kind === 'invalid') this.onInvalid(batch, out.index, out.message, out.code)
      else this.onFatal(out.code)
    }
  }

  /** Prefijo de la cola que no depende de ids provisionales aún sin resolver. */
  private pickBatch(): PendingOp[] {
    const unresolved = new Set(this.pending.flatMap((p) => createdTmpIds(p.op)))
    const batch: PendingOp[] = []
    let items = 0
    for (const p of this.pending) {
      const w = itemsOf(p.op)
      // el cuerpo de una petición admite 5 MiB: un pegado enorme sale en varias peticiones
      if (batch.length >= MAX_BATCH || (batch.length && items + w > MAX_ITEMS) || refsOf(p.op).some((r) => unresolved.has(r))) break
      batch.push(p)
      items += w
    }
    return batch.length ? batch : [this.pending[0]!]
  }

  // ---- respuestas ----------------------------------------------------------------------

  private onOk(batch: PendingOp[], version: number, effects: Effect[][]): void {
    this.holdLive()
    this.revertAll()
    const map = new Map<string, string>()
    batch.forEach((p, i) => {
      const fx = effects[i] ?? []
      this.applyEffects(fx, map)
      this.record(p, fx)
    })
    this.version = version
    const done = new Set(batch)
    this.pending = this.pending.filter((p) => !done.has(p))
    this.finishRebase(map)
  }

  private onConflict(version: number, committed: { op_id: string; effects: Effect[] }[]): void {
    this.holdLive()
    this.revertAll()
    const own = new Map(this.pending.map((p) => [p.op.op_id, p]))
    const acked = new Set<PendingOp>()
    const map = new Map<string, string>()
    for (const c of committed) {
      this.applyEffects(c.effects, map)
      const p = own.get(c.op_id)
      if (p) {
        this.record(p, c.effects)
        acked.add(p)
      }
    }
    this.version = version
    this.pending = this.pending.filter((p) => !acked.has(p))
    this.finishRebase(map)
  }

  private onInvalid(batch: PendingOp[], index: number, message: string, reason?: string): void {
    const bad = batch[index] ?? batch[0]!
    this.notice({ code: 'rejected', message, ...(reason ? { reason } : {}) })
    this.revertAll()
    this.dropAction(bad.action)
    this.reapplyAll()
    this.emit()
  }

  private onFatal(code: string): void {
    this.revertAll()
    this.pending = []
    this.actions.clear()
    this.notice({ code: 'fatal', detail: code })
    this.emit()
  }

  private finishRebase(map: Map<string, string>): void {
    if (map.size) this.pending = this.pending.map((p) => ({ ...p, op: remapOp(p.op, map) as Op }))
    this.reapplyAll()
    this.restoreLive()
    if (map.size) this.opts.onIdMap?.(map, new Set(this.mergedTmp))
    this.mergedTmp.clear()
    this.emit()
  }

  // ---- parches locales -----------------------------------------------------------------

  /** Posiciones en vivo (arrastre o aún sin enviar): revertAll las pisaría con las de un parche. */
  private live = new Map<string, { x: number; y: number }>()

  private isLive(id: string): boolean {
    return this.moves.isDirty(id) || this.dragging.has(id)
  }

  private holdLive(): void {
    this.live.clear()
    for (const id of new Set([...this.dragging, ...this.moves.ids()])) {
      const e = this.model.entities.get(id)
      if (e) this.live.set(id, { x: e.x, y: e.y })
    }
  }

  private restoreLive(): void {
    for (const [id, p] of this.live) {
      const e = this.model.entities.get(id)
      if (e && this.isLive(id) && (e.x !== p.x || e.y !== p.y)) this.model.setEntity({ ...e, ...p })
    }
    this.live.clear()
  }

  private revertAll(): void {
    for (let i = this.pending.length - 1; i >= 0; i--) {
      const p = this.pending[i]!
      if (p.patch) undoPatch(this.model, p.patch)
      p.patch = null
    }
  }

  /** Reaplica las pendientes sobre el estado del servidor, descartando las acciones que ya no valen. */
  private reapplyAll(): void {
    for (;;) {
      this.revertAll()
      let failed: PendingOp | null = null
      for (const p of this.pending) {
        p.patch = applyOptimistic(this.model, p.op)
        if (!p.patch) {
          failed = p
          break
        }
      }
      if (!failed) return
      this.revertAll()
      this.dropAction(failed.action)
      this.notice({ code: 'dropped' })
    }
  }

  private dropAction(action: number): void {
    const rec = this.actions.get(action)
    this.pending = this.pending.filter((p) => p.action !== action)
    this.actions.delete(action)
    if (rec && (rec.mode === 'undo' || rec.mode === 'redo')) this.notice({ code: 'undo_failed' })
  }

  private applyEffects(effects: Effect[], map: Map<string, string>): void {
    const m = this.model
    for (const f of effects) {
      switch (f.kind) {
        case 'entity_upsert': {
          let e = clean(f.entity)
          const cur = m.entities.get(e.id)
          if (cur && this.isLive(e.id)) e = { ...e, ...(this.live.get(e.id) ?? { x: cur.x, y: cur.y }) }
          m.setEntity(e)
          break
        }
        case 'entity_move': {
          const cur = m.entities.get(f.id)
          // lo que se está arrastrando o aún no ha salido manda sobre la posición del servidor
          if (cur && !this.isLive(f.id)) m.setEntity({ ...cur, x: f.x, y: f.y })
          break
        }
        case 'entity_delete':
          m.removeEntity(f.id)
          this.moves.forget(f.id)
          break
        case 'link_upsert':
          m.setLink(f.link)
          break
        case 'link_delete':
          m.removeLink(f.id)
          break
        case 'id_map':
          map.set(f.tmp_id, f.id)
          if (f.merged) this.mergedTmp.add(f.tmp_id)
          break
      }
    }
  }

  /** Anota los efectos de una operación; con la última de su acción, apila la inversa. */
  private record(p: PendingOp, effects: Effect[]): void {
    const rec = this.actions.get(p.action)
    if (!rec) return
    rec.effects[p.idx] = effects
    if (--rec.left > 0) return
    this.actions.delete(p.action)
    const inverse: OpBody[] = []
    for (let i = rec.effects.length - 1; i >= 0; i--) inverse.push(...invertEffects(rec.effects[i]!))
    if (!inverse.length || rec.mode === 'quiet') return
    if (rec.mode === 'undo') this.redoStack.push(inverse)
    else this.undoStack.push(inverse)
  }
}
